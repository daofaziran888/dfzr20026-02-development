"""业务增强和 API 测试：派发/租约/回执/分析看板。"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient


class BusinessWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db_path = tempfile.mkdtemp()
        os.environ["WORKBENCH_DB"] = str(Path(cls.db_path) / "workbench.sqlite3")
        os.environ["DISPATCH_DB"] = str(Path(cls.db_path) / "dispatch.sqlite3")

        from app.main import app
        cls.client = TestClient(app)

    def test_01_health_check(self):
        resp = self.client.get("/api/health")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])

    def test_02_list_elevators(self):
        resp = self.client.get("/api/elevator")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("items", data)
        self.assertGreater(data["total"], 0)

    def test_03_reg_code_validation(self):
        resp = self.client.get("/api/business/reg-code-validate", params={"code": "TJ-20230001"})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["valid"])

        resp = self.client.get("/api/business/reg-code-validate", params={"code": "INVALID"})
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.json()["valid"])

    def test_04_next_annual_date_calc(self):
        resp = self.client.get("/api/business/next-annual-date", params={"last_date": "2025-06-15"})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["next_annual"], "2026-06-15")

    def test_05_create_dispatch(self):
        resp = self.client.post("/api/business/dispatch", json={
            "task_type": "故障报修",
            "task_ref": "TEST-001",
            "message": "测试派发",
            "priority": 1,
        })
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertTrue(data["task_id"].startswith("TASK-"))

    def test_06_add_and_list_route_rules(self):
        resp = self.client.post("/api/business/route-rules", params={
            "message_type": "故障报修",
            "endpoint_name": "测试端",
            "priority": 1,
        })
        self.assertEqual(resp.status_code, 200)

        resp = self.client.get("/api/business/route-rules")
        self.assertEqual(resp.status_code, 200)
        self.assertGreater(len(resp.json()), 0)

    def test_07_rescue_time_calculation(self):
        resp = self.client.get("/api/business/rescue-time-calc/1")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("response_minutes", data)
        self.assertAlmostEqual(data["response_minutes"], 17.0, delta=1)

    def test_08_dispatch_claim_ack_workflow(self):
        # 派发
        resp = self.client.post("/api/business/dispatch", json={
            "task_type": "故障报修",
            "task_ref": "TEST-002",
            "message": "工作流测试",
            "priority": 1,
        })
        self.assertEqual(resp.status_code, 200)

        # 领取
        resp = self.client.post("/api/business/claim", json={
            "worker": "测试工程师",
            "worker_id": "TE-001",
        })
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        token = data["token"]

        # 回执
        resp = self.client.post("/api/business/ack", json={
            "token": token,
            "result": "已完成",
            "summary": "测试完成",
        })
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])

    def test_09_auto_release_expired_leases(self):
        resp = self.client.post("/api/business/auto-release-expired")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["released_count"], 0)

    def test_10_analysis_dashboard(self):
        resp = self.client.get("/api/analysis/dashboard")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("overview", data)
        self.assertIn("safety_metrics", data)
        self.assertIn("warnings", data)

    def test_11_fault_rate_calculation(self):
        resp = self.client.get("/api/business/fault-rate/TJ-20230001")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("fault_rate_percent", data)

    def test_12_dag_flow(self):
        resp = self.client.get("/api/analysis/dag-flow/TASK-20251201-001")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("nodes", data)
        self.assertIn("edges", data)

    def test_13_create_elevator_entry(self):
        resp = self.client.post("/api/elevator", json={
            "values": {
                "注册代码": "TJ-20250010",
                "使用单位": "测试单位",
                "安装地址": "测试地址",
            },
        })
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])

    def test_14_export_csv(self):
        resp = self.client.get("/api/elevator/export")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/csv", resp.headers["content-type"])

    def test_15_elevator_detail_stats(self):
        resp = self.client.get("/api/analysis/elevator-stats/TJ-20230001")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("fault_rate_percent", data)

    def test_16_renew_lease(self):
        # 派发
        self.client.post("/api/business/dispatch", json={
            "task_type": "维保计划",
            "task_ref": "TEST-003",
            "message": "续约测试",
            "priority": 1,
        })
        # 领取
        resp = self.client.post("/api/business/claim", json={"worker": "续约测试者"})
        self.assertEqual(resp.status_code, 200)
        token = resp.json()["token"]
        # 续约
        resp = self.client.post("/api/business/renew-lease", json={
            "token": token,
            "duration_minutes": 30,
        })
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])

    def test_17_invalid_reg_code_returns_false(self):
        resp = self.client.get("/api/business/reg-code-validate", params={"code": "ABC-123"})
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.json()["valid"])

    def test_18_bad_date_format(self):
        resp = self.client.get("/api/business/next-annual-date", params={"last_date": "bad-date"})
        self.assertEqual(resp.status_code, 400)

    def test_19_list_tasks(self):
        resp = self.client.get("/api/business/tasks")
        self.assertEqual(resp.status_code, 200)

    def test_20_overview_endpoint(self):
        resp = self.client.get("/api/overview")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("cards", data)
        self.assertIn("modules", data)


if __name__ == "__main__":
    unittest.main()
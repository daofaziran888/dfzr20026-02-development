"""整改材料包视图与复检-销项工作流的端到端契约测试。

与 tests/test_business.py 一样在 setUpClass 中指定隔离的 WORKBENCH_DB
后再导入 app；所有办理流使用唯一前缀的缺陷/请求键，不改动种子 A/B/C。
"""
import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient


class RectificationPackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db_dir = tempfile.mkdtemp(prefix="rect-test-")
        os.environ["WORKBENCH_DB"] = str(Path(cls.db_dir) / "workbench.sqlite3")
        os.environ["DISPATCH_DB"] = str(Path(cls.db_dir) / "dispatch.sqlite3")
        from app.main import app
        cls.client = TestClient(app)

    def get(self, path, **params):
        return self.client.get(path, params=params or None)

    # ---- 材料包视图：种子场景 A/B/C 与来源、缺项、补交记录 ----
    def test_01_package_view_arranges_defects_sources_and_missing(self):
        resp = self.client.get("/api/rectification/packages/1")
        self.assertEqual(resp.status_code, 200)
        view = resp.json()
        codes = {d["code"]: d for d in view["defects"]}
        self.assertEqual(set(codes), {"A", "B", "C"})

        a = codes["A"]
        self.assertEqual(a["source_check"]["check_no"], "NJ-2025-0320-002")
        self.assertEqual(a["source_work"]["work_no"], "WB-A-20251202-07")
        self.assertIn("维修证明", [m["label"] for m in a["required_materials"]])
        self.assertIn(("A-REQ-1", "待验"),
                      {(m["code"], m["state"]) for m in a["missing_items"]})

        b = codes["B"]
        self.assertEqual(b["status"], "等待维保")
        self.assertEqual({m["state"] for m in b["missing_items"]}, {"缺件"})
        self.assertEqual(b["source_work"]["work_no"], "WB-B-20251203-11")

        c = codes["C"]
        self.assertEqual(c["status"], "等待维保")
        self.assertEqual(c["source_check"]["type"], "reinspection")
        self.assertEqual(c["source_check"]["acceptance_no"], "FJ20251205001")

        sup_nos = {s["supplement_no"] for s in view["supplement_records"]}
        self.assertIn("BC20251206001", sup_nos)
        self.assertIn("BC20251207002", sup_nos)
        self.assertIn("BC20251207003", sup_nos)

        snap = view["acceptances"][0]["credential"]["snapshot"]
        self.assertEqual({s["material_id"] for s in snap}, {100, 102})

    def test_02_entry_aliases_and_readable_files(self):
        for path in ["/api/intake/annual/2/reinspection-materials",
                     "/api/annual/2/rectification-package",
                     "/api/rectification/annual/2/material-package"]:
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 200, path)
            self.assertEqual(resp.json()["package_id"], 1, path)

        cert = self.client.get("/api/rectification/materials/101/file")
        self.assertEqual(cert.status_code, 200)
        self.assertIn("WXZM-TD-20251206-03", cert.text)
        self.assertIn("text/plain", cert.headers["content-type"])

        photo = self.client.get("/api/rectification/materials/103/file")
        self.assertEqual(photo.status_code, 200)
        self.assertIn("image/svg+xml", photo.headers["content-type"])
        self.assertIn("<svg", photo.text)

    # ---- 受理幂等：同一请求重复提交只有一个复检编号 ----
    def test_03_acceptance_idempotent(self):
        payload = {
            "request_key": "AGENT-IDEMPOTENT-1",
            "annual_id": 2, "elevator_code": "TJ-20230002",
            "inspector": "检验员周敏",
            "materials": [{"name": "agent-mat.txt", "kind": "维修记录", "content": "ok"}],
        }
        r1 = self.client.post("/api/rectification/acceptances", json=payload)
        self.assertEqual(r1.status_code, 200)
        no1 = r1.json()["acceptance"]["acceptance_no"]
        r2 = self.client.post("/api/rectification/acceptances", json=payload)
        self.assertTrue(r2.json()["replayed"])
        self.assertEqual(r2.json()["acceptance"]["acceptance_no"], no1)
        listed = self.client.get("/api/rectification/acceptances").json()["items"]
        self.assertEqual(sum(1 for a in listed if a["request_key"] == "AGENT-IDEMPOTENT-1"), 1)

    # ---- 档案路径：申请同意复用 → 系统判档案补验 → A 销项马上可办 ----
    def test_04_archive_path_closes_fresh_defect(self):
        acc_no = self._make_fresh_flow("AGENT-ARCH", doc_kind="维修证明",
                                       cert_no="WXZM-TD-AGENT-001", archive=True)
        app = self._submit_application(acc_no, "AGENT-A", consent_handover=True)
        self.assertFalse(app["application"]["gate"]["confirmable"])

        route = self.client.post(
            f"/api/rectification/acceptances/{acc_no}/submit-evidence",
            json={"actor_post": "档案岗", "actor": "档案岗刘静"}).json()
        self.assertEqual(route["route"], "档案补验")
        self.assertTrue(route["closure_confirmable"])

        conf = self.client.post("/api/rectification/closure-confirm",
                                json={"acceptance_no": acc_no, "defect_code": "AGENT-A",
                                      "confirmer": "维修班"}).json()
        self.assertTrue(conf["closure_confirmed"])
        self.assertEqual(conf["closure"]["path"], "档案补验")
        self.assertEqual(conf["defect"]["status"], "已销项")

    # ---- 补检路径：系统转补检 → 无回单被拦 → 真实回单 → 原确认继续 ----
    def test_05_recheck_path_requires_real_receipt(self):
        acc_no = self._make_fresh_flow("AGENT-RECH", doc_kind="照片", archive=False,
                                       defect="AGENT-B")
        self._submit_application(acc_no, "AGENT-B", consent_handover=True)

        route = self.client.post(
            f"/api/rectification/acceptances/{acc_no}/submit-evidence", json={})
        self.assertEqual(route.status_code, 200, route.text)
        route_body = route.json()
        self.assertEqual(route_body["route"], "补检核对")
        task_id = route_body["recheck_task"]["id"]

        blocked = self.client.post("/api/rectification/closure-confirm",
                                   json={"acceptance_no": acc_no, "defect_code": "AGENT-B"})
        self.assertEqual(blocked.status_code, 409)
        self.assertIn("真实补检回单", blocked.json()["detail"])

        receipt = self.client.post(
            f"/api/rectification/recheck-tasks/{task_id}/receipts",
            json={"receipt_no": "BJH-AGENT-001", "site_confirmed": True}).json()
        self.assertTrue(receipt["closure_confirmable"])

        conf = self.client.post("/api/rectification/closure-confirm",
                                json={"acceptance_no": acc_no, "defect_code": "AGENT-B"}).json()
        self.assertTrue(conf["closure_confirmed"])
        self.assertEqual(conf["closure"]["path"], "补检核对")
        self.assertEqual(conf["closure"]["verification_ref"], "BJH-AGENT-001")

    # ---- 未授权交补检时系统不得分派 ----
    def test_06_handover_requires_authorization(self):
        acc_no = self._make_fresh_flow("AGENT-AUTH", doc_kind="照片", archive=False,
                                       defect="AGENT-C")
        self._submit_application(acc_no, "AGENT-C", consent_handover=False)
        resp = self.client.post(
            f"/api/rectification/acceptances/{acc_no}/submit-evidence", json={})
        self.assertEqual(resp.status_code, 409)
        self.assertIn("授权", resp.json()["detail"])

    # ---- 种子 B 全程不受路径影响 ----
    def test_07_seed_B_remains_waiting_with_missing_materials(self):
        view = self.client.get("/api/rectification/packages/1").json()
        b = next(d for d in view["defects"] if d["code"] == "B")
        self.assertEqual(b["status"], "等待维保")
        self.assertEqual(len(b["missing_items"]), 2)

    # ---- 辅助：建受理 + 独立缺陷 + 待验材料 ----
    def _make_fresh_flow(self, key, doc_kind, archive, defect="AGENT-A", cert_no=None):
        acc = self.client.post("/api/rectification/acceptances", json={
            "request_key": key + "-KEY", "annual_id": 2, "elevator_code": "TJ-20230002",
            "inspector": "检验员周敏", "defect_codes": [defect],
        }).json()
        acc_no = acc["acceptance"]["acceptance_no"]
        self.client.post("/api/rectification/defects", json={
            "package_id": 1, "code": defect, "title": f"测试缺陷 {defect}",
            "acceptance_no": acc_no,
            "requirements": [{"code": f"{defect}-REQ1", "label": doc_kind, "kind": doc_kind}],
        })
        mat = {"acceptance_no": acc_no, "defect_code": defect, "kind": doc_kind,
               "name": f"{defect}-{doc_kind}.txt", "source": "通达电梯维保有限公司·李明",
               "content": f"测试材料 {doc_kind}", "is_supplement": True}
        if archive:
            mat.update({"archive_verifiable": True, "source_doc_no": cert_no or "WXZM-TD-AGENT"})
        else:
            mat.update({"needs_site_confirmation": True,
                        "content_type": "image/svg+xml", "content": "<svg/>"})
        resp = self.client.post("/api/rectification/supplements", json=mat)
        self.assertEqual(resp.status_code, 200, resp.text)
        return acc_no

    def _submit_application(self, acc_no, defect, consent_handover):
        resp = self.client.post("/api/rectification/closure-applications", json={
            "acceptance_no": acc_no, "defect_code": defect, "applicant": "经办人测试",
            "consent_reuse": True, "consent_handover": consent_handover,
            "handling_type": "不该被采用的办理类型",
        })
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()


if __name__ == "__main__":
    unittest.main()

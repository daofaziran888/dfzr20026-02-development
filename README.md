# 电梯安全监察调度服务

接收电梯档案、维保计划与故障处置请求，分配可过期的安全监察租约并核对回执。

运行 `make setup` 安装依赖，`make run` 启动服务。OpenAPI 规范位于 `/openapi.json`，交互式接口文档位于 `/docs`。运行 `make test` 检查服务契约。

```sh
curl http://127.0.0.1:8000/api/health
curl -X POST http://127.0.0.1:8000/api/dispatch/jobs -H 'Content-Type: application/json' -d '{"reference":"RADIO-017","message":"发送排期"}'
curl -X POST http://127.0.0.1:8000/api/dispatch/claim -H 'Content-Type: application/json' -d '{"worker":"node-01"}'
curl http://127.0.0.1:8000/api/dispatch/jobs
```

用领取响应中的 `id` 与 `token` 向 `POST /api/dispatch/jobs/{id}/ack` 发送完成回执。租约有效期为 60 秒。重复投递相同编号及内容会返回原记录，编号冲突或租约失效返回 HTTP 409。数据保存在 `backend/runtime/`。`POST /api/intake/{模块}` 按各模块的字段契约登记资料。

## 年检整改材料包与复检销项

年检不合格项按缺陷建立整改材料包视图，按缺陷排列检查来源、维保工作来源、检查/维修资料、提交来源与缺项，并呈现材料如何继续用于复检受理与维保销项。示例场景为 `TJ-20230002` 门诊楼2层东侧厅门：同位置独立缺陷 A（缺维修证明，迟到补证 `BC20251206001` 已到达待验）、B（等待维保、缺件可查），以及同位置复查新发现的独立条目 C；原复检凭据 `FJ20251205001` 固化受理当时的材料快照，后补照片与完成日期各有独立补交记录。

- 材料包视图（受理入口同义路径）：
  - `GET /api/rectification/packages/1`（或 `/api/rectification/packages/{编号}`、`/api/rectification/annual/2`）
  - `GET /api/annual/2/rectification-package`、`GET /api/intake/annual/2/reinspection-materials`
  - 材料文件始终可读：`GET /api/rectification/materials/101/file`
- 复检受理（同一请求重复提交只产生一个复检编号，支持 `request_key` 幂等）：`POST /api/rectification/acceptances`
- 补交材料/独立补交记录：`POST /api/rectification/supplements`、`POST /api/rectification/materials`
- A 销项申请（经办人只表达当场复用补证与授权交补检岗，不选择办理类型）：`POST /api/rectification/closure-applications`
- 档案岗把材料交回同一个自动受理请求，系统按来源特征自动分派：`POST /api/rectification/acceptances/FJ20251205001/submit-evidence`
  - 档案补验通过 → A 销项确认马上可办：`POST /api/rectification/closure-confirm`
  - 转补检核对 → 需补检岗提交真实回单 `POST /api/rectification/recheck-receipts`（或 `/api/rectification/recheck-tasks/{id}/receipts`）后，原确认才能继续
- 通用中文动作契约：`POST /api/rectification/{id}/actions`，`body` 形如 `{"action":"提交销项申请|档案补验来源|提交补检回单|维保确认销项|..."}`。

两条办理路径均不改变 B 的状态：B 始终为「等待维保」，其原缺件材料在材料包视图中持续可查。完整端到端契约见 `backend/tests/test_rectification_flow_agent.py`。


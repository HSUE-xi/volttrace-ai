# VoltTrace AI 電跡追蹤

四人居家用電專案的本機串接原型。目標是讓 Agent 自主查證異常，提出有來源的草稿，交由住戶核准後才建立模擬工單。

## 啟動

在 repo 根目錄，使用 Python 3.12 和 uv 執行以下指令。

```sh
uv sync --locked
uv run --locked python -m pytest -q
uv run --locked python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

開啟 [本機展示](http://127.0.0.1:8000/) → 展開量測紀錄 → 模擬住戶核准 → 模擬電工接單。重新整理重播。用 [Swagger](http://127.0.0.1:8000/docs) 測試 API。

本版使用固定事件與單筆示範量測，無法據此判定持續過載。核准及接單只改變瀏覽器畫面。沒有接通 MQTT、資料庫、真實模型、登入或通知。僅限本機假資料展示。

## 介面草案

| 路由 | 用途 |
| --- | --- |
| GET /health | 確認 mode 為 mock |
| GET /api/v1/sites | 示範住宅 |
| GET /api/v1/assets | 六個迴路 |
| GET /api/v1/assets/{asset_id} | 單一迴路 |
| GET /api/v1/assets/{asset_id}/history | 廚房有一筆，其餘為空清單 |
| GET /api/v1/events | 固定事件清單 |
| GET /api/v1/events/{event_id} | 事件、草稿摘要、證據 ID |
| POST /demo/validate | 驗證量測，回傳建議 topic 與訊息 ID，無發布及寫入 |

[範例](shared/examples/telemetry.json) 可直接貼到 Swagger。依 [資料契約](shared/contracts.py) 使用帶時區時間戳、UUID、含單位欄位。量測內加入 fault_type 應收到 422。保留正解供獨立評估。

[第一週分工與驗收](docs/week-01.md) · 功能分支開發、PR 審查。請勿提交憑證、私人資料或原始競賽文件。

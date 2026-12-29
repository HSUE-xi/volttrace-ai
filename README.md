# VoltTrace AI 電跡追蹤

**隊友先看 [v0.1 串接規格](docs/api-v0.1/README.md)**。使用 `uv run --locked --no-dev python -m uvicorn backend.team_api:app --host 127.0.0.1 --port 8010` 試接 20 條合成資料路由。可直接讀取 [OpenAPI](docs/api-v0.1/openapi.json) 和 [HTTP 範例](docs/api-v0.1/http-examples.json)。下方 8000 是獨立的早期展示頁。

四人居家用電專案的本機串接原型。目標是讓 Agent 自主查證異常，提出有來源的草稿，交由住戶核准後才建立模擬工單。

## 啟動

在 repo 根目錄，使用 Python 3.12 和 uv 執行以下指令。

```sh
uv sync --locked
uv run --locked python -m pytest -q
uv run --locked python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

開啟 [本機展示](http://127.0.0.1:8000/) → 展開量測紀錄 → 模擬住戶核准 → 模擬電工接單。重新整理重播。用 [Swagger](http://127.0.0.1:8000/docs) 測試 API。

展示頁使用固定事件與單筆示範量測，無法據此判定持續過載。核准及接單只改變瀏覽器畫面。此頁尚未接通 MQTT、資料庫、真實模型、登入或通知。僅限本機假資料展示。

## 後端開發

[調查、證據與草稿 API](docs/investigation-api.md) · [登入與住宅授權 API](docs/auth-api.md) · [21 張 PostgreSQL 資料表與 ERD](docs/storage.md) · [Docker Compose 與 MQTT 實測步驟](docs/integration.md)

在 Linux 或 WSL 的本機 Docker 引擎執行 `sh tests/docker-flow.sh`。腳本建立獨立的 Compose 專案，驗證 MQTT 到 PostgreSQL 與事件查詢 API，測完停止本次容器並保留資料卷。全程不發布主機連接埠。

請先看[共用契約](docs/contracts.md)與[量測表及測試](docs/storage.md)。獨立 MQTT 收件程序和展示頁分開執行。需先準備 PostgreSQL 的 telemetry 表、受信任的 TLS Broker 及只可訂閱量測的服務帳號。以受控環境提供 DATABASE_URL、MQTT_HOST、MQTT_USERNAME、MQTT_PASSWORD，私有 CA 另設 MQTT_CA_FILE。切勿提交密碼或連線字串。

準備好後以 `uv run --locked python -m backend.integrations.mqtt.consumer` 啟動單一收件程序。使用 TLS 8883、固定 client ID、持久工作階段及 QoS 1。訂閱 `telemetry/+/+`，逐筆確認 topic 和內容相符。拒收 retained、超過 16 KiB、格式錯誤或 ID 衝突的訊息並記錄原因類別。有效資料在交易完成後才 ACK。儲存失敗則退出，需重啟並由 Broker 重送。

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

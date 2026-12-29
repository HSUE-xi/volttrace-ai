# MQTT → PostgreSQL 整合驗收

## 事件流程驗收

實際測試在 WSL 的 PostgreSQL 16.16、Mosquitto 2.0.18、Python 收件端與 Uvicorn 進行。初始批次 113 筆訊息通過後，另送 29 筆事件情境、一次重送和一筆新 UUID 的遲到量測。最終資料庫保留 130 筆不同量測和 3 件事件。收件端重啟後仍能完成恢復計時，資料庫重啟後筆數一致。測試同時檢查跨住宅同名迴路、狀態跳轉、過期決策、API 過濾分頁與狀態歷程。

獨立唯讀服務採 `backend.modules.events.api:app`，僅限本機開發。由啟動程序提供 VT_SITE_ID、VT_PG_HOST、VT_PG_PORT、VT_CREDENTIALS（讀取角色的私有掛載目錄）。`tests/native-flow.sh` 會自動啟動並停止此服務。未實作使用者登入，不可直接暴露給外網。

本機測試用 [YAML](../backend/modules/events/rules.yaml) 在收件端啟動時載入。依住宅、迴路、類型鎖定 rule_progress。大於啟動值、小於恢復值才計時，等於邊界不算。超過 2 秒缺口重計候選期間。額定值缺漏時不推測過載，漏電仍可判斷。規則只供合成資料使用。

## 量測基準測試

2026-12-29 以 Ubuntu 24.04 WSL 一般使用者執行兩次獨立測試。實際服務為 Mosquitto 2.0.18 和 PostgreSQL 16.16，採雙向 TLS、QoS 1、Paho、SQLAlchemy 及 asyncpg。第二次由 [Linux 測試腳本](../tests/native-flow.sh) 重新建立空資料目錄、憑證、角色和表格。兩次結果一致。

| 每輪輸入 | 驗收 |
| --- | --- |
| 100 筆有效量測 | 以 UUID 讀回，逐筆比對完整 payload，全部相符 |
| 10 筆原樣重送 | 沒有額外紀錄 |
| 1 筆同 ID 改電流 | 收件端回報 conflict，原值保留 |
| 1 筆主題與位置不符、1 筆夾帶答案 | 兩筆皆拒收 |
| 重啟 PostgreSQL | 保留 100 筆不同 ID |
| 工單與核准 | 拒絕非住戶、無理由退回、退回後開單、重複開單，合法核准建單成功；測試交易回滾 |

發布端共收到 113 次 PUBACK，代表 Broker 已接收。資料庫寫入以獨立帳號讀回為準。收件端持有 vt_writer，能寫入量測及事件、更新規則進度與量測狀態，無權核准。驗證端使用 vt_reader，僅能查詢量測、事件和稽核。這兩個角色不代表住戶 API 的授權機制。

**Docker 驗證範圍**：Compose v2.31.0 已通過設定解析。當時沒有可用的 Docker Desktop Linux 引擎，尚未實際建置映像或啟動容器。上述結果來自原生服務，並非容器實測。

## Docker Compose

在專案根目錄使用支援 Linux 容器的 Docker Engine 及 Compose v2。開發環境沒有主機連接埠，只使用 devices、storage 兩個 internal 網路。請使用獨立專案名稱避免沿用其他資料卷。

```sh
docker compose --profile test config --quiet
docker compose up --build -d --wait consumer
docker compose --profile test run --rm verify
docker compose exec -T db psql -X -U vt_owner -d volttrace -c "SELECT count(*),count(DISTINCT message_id) FROM telemetry"
docker compose stop
```

首次啟動 init 產生隨機密碼、測試 CA、伺服器和用戶端憑證，以不同卷供 db、broker、consumer、verify 使用。CA 私鑰僅留在 init 的暫存檔案系統。用戶端憑證有效 60 天，僅供本機開發。PostgreSQL 在空白資料卷執行四份 SQL。已有資料卷不會自動更新結構。

verify 每次產生新 UUID，成功一輪會新增 100 筆資料。重跑時只比對該批 ID。需要全新環境時可用一致的新 `docker compose -p <新名稱>` 執行所有命令，保留舊資料。診斷時檢查 `docker compose ps -a` 和 `docker compose logs consumer broker`。

## 無 Docker 的 Linux 複測

需已具備 PostgreSQL 16 的 initdb、pg_ctl、createdb、psql，以及 mosquitto、openssl、Python 3.12 和已鎖定的專案依賴。一般使用者執行：

```sh
uv run --locked sh tests/native-flow.sh
```

腳本不接觸既有叢集。僅監聽 127.0.0.1 的 55437、58883 與 58491，請先確認埠可用。測完停止本次啟動的服務。測試資料、金鑰和日誌位於該次的私有暫存目錄，勿提交或分享。原生腳本在共同的量測驗證之後，另外執行事件與 HTTP 測試。

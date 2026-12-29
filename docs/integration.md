# MQTT → PostgreSQL 整合驗收

## 事件流程驗收

實際測試在 WSL 的 PostgreSQL 16.16、Mosquitto 2.0.18、Python 收件端與 Uvicorn 進行。初始批次 113 筆訊息通過後，另送 29 筆事件情境、一次重送和一筆新 UUID 的遲到量測。最終資料庫保留 130 筆不同量測和 3 件事件。收件端重啟後仍能完成恢復計時，資料庫重啟後筆數一致。測試同時檢查跨住宅同名迴路、狀態跳轉、過期決策、API 過濾分頁與狀態歷程。

獨立[登入與決策服務](auth-api.md)採 `backend.modules.events.api:app`，僅限本機開發。由啟動程序提供 VT_PG_HOST、VT_PG_PORT、VT_CREDENTIALS（vt_api 的私有掛載目錄）。住宅綁定於登入工作階段。`tests/native-flow.sh` 會自動啟動並停止此服務，完整決策驗收使用下方 Docker 流程。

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

## Docker Compose

### 完整容器驗收

實測環境為 Ubuntu WSL 2、rootless Docker Engine 29.1.3、Compose 2.40.3、PostgreSQL 16.16 和 Mosquitto 2.1.4。測試使用內部網路，不發布主機連接埠。

從專案根目錄執行下列命令。需使用 Linux 或 WSL、本機 Docker Unix socket、Compose v2 和 Buildx。第一次建置需要連網下載官方映像與鎖定的 Python 套件。

```sh
sh tests/docker-flow.sh
```

[驗收腳本](../tests/docker-flow.sh) 每次建立隨機名稱的專案、獨立映像標籤和新卷。請記下第一行的專案名稱。測試結束或發生錯誤時只停止這次的容器。容器、映像和資料卷會保留，佔用磁碟空間。勿分享卷內的私鑰和密碼。

api 和 probe 共用網路命名空間，僅透過 127.0.0.1:58491 通訊。api 使用獨立 vt_api 角色，probe 只掛載 reader 卷。量測從 MQTT 以雙向 TLS 和 QoS 1 送入，經 consumer 寫入資料庫。[比對程式](../tests/docker_check.py) 用另一路唯讀 SQL 查詢比對 HTTP 結果。驗收包含以下步驟。

1. 確認兩個網路均為 internal，初始化 21 張表，確認量測和事件為空，執行會回滾的狀態機與核准約束測試。
2. 重啟 Broker，確認原收件程序重新取得 QoS 1 訂閱。送出 113 筆基準訊息，檢查 100 筆正確寫入、10 筆重送、1 筆衝突和 2 筆拒收。
3. 送入過載和漏電情境，在恢復候選時間落庫後重啟收件端。補送重複與遲到量測，檢查恢復時間、事件合併、重新發生、HTTP 分頁和錯誤回應。
4. 重啟資料庫，逐筆核對 130 個 UUID 和量測內容。比對 SQL 和 HTTP 的 3 件事件、時間、狀態、來源訊息，以及重啟前後的完整 HTTP 歷程。預期過載與漏電各恢復 1 件，另有 1 件新過載仍活躍。
5. 使用兩個住宅與六個合成帳號。[調查 HTTP 測試](../tests/investigation_http.py) 在 MQTT 的活躍事件上啟動調查、寫入量測證據、提交工具結果和草稿。每步以四個並行請求驗證重送。另一件已恢復的事件驗證調查失敗、重試和人工覆核。[SQL 對照案例](../tests/approval-fixture.sql) 只寫入另一戶的同名迴路，驗證跨戶與證據缺漏限制。
6. [住戶測試](../tests/auth_http.py) 退回 v1，確認沒有工單。透過新一輪調查提交含支持和矛盾證據的 v2，六次並行核准只產生一張模擬工單。重啟 PostgreSQL 後重讀調查、工具、證據及兩版草稿，再重送決策。核對稽核、權杖到期、停用、角色異動和登入冷卻。驗證六個容器退出碼為 0。

完整驗收的預期總數為 130 筆量測、4 件事件、5 次調查、2 筆工具紀錄、3 筆證據、3 版草稿、3 筆引用、2 次決策與 1 張工單。這些總數包含第二戶的 1 件事件、1 次調查與 1 版無證據的對照草稿。

### 僅驗證基準量測

在專案根目錄使用支援 Linux 容器的 Docker Engine 及 Compose v2。開發環境沒有主機連接埠，只使用 devices、storage 兩個 internal 網路。請使用獨立專案名稱避免沿用其他資料卷。

```sh
docker compose --profile test config --quiet
docker compose up --build -d --wait consumer
docker compose --profile test run --rm verify
docker compose exec -T db psql -X -U vt_owner -d volttrace -c "SELECT count(*),count(DISTINCT message_id) FROM telemetry"
docker compose stop
```

首次啟動 init 產生隨機密碼、測試 CA、伺服器和用戶端憑證。CA 私鑰僅留在 init 的暫存檔案系統。用戶端憑證有效 60 天，僅供本機開發。PostgreSQL 在空白資料卷執行六份 SQL。已有資料卷不會自動更新結構。

verify 每次產生新 UUID，成功一輪會新增 100 筆資料。重跑時只比對該批 ID。需要全新環境時可用一致的新 `docker compose -p <新名稱>` 執行所有命令，保留舊資料。診斷時檢查 `docker compose ps -a` 和 `docker compose logs consumer broker`。

## 無 Docker 的 Linux 複測

需已具備 PostgreSQL 16 的 initdb、pg_ctl、createdb、psql，以及 mosquitto、openssl、Python 3.12 和已鎖定的專案依賴。一般使用者執行：

```sh
uv run --locked sh tests/native-flow.sh
```

腳本不接觸既有叢集。僅監聽 127.0.0.1 的 55437、58883 與 58491，請先確認埠可用。測完停止本次啟動的服務。測試資料、金鑰和日誌位於該次的私有暫存目錄，勿提交或分享。原生腳本在共同的量測驗證之後，另外執行事件與 HTTP 測試。

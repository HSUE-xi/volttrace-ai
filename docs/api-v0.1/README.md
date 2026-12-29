# VoltTrace AI｜第一輪串接規格 v0.1

**請先用同一筆資料驗收。** 住宅 `HOME-001`，廚房迴路 `CIR-002`，事件 `EVT-001`，查證 `INV-001`，草稿版本 `1`。這是固定合成案例，供不同模組各自開發。

- [OpenAPI 3.1](openapi.json) 可匯入 Postman 等工具。每條路由都附成功回應和適用的請求範例。
- [20 組 HTTP 範例](http-examples.json) 可直接離線讀取。每組保留 method、path、body、status 和 response。
- [9 個 JSON Schema](schemas.json) 依模型名稱索引。單獨取出其中一個模型作為根文件再解析其內部參照。
- [MQTT 量測](../../shared/examples/telemetry.json) 與[工作流程快照](../../shared/examples/workflow.json) 可作為測試輸入。

## 五分鐘開始

在解壓後有 pyproject.toml 的根目錄執行。需 Python 3.12 及 uv，第一次安裝套件需連線。沒有安裝環境也可以先用上面的 JSON。

```sh
uv run --locked --no-dev python -m uvicorn backend.team_api:app --host 127.0.0.1 --port 8010
```

開啟 [Swagger](http://127.0.0.1:8010/docs) 或 [事件清單](http://127.0.0.1:8010/api/v1/events)。用 GET /health 確認 mode 為 mock。Ctrl+C 停止。沒有外部模型呼叫、工單寫入或通知。此服務不需資料庫或 MQTT，也不需真實權杖。僅在本機綁定 127.0.0.1，測試網頁來源允許 localhost:5173 和 127.0.0.1:5173。

| 介接工作 | 第一個可驗收結果 |
| --- | --- |
| 波形及模型 | 將 telemetry.json 傳給 POST /demo/validate，核對 topic 和 message_id。用 Waveform 試 POST /predict，核對 waveform_id |
| Agent | 讀 EVT-001 與 CIR-002 的資料，再讀 evidence。把 workflow.json 中的 Draft 物件傳給 POST /api/v1/drafts，應得 201 |
| 住戶與電工畫面 | 用 GET /api/v1/events 顯示列表，再查詳情與狀態歷程。分開試核准與退回，測 409 和 422 |
| 後端 | 對齊下列三條實際查詢。消費端只收量測，異常由後端建立，不接收模擬器指定的診斷答案 |

## 目前能接到哪裡

**本機 Mock** 使用 http://127.0.0.1:8010。以下 20 條皆可試。所有 POST 是獨立格式預覽，前一個 POST 不會改變下一次 GET。工單是另一時點的範例，看到 WO-001 不代表剛才已完成核准。

**PostgreSQL 服務** 由後端另行啟動。GET /health 回傳 mode=postgres。v0.1 的 x-volttrace-mode 記錄最初的 Mock 範圍。目前後端已支援下列三條事件查詢、[調查、證據及草稿讀寫](../investigation-api.md)、核准、退回及工單清單，均須登入。請另外參考[住宅授權說明](../auth-api.md)及[實際服務 OpenAPI](../auth-openapi.json)。真實事件 ID 由伺服器建立，需先查清單，不要將 EVT-001 寫死。

| 實測過的事件查詢 | 回傳 |
| --- | --- |
| GET /api/v1/events | EventRow[]，依 opened_at、event_id 由新到舊，無結果為 [] |
| GET /api/v1/events/{event_id} | EventRow，查無事件為 404 |
| GET /api/v1/events/{event_id}/history | Change[]，從最早到最新。action 以 condition: 或 workflow: 開頭，recorded_at 是後端記錄時間 |

清單可用 asset_id、fault_type、condition_status、workflow_status 精確篩選。多條件同時成立才回傳。limit 預設 50，允許 1～100。offset 預設 0，從 0 起算。例子可直接開啟 [廚房進行中的異常](http://127.0.0.1:8010/api/v1/events?asset_id=CIR-002&condition_status=active&limit=10&offset=0)。

**兩種狀態分開解讀**。condition_status 為 active 或 recovered，workflow_status 代表人工作業進度。量測恢復不會自動核准或結案。剛建案時 workflow_status=detected，summary、draft_version 可為 null，evidence_ids 可為空陣列。只有 pending_approval 且已取得草稿版本才顯示核准選項。不要用證據 ID 取代量測 UUID，應依 Evidence.source_id 追到原始量測。

started_at 為開始連續符合條件的量測時間，opened_at 為判定成立的時間。last_at、peak_value 和 observation_count 從判定成立那筆起更新，包含恢復確認。current_ratio 的峰值為比值，leakage_ma 為毫安。Mock 廚房額定值採 10 A，獨立資料庫示範種子為 20 A，均為合成案例。請讀取各自的規則快照，勿用作實體保護設定。

## v0.1 格式預覽的 HTTP 路由

下表中的相對路徑加上 /api/v1。欄位型別與是否必填以 openapi.json 為準。

| 方法與路徑 | 用途與成功回應 |
| --- | --- |
| GET /sites | Site[] |
| GET /assets | Asset[]，含 area、rated_current_a |
| GET /assets/{asset_id} | Asset |
| GET /assets/{asset_id}/appliances | Appliance[]，running=null 代表未知 |
| GET /assets/{asset_id}/latest | Telemetry，沒有資料回 404 |
| GET /assets/{asset_id}/history | Telemetry[]，limit 預設 100，1～1000。其他迴路為 [] |
| GET /events/{event_id}/investigations | Investigation[] |
| GET /events/{event_id}/evidence | Evidence[] |
| GET /events/{event_id}/drafts | Draft[] |
| POST /drafts | Draft → 201 Draft，證據必須出自該次調查 |
| POST /events/{event_id}/approvals | {"draft_version":1} → 200 Approval |
| POST /events/{event_id}/rejections | {"draft_version":1,"reason":"請補充歷史量測"} → 200 Approval |
| GET /work-orders | WorkOrder[]，用 approval_id 追到決策 |

以下路徑**不加** /api/v1。前兩條為後端呼叫其他服務的契約預覽，不包含真實推論與查證功能。

| 方法與路徑 | 輸入及輸出 |
| --- | --- |
| POST /predict | Waveform → 200 Prediction。以 WF-001 測試，storage_key 是相對鍵，預覽不讀取檔案 |
| POST /investigate | {"event_id":"EVT-001","investigation_id":"INV-001"} → 202 Investigation，running 只代表受理 |
| POST /demo/validate | Telemetry → 200，回傳 topic、message_id，不發布或寫入 |
| GET /health | mode 與 site_id |

錯誤回應讀取 detail。未知 ID 回 404。用 draft_version=2 核准會回 409 DRAFT_VERSION_CONFLICT，重新讀取事件及草稿後再請住戶決定。空白退回理由、無效時間或未知輸入欄位回 422，detail 是含 loc、msg、type 的陣列。禁止從客戶端指定核准者身分。

## MQTT 傳輸約定

- Topic 為 `telemetry/{site_id}/{asset_id}`，範例 `telemetry/HOME-001/CIR-002`。兩個 ID 必須與 JSON 完全相符。每段限 1～64 個英數字、底線或連字號。
- UTF-8 JSON，單筆最多 16 KiB，建議每秒一筆，QoS 1，retain=false。隔離測試使用雙向 TLS。8010 是 HTTP Mock，不是 Broker。無需交換任何帳密或憑證。
- schema_version 固定字串 "1.0"，source 固定 "simulator"。時間採含時區 ISO 8601。sequence 從非負整數開始，不能替代 UUID。新量測使用新 message_id，重送保持 ID 與內容不變。
- measurements 必填 voltage_v、current_a、active_power_w、leakage_ma、humidity_pct。保留單位後綴。不得把 fault_type 或答案塞入量測。
- 較舊或相同時間的不同訊息可存檔，但不推進事件狀態。PUBACK 只代表 Broker 收到，後端建案結果請查詢事件 API。
- v0.1 尚未凍結 WebSocket、登入與額外量測請求。第一輪可用 GET 查詢，不猜測未定路徑。

## 穩定性約定

文件版本 v0.1、HTTP 路徑 v1 與量測格式 1.0 各自獨立。本輪請沿用 site_id、asset_id 和上述複數路由。若需要改必填欄位、改名或改型別，先提出新舊範例與受影響的服務，等介接雙方確認再變更。

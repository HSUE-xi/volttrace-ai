# 調查、證據與草稿串接

先看[登入與決策](auth-api.md)及[資料庫版 OpenAPI](auth-openapi.json)。以下路徑均加上 `/api/v1` 並帶入登入取得的 Bearer 權杖。只有該戶 service 帳號能寫入以下四種資料。住戶、電工、管理員和服務帳號都能查詢本戶內容。服務帳號無權核准或退回。

## 從一件事件開始

1. 以 `GET /events` 取得真實 event_id，讀取該事件的 trigger_message_id 與 opened_at。首次調查的事件狀態為 detected。
2. `POST /events/{event_id}/investigations` 傳入 `{"investigation_id":"INV-001"}`。回傳 201 Investigation。事件依序進入 analyzing、investigating，調查為 running。由呼叫方為每次新調查產生全域唯一 ID。
3. `POST /evidence` 每次送一筆證據，回傳 201 Evidence。下方是合成格式範例。請改用實際量測 UUID 和它的原始觀測時間。若使用事件的觸發量測，可配對 trigger_message_id 與 opened_at。
4. `POST /investigations/INV-001/result` 回報調查結論，回傳 200 Investigation。completed 必須已有證據。此時調查已完成，事件仍在 investigating，等待草稿。工具紀錄可省略，填寫時須提供實際工具名稱、是否成功與耗時。
5. `POST /drafts` 提交版本 1，回傳 201 Draft。服務在同一交易寫入草稿、引用關係及稽核，並將事件轉為 pending_approval。接下來由該戶 resident 做決策。

### 證據

```json
{
  "investigation_id": "INV-001",
  "evidence_id": "EV-001",
  "source_type": "telemetry",
  "source_id": "b74404ac-d459-4d71-a702-6c9389ef8ef1",
  "observed_at": "2027-01-04T10:30:00+08:00",
  "observation": "合成量測紀錄"
}
```

目前只接受可在 PostgreSQL 核對住宅、迴路、UUID 和觀測時間的 telemetry。後端以事件推導住宅與迴路。observation 由呼叫方提供，系統只核對來源關係。不同證據應使用不同的 evidence_id。

### 調查結果

```json
{
  "status": "completed",
  "tool_calls": [{"tool_name": "get_history", "success": true, "duration_ms": 12}]
}
```

failed 或 review_required 會將事件移到對應狀態，無法提交該次草稿。重試須建立新的調查。寫入工具紀錄不會觸發工具執行。外部 Agent 的 `POST /investigate` 仍由對應模組處理。

### 草稿

```json
{
  "investigation_id": "INV-001",
  "draft_version": 1,
  "summary": "合成案例，請補充歷史紀錄。",
  "evidence_ids": ["EV-001"],
  "conflicting_ids": [],
  "missing": ["歷史量測"],
  "sufficiency": "medium"
}
```

支持證據至少一筆。支持與矛盾證據不能重複或跨調查。high 不允許有矛盾或缺漏。退回之後用新 investigation_id，重新提交證據與調查結果，再交下一個連續版本。每次已完成調查只產生一版草稿。

## 讀取及重試

| 查詢 | 順序 |
| --- | --- |
| GET /events/{event_id}/investigations | 最近開始的調查在前，每筆含依回報順序排列的 tools_used |
| GET /events/{event_id}/evidence | 依 observed_at、evidence_id 由小到大 |
| GET /events/{event_id}/drafts | 最新版本在前，支持與矛盾證據各自按 ID 排序 |

相同調查識別碼、相同證據、相同調查結果或相同最新版本草稿重送不會重複寫入。已結束的調查不能追加證據。遇到 409，先重讀事件、調查及版本。401 表示需重新登入，403 表示角色不符，404 表示資源不存在或在其他住宅，422 表示欄位格式或資料限制不符。

可在全新隔離環境執行 [Docker 驗收](integration.md)。[HTTP 測試](../tests/investigation_http.py) 使用合成查證內容，串接真實 MQTT 觸發事件與 PostgreSQL，並驗證重送、跨戶、並行寫入和重啟後的結果。

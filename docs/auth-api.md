# PostgreSQL 登入與住戶決策 API

本機驗收用 [OpenAPI](auth-openapi.json) 可匯入 Postman。既有 [8010 Mock](api-v0.1/README.md) 繼續提供免登入的格式預覽。本文以下路徑均以 `/api/v1` 開頭。只有 `GET /health`、文件及登入端點可以匿名使用。健康檢查回傳 `{"mode":"postgres"}`。

## 串接順序

1. 呼叫 `POST /auth/login`。JSON 必填 `user_id`、`site_id`、`password`。認證服務會核對密碼與住宅成員資格。成功回覆包含 `access_token`、`token_type`、`expires_in`（秒）、`user_id`、`site_id`、`member_role`。勿在網址、日誌或共用文件留下密碼或權杖。
2. 後續請求使用 `Authorization: Bearer <access_token>`。用 `GET /auth/me` 取得目前身分。每個工作階段只對一戶有效，更換住宅須重新登入。服務帳號綁在單一住宅，不能取得住戶角色。
3. 呼叫 `GET /events` 或 `GET /events/{event_id}`。讀取最新 `draft_version`、`workflow_status`、`summary`、`evidence_ids`。事件歷程使用 `GET /events/{event_id}/history`。草稿使用 `GET /events/{event_id}/drafts`，按版本由新到舊排列。
4. 只有當戶 resident 可決策。electrician、admin、service 能讀本戶事件、草稿與模擬工單。[調查、證據與草稿寫入](investigation-api.md) 限 service。用戶端不能提交 user_id、角色或住宅來指定決策者。
5. `GET /work-orders` 回傳登入住宅的工單。以 `approval_id` 關聯決策。結束後 `POST /auth/logout` 回傳 204 並撤銷目前權杖。

| 請求 | JSON | 成功結果 |
| --- | --- | --- |
| POST /events/{event_id}/rejections | `{"draft_version":1,"reason":"請補充同迴路量測"}` | 200 Approval，工作流程進入 rejected，沒有工單 |
| POST /events/{event_id}/approvals | `{"draft_version":2}` | 200 Approval，工作流程進入 approved，同一筆交易新增一張 created 工單 |

示例中的第二版由後續調查產生。退回本身不會直接生成新版。核准須有已完成的調查及同一戶、同一調查的支持證據。只接受 pending_approval 的最新草稿。同一住戶重送完全相同的當前版本決策會收到原決策。版本變更、其他住戶已決策或內容衝突時，先重讀事件再交由住戶決定。禁止自動改版重送。

| HTTP | 處理方式 |
| --- | --- |
| 401 | 登入失敗、工作階段失效或權限已變更。連續 5 次錯誤密碼會暫停該帳號登入 1 分鐘 |
| 403 | 非住戶不得核准或退回 |
| 404 | 事件不存在或不在登入住宅內 |
| 409 | detail 可為 DRAFT_VERSION_CONFLICT、NOT_PENDING_APPROVAL、ALREADY_DECIDED、INCOMPLETE_DRAFT 或 INCOMPLETE_EVIDENCE |
| 422 | 檢查欄位、正整數版本及非空白理由。錯誤不回顯原始輸入 |

## 實測與邊界

在全新隔離環境依 [Docker 驗收步驟](integration.md) 執行 `sh tests/docker-flow.sh`。驗收使用隨機密碼的 6 個合成帳號，明文只在測試程序的私有暫存區使用。登入、調查、證據、草稿、決策、工單、稽核與工作階段由真實 API 和 PostgreSQL 處理。合成服務呼叫端透過 HTTP 提交查證內容。另一戶用 SQL 建立缺少證據的對照資料。沒有執行隊友的 Agent，也不會發送通知或派出真實工單。

帳號由受控佈建程序建立，未提供公開註冊。密碼使用 scrypt（N=131072，r=8，p=1），每個帳號有獨立隨機鹽。權杖含 32 位元組隨機資料，資料庫只保存其 SHA-256 摘要，固定 30 分鐘到期。API 會重新核對帳號啟用狀態、住宅及角色。設計參考 [OWASP 密碼儲存](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html) 與 [工作階段管理](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)。

API 使用獨立 vt_api 角色。住宅條件和 [PostgreSQL 列層級安全政策](https://www.postgresql.org/docs/16/ddl-rowsecurity.html) 一同限制業務資料，授權上下文只在當次交易有效。資料庫信任後端提供的上下文，請勿將 vt_api 憑證交給前端。vt_reader 是跨戶整合驗證角色，不能用於對外 HTTP。正式部署前仍需 HTTPS、正式帳號佈建與密鑰管理、外部流量管制和既有資料庫遷移計畫。

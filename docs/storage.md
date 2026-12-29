# PostgreSQL 16 資料表與 ERD

全新開發資料庫依檔名執行 [18 張基礎表](../infrastructure/postgres/01-schema.sql)、[示範資料](../infrastructure/postgres/02-demo.sql)、[測試角色](../infrastructure/postgres/03-access.sql)、[事件規則與狀態機](../infrastructure/postgres/04-events.sql) 及 [帳號、工作階段與列層級安全政策](../infrastructure/postgres/05-auth.sql)，共 21 張表。Reading 只是部分欄位，請勿用 ORM create_all 取代完整初始化。舊資料卷不會自動更新。未經授權不套用到既有資料庫。

## 住宅、量測及診斷

同一住宅內的迴路識別鍵是 (site_id, asset_id)。關聯線顯示外鍵方向與數量，欄位僅列主要識別鍵。波形與推論沿 message_id 回溯位置，原始波形留在檔案儲存。

```mermaid
erDiagram
    USERS ||--o{ SITE_MEMBERS : joins
    USERS ||--o| AUTH_ACCOUNTS : authenticates
    SITES o|--o{ AUTH_ACCOUNTS : limits_service
    AUTH_ACCOUNTS ||--o{ AUTH_SESSIONS : holds
    SITES ||--o{ AUTH_SESSIONS : scopes
    SITES ||--o{ SITE_MEMBERS : authorizes
    SITES ||--o{ ASSETS : contains
    ASSETS ||--o{ APPLIANCES : supplies
    ASSETS ||--o{ TELEMETRY : measures
    ASSETS ||--o{ RULE_PROGRESS : tracks
    RULE_PROGRESS {
        varchar site_id PK,FK
        varchar asset_id PK,FK
        text fault_type PK
        timestamptz last_at
        timestamptz candidate_at
        text parameters
    }
    TELEMETRY o|--o{ EVENTS : triggers
    TELEMETRY ||--o{ WAVEFORMS : captures
    WAVEFORMS ||--o{ PREDICTIONS : classifies
    ASSETS ||--o{ EVENTS : triggers
    SITE_MEMBERS ||--o{ APPROVALS : reviews
    USERS {
        text user_id PK
    }
    SITES {
        varchar site_id PK
    }
    ASSETS {
        varchar site_id PK,FK
        varchar asset_id PK
        numeric rated_current_a
    }
    TELEMETRY {
        uuid message_id PK
        varchar site_id
        varchar asset_id
        timestamptz observed_at
        timestamptz received_at
        jsonb payload
    }
```

每個 message_id 在整套系統必須唯一。相同內容重送回傳 False，內容不同則拋出 MessageConflict。history 使用已授權的住宅與迴路查詢，依時間倒序，最多 1000 筆。呼叫者負責授權，Mock API 仍只顯示範例。

## 調查、核准與工單

第六份初始化腳本 [06-investigations.sql](../infrastructure/postgres/06-investigations.sql) 加入四個索引與服務角色的住宅隔離政策。每個事件同時只能有一次 running 調查。vt_api 只能核對 telemetry 的 message_id、site_id、asset_id、observed_at。工具紀錄跟隨調查的住宅範圍。調查、引用及狀態寫入共用事件列鎖，交易失敗時回滾。見[調查 API](investigation-api.md)。

```mermaid
erDiagram
    EVENTS ||--o{ INVESTIGATIONS : investigates
    EVENTS ||--o{ EVIDENCE : scopes
    INVESTIGATIONS ||--o{ TOOL_CALLS : invokes
    INVESTIGATIONS ||--o{ EVIDENCE : gathers
    TELEMETRY o|--o{ EVIDENCE : supports
    INVESTIGATIONS ||--o{ DRAFTS : produces
    DRAFTS ||--o{ DRAFT_EVIDENCE : cites
    EVIDENCE ||--o{ DRAFT_EVIDENCE : explains
    EVENTS ||--o{ APPROVALS : receives
    DRAFTS ||--o| APPROVALS : decides
    SITE_MEMBERS ||--o{ APPROVALS : reviews
    APPROVALS ||--o| WORK_ORDERS : permits
    EVENTS ||--o{ AUDIT_LOGS : records
    EVENTS ||--o{ JOBS : schedules
    EVENTS {
        text event_id PK
        varchar site_id FK
        varchar asset_id FK
        text condition_status
        text workflow_status
    }
    DRAFTS {
        text event_id PK,FK
        int draft_version PK
        text investigation_id FK
    }
    APPROVALS {
        text approval_id PK
        text event_id FK
        int draft_version FK
        text user_id FK
        text decision
    }
    WORK_ORDERS {
        text work_order_id PK
        text approval_id FK,UK
        text status
    }
```

- 每個迴路同一故障類別同時只允許一件 active 事件。設備恢復與人工處理狀態可分開更新。
- 證據與草稿須屬於同一調查。量測型證據還要符合事件的住宅與迴路。
- 每版草稿只允許一次決策，限當戶 resident。退回必填原因，只有 approve 能建立工單，每次核准最多建一張。
- [登入與決策 API](auth-api.md) 在單一交易內鎖定事件，檢查最新草稿、住戶和決策重送，寫入狀態與稽核。工具權限及背景工作調度另行處理。

實測與重現方式見[整合驗收](integration.md)。僅測 SQL 編譯與 SQLite 時可執行 `uv run python -m pytest tests/test_store.py`。

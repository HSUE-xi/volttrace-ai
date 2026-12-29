# PostgreSQL 16 資料表與 ERD

[建表 SQL](../infrastructure/postgres/01-schema.sql) 是 18 張表的定義來源，僅用於新建的開發資料庫。另附[示範資料](../infrastructure/postgres/02-demo.sql)及[收件與驗證角色](../infrastructure/postgres/03-access.sql)。SQLAlchemy 的 Reading 是收件端使用的欄位子集，請勿以 ORM create_all 取代完整初始化。

## 住宅、量測及診斷

同一住宅內的迴路識別鍵是 (site_id, asset_id)。關聯線顯示外鍵方向與數量，欄位僅列主要識別鍵。波形與推論沿 message_id 回溯位置，原始波形留在檔案儲存。

```mermaid
erDiagram
    USERS ||--o{ SITE_MEMBERS : joins
    SITES ||--o{ SITE_MEMBERS : authorizes
    SITES ||--o{ ASSETS : contains
    ASSETS ||--o{ APPLIANCES : supplies
    ASSETS ||--o{ TELEMETRY : measures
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
- 表結構已建立。登入、判斷是否最新草稿、事件轉移、工具權限與背景工作調度仍需應用程式實作。

實測與重現方式見[整合驗收](integration.md)。僅測 SQL 編譯與 SQLite 時可執行 `uv run python -m pytest tests/test_store.py`。

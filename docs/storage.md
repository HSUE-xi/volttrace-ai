# 量測儲存

`backend.modules.telemetry.store` 使用 SQLAlchemy 2.0 非同步引擎。由呼叫端傳入受管的 PostgreSQL asyncpg 連線 URL，請勿寫入 repo。此模組不自動建表，不讀取 .env。正式資料庫需另行準備 telemetry 表與索引，尚未套用任何遷移。

```mermaid
erDiagram
    TELEMETRY {
        uuid message_id PK
        varchar site_id
        varchar asset_id
        timestamptz observed_at
        json payload
    }
```

每個 message_id 在整套系統必須唯一。相同內容重送回傳 False，內容不同則拋出 MessageConflict。history 使用已授權的住宅與迴路查詢，依時間倒序，最多 1000 筆。呼叫者負責授權，Mock API 仍只顯示範例。

執行 `uv run python -m pytest tests/test_store.py` 可驗證 PostgreSQL SQL 編譯，以及 SQLite 記憶體中的儲存、重送和隔離行為。正式驗收仍須以 PostgreSQL 實測並行寫入與重啟。

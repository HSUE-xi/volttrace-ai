# 共用資料契約 v0.1

以 [Pydantic 模型](../shared/contracts.py) 為準。保留既有 Telemetry 訊息版本 1.0，v0.1 指整份規格草案。執行 `uv run python -m shared.export` 可取得九個 JSON Schema。各模型獨立使用，跨欄位條件仍需後端驗證。

- 模擬器送 [Telemetry](../shared/examples/telemetry.json)，以 message_id 去重。不可附故障答案。Waveform 使用 message_id 指向原量測，只傳相對儲存鍵。
- Prediction 以 waveform_id 關聯波形，標籤由模型定義。不得將模型分數解讀為根因可信程度。
- Event 描述異常與處理狀態。Investigation 記錄查證，Evidence 保留原始來源。Draft 以調查 ID 和草稿版本追蹤，支持與矛盾證據需分列。
- Approval 為決策紀錄，退回必填原因。WorkOrder 透過 approval_id 追溯核准。正式服務須由登入身分驗證住戶、事件、證據歸屬與版本，並確保每次有效核准只建一張工單。資料格式驗證本身不授權。
- [流程範例](../shared/examples/workflow.json) 包含上述八種後續資料的不同階段快照，僅供離線測試，不代表服務已有核准功能。

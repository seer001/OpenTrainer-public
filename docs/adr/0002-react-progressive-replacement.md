# ADR-0002：React 漸進替代 Streamlit

- 狀態：Accepted
- 日期：2026-07-25
- 決策者：專案 owner

## Context

React/FastAPI 已具備主要路由與良好工程基礎，但 Training Planning、週報、完整負荷、統計、跑步動態、騎乘、乳酸閾值、恢復趨勢與 sync 操作仍由 Streamlit 完整承載。立即切掉 Streamlit 會讓主要使用流程退化；把 Streamlit 永久保留則會擴大雙 UI 成本。

## Decision

- React 維持主要入口與最終唯一 Experience UI。
- 未達 parity 的 React 頁面必須顯示「開啟舊版完整功能」入口與缺少能力清單。
- 每一條 Streamlit route 獨立搬移、驗證、觀察與退役；不做整套一次切換。
- Python Analysis Core 是共享計算層，不因 Streamlit route 退役而重寫或刪除。
- 高風險維運（credential、restore、schema upgrade）維持 CLI-only。

## Consequences

- 使用者在遷移期仍能完成完整流程，也能理解新舊介面的能力差異。
- FastAPI 必須補齊 typed contract，而不是讓 React 複製 Streamlit 內部資料操作。
- 每一條 route 都有可獨立排程與驗收的 parity 工作包。
- Streamlit 修正只處理安全、資料正確性或退役所需問題，不再加入新的 Experience-only 功能。

## Verification

- 路由退役條件依 [ADR-0006](0006-streamlit-retirement-gate.md)。
- 能力 owner 與缺口依 [CAPABILITY_MATRIX.md](../../CAPABILITY_MATRIX.md)。
- 每次 route 狀態改變需更新 CHANGELOG。

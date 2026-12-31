# ADR-0001：三層產品架構

- 狀態：Accepted
- 日期：2026-07-25
- 決策者：專案 owner

## Context

專案從本機 archive，演進成 Python/Streamlit 分析工作台，再加入 FastAPI/React。三個階段同時存在，造成資料保存、公式與 UI 功能被當成同一平面產品；React 工程框架已成主要入口，但仍缺 Streamlit 的多項核心能力。

## Decision

產品明確分為：

1. **Archive Core：**同步、raw、SQLite、migration、replay、backup/restore、jobs/cursors、local event ledger、doctor。
2. **Analysis Core：**全部公式、versioned snapshot、provenance、coverage、freshness。
3. **Experience Layer：**FastAPI contract、React 主介面與過渡期 Streamlit。

Archive Core 與 Analysis Core 不依賴特定 UI。React 不直接讀 SQLite、raw 或重寫公式；Streamlit 退役不刪除 Python Analysis Core。

## Consequences

- 資料可恢復性與分析正確性不再以頁面是否可開啟判定。
- FastAPI 成為 React 的正式資料與操作邊界。
- 功能 owner 可明確指定，避免同一公式在兩個前端漂移。
- 三層各自需要測試與健康狀態，整體 `/health` 不能只回單一布林值。
- 短期仍需維護兩套 UI，但這是受 gate 約束的過渡狀態。

## Verification

- [PRODUCT_CHARTER.md](../../PRODUCT_CHARTER.md) 依三層描述核心旅程。
- [CAPABILITY_MATRIX.md](../../CAPABILITY_MATRIX.md) 為每項能力指定 owner 與 UI 狀態。
- 新 React 分析頁只消費 typed API，不新增前端公式實作。

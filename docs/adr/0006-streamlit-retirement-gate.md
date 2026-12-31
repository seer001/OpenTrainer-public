# ADR-0006：Streamlit 逐路由退役 gate

- 狀態：Accepted — 已於 `1.0.0`（2026-08-25）執行完畢
- 日期：2026-07-25（退役完成：2026-08-25）
- 決策者：專案 owner

## Context

Streamlit 曾是週報、完整負荷、Planning、跑步動態、騎乘、乳酸閾值、完整恢復與同步操作的唯一或最完整介面。「React 頁面存在」不足以證明可退役 legacy route，因此需要一組可機器檢查的證據門檻。

## Decision

每條 Streamlit route 必須同時具備以下證據才可開始退役：

1. typed API contract 測試。
2. legacy 固定 fixture parity。
3. 代表性資料庫副本的唯讀 smoke。
4. loading、empty、missing、partial、typed error、unexpected error 狀態。
5. 390/768/1440 RWD、axe、鍵盤操作。
6. 維護者驗收。

通過後採兩階段退役：

1. 先從 legacy 導覽隱藏，保留 deep link 並顯示 deprecation banner。
2. 保留至少一個正式版本且觀察至少 14 天；期間沒有 blocker 才刪除 route。

刪除 Streamlit route 不代表刪除 Python 計算、parser、fixture 或資料契約。任何觀察期 blocker 都會停止退役並恢復可見入口。

退役期間，權威狀態登錄在一份 default-deny 的機器可檢查 registry，由
`scripts/check_streamlit_retirement.py` 在 CI 與 release builder 內強制執行：
`active` 的 route 全部 legacy 檔案必須存在；`observing` 需先通過全部 evidence
gate、維護者驗收、零 blocker 與正式 `hidden_in` 版本；`approved` 仍不可刪檔；
只有 `retired` 可移除檔案，且 `removed_in` 必須晚於 `hidden_in` 並滿足 14 天觀察。

## Outcome

12 條 route 於 `0.6.0` 隱藏主導覽並進入觀察。阻擋問題修正後，觀察期重新
開始並取得 14 個連續合格日。

`1.0.0` 依此結果刪除全部 12 條 route、`analysis/app` 套件、legacy launchd
service、`streamlit`／`plotly` 依賴，以及退役期間才需要的 registry 與觀察
檢查器。Python Analysis Core、parser、fixture 與資料契約全部保留——這正是本
gate 一開始就要求區分的東西。`analysis/app/_sync.py` 因為是 React API 的
相依，改名為 `analysis/sync_adapter.py` 保留。

## Consequences

- 退役以 route 為單位，不等待全站一次完成。
- 需要保存 legacy fixture 到 parity 驗收結束。
- 每個 React 頁面必須能揭露資料不足與錯誤，不能用空畫面假裝成功。
- `Deprecated` 是遷移狀態，不是刪除授權。
- 退役完成後，registry 與觀察檢查器本身也隨之移除；公開決策摘要保留在本 ADR。

## Verification

- [CAPABILITY_MATRIX.md](../../CAPABILITY_MATRIX.md) 記錄每項能力的 owner。
- 合成 fixture、API contract、RWD、無障礙與鍵盤測試保留在測試套件。
- CHANGELOG 記錄公開基線之後的使用者可見變更。

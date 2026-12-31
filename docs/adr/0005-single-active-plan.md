# ADR-0005：Training Planning 唯一 active plan

- 狀態：Accepted
- 日期：2026-07-25
- 決策者：專案 owner

## Context

資料庫可同時存在 active 與多份 draft。現有 Dashboard、Activities 與 Planning 查詢曾聚合 17 份非 archived plan，造成每週 workout、時間與 load 被重複放大。產品缺少一致的預設 plan 所有權規則。

## Decision

- 同一時間只允許一份 `active` plan，DB 使用 partial unique index 強制。
- Dashboard、Activities、Planning 預設只讀 active plan。
- Draft 只能以明確 `plan_id` 預覽，不加入預設聚合。
- 啟用新 plan 時，既有 active 在同一 transaction 轉為 `archived`。
- Active plan 不可 hard-delete；必須先 archive。
- Draft 可刪除，但操作需要明確 plan id 與確認。
- Archived 只在 history 顯示。
- Workout matching 不匹配 `rest`，不跨 sport fallback；低信心回無候選與原因。

## Consequences

- 舊資料 migration 必須決定唯一 active，並在候選 DB 驗證。
- 所有 planning repository/service/API/UI 都要共用同一 lifecycle。
- 預覽 draft 不再透過全域狀態暗中改變 Dashboard。
- 啟用操作是會影響現行訓練安排的重要 mutation，必須有清楚確認與 audit event。

## Verification

- 17 plans/1 active fixture 的 Dashboard、Activities、Planning 只聚合 active。
- 同時寫入第二份 active 由 DB 拒絕。
- activate 新 plan 後舊 plan 變 archived，且事件帳本可 replay。
- rest/cross-sport/low-confidence matching fixtures 回正確原因。

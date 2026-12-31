# ADR-0003：Archive v2、完整 replay 與本機事件帳本

- 狀態：Accepted
- 日期：2026-07-25
- 決策者：專案 owner

## Context

原始產品承諾 raw 可在 schema 變更後重新解析，但現有 `reparse` 只涵蓋部分 API JSON。PR、badges、LT、streams、laps、zones、RR、部分 FIT/手動匯入與本機狀態尚不能從 raw 完整重建；absolute `raw_files.path` 與同名 FIT 也破壞可攜性。

## Decision

### 外部資料

- 所有外部 payload 必須 **先 archive、後 parse**。
- Blob 以 SHA-256 content address 儲存；capture 另外記錄 relative path、domain、source key、capture time、parser version、parse status 與 error。
- 解析失敗保留 blob 與 failed capture，不刪除證據。
- duplicate blob 若 projection 缺失，必須允許 repair replay。

### 歷史資料

- 過去未保存原始 payload 的資料以 canonical `legacy_db_seed` export 補足現況重建。
- `legacy_db_seed` coverage 必須標示不是 Garmin 原始 payload，不可混稱 raw。
- 舊 raw 在完整 replay 通過且經兩個完整備份週期前不得刪除。

### 本機資料

- annotation、plan、equipment、preference、saved view、note、health event 等本機寫入，同步產生 immutable event。
- projection 必須可 idempotent replay；匯出 outbox 保存必要順序與版本。

### 完整 replay

`archive replay --target-db` 從空 DB 建 schema，依序重播 external captures、legacy seed、本機事件，重建 analysis，再與正式 DB 對帳 table counts、natural keys、coverage 與關鍵 aggregate。

## Consequences

- Archive storage 會增加，但資料來源、解析錯誤與修復行為可追溯。
- migration 必須同時考慮 blob/capture、local ledger 與 projection 版本。
- 「備份還原」與「archive replay」成為兩個不同且都要驗證的恢復路徑。
- 對帳差異必須是明確 failure，不能以「大致相同」驗收。

## Verification

- `archive verify` 檢查 digest、path、capture 與 projection coverage。
- 空 DB replay fixture 覆蓋 raw filename collision、duplicate blob/projection missing、malformed FIT 與 local event。
- 正式 replay 只對候選 DB 執行，通過後才允許 raw 清理。

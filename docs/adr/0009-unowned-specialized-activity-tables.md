# ADR-0009：無 parser owner 的專項活動資料表採版本化觀察

狀態：Accepted
日期：2026-07-25

## 背景

`activity_splits_auto`、`activity_best_efforts`、`strength_sets` 與
`swim_lengths` 已存在於 SQL migration，但目前 committed source 沒有 parser
會寫入，也沒有正式產品 consumer。Archive replay 會保留這些表，不代表產品已擁有
其資料契約。直接移除可能破壞既有本機資料；無限期保留則會讓 schema 與能力矩陣誤導。

## 決策

- `0.2.0` 起由 release preflight 記錄四張表的正式唯讀 row count，作為第一個觀察版本。
- 若後續加入可重現的 golden parser fixture 並能產生資料，必須同時指定 parser owner、
  natural key、Archive replay projector 與 Activity Detail consumer。
- 若連續兩個正式版本的 row count 都為零，且仍沒有 parser owner，四張表標記為
  `removal-candidate`；在 `1.0.0` 以新的 removal ADR 與 forward-only SQL migration
  移除。
- 任一表在正式資料中非零時，不得只因缺少 UI 而刪除；先建立私密 export、確認來源與
  consumer 決策。
- `personal_records` 與 `badges` 不在此決策範圍，因為已有同步 owner 與 Statistics
  consumer。

## 驗證與紀錄

每個正式版本在 release evidence 中保存：

1. schema head 與完整 build ID；
2. 四張表各自 row count；
3. parser owner／consumer 是否存在；
4. 若為非零，Archive replay 前後的 count 與 natural-key 對帳。

歷史 plan 的「空表」觀察不算正式版本證據，不能用來縮短兩個版本的觀察期。

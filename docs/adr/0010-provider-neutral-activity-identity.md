# ADR-0010：Provider-neutral 活動身分

- 狀態：Accepted
- 日期：2026-08-25
- 決策者：專案 owner

## Context

專案原本是 Garmin 專用工具，`activities.garmin_activity_id INTEGER UNIQUE`
把單一廠商的主鍵當成每一筆活動的自然鍵。

產品方向改為「讓使用者擺脫對單一平台的資料儲存依賴」之後，這個設計有三個問題：

1. 第二個來源（Strava、Polar、Suunto、手動輸入）沒有地方記錄自己的識別碼。
2. 只要出現第二個來源，`UNIQUE` 就會在去重時撞車。
3. 程式碼裡已經存在一條隱性的第二自然鍵：FIT 檔沒有 Garmin ID，所以
   `fit_import` 改用 `(start_time, sport)`。這條規則從未被明確定義過。

同時，`sync.upsert.Source`（`API` / `FIT` / `MANUAL`）看起來像是來源，其實是
**寫入優先權**——FIT 逐欄勝過 API。這兩個概念被混在一起。

## Decision

**分離兩個概念。**

*寫入優先權*由 `sync.upsert.Source` 繼續擁有，語意不變。

*提供者身分*由 `activities` 上的一對新欄位擁有：

```
source              TEXT NOT NULL DEFAULT 'unknown' CHECK (trim(source) <> '')
source_activity_id  TEXT
UNIQUE (source, source_activity_id) WHERE source_activity_id IS NOT NULL
```

四個具體決定：

- **`source` 是開放文字，不是列舉。** 與 `activity_laps.source`、
  `activity_data_coverage.source` 一致。新增 Strava 或 Polar 必須是寫一個
  adapter，不是改 schema。已知字彙記錄在 `sources.identity.KNOWN_SOURCES`，
  那是說明文件，不是約束。
- **`source_activity_id` 是 TEXT。** Strava 的 ID 超出舒適的整數範圍，而檔案
  匯入根本沒有提供者 ID。Garmin adapter 在自己的邊界上轉回 int。
- **UNIQUE 是 partial index。** 沒有提供者 ID 的列（檔案匯入、手動輸入）不能
  因為共用一個 NULL 而互相碰撞。
- **身分成對移動。** `sources.identity.activity_conflict_keys` 決定 upsert 的
  自然鍵；`sync.upsert._resolve_identity` 保證兩個欄位永遠一起變動。

### 跨來源衝突規則

由「誰真的持有提供者 ID」決定：

| 情況 | 行為 |
|---|---|
| 寫入方沒有 ID（FIT 檔、GPX 上傳），既有列有 ID | 保留既有身分。寫入方仍可貢獻欄位，但不能替一筆已被真實提供者識別的資料改標籤。 |
| 寫入方有 ID，既有列沒有（`unknown` 或檔案匯入） | 採用寫入方的身分對。 |
| 兩邊都有 ID 且不同 | 保留既有。這是跨來源重複，不是修正。 |

最後一條是刻意的：**看得見的重複可以由人解決，被默默改寫的身分不行。**
同樣的保守原則寫進了 `sources.identity.is_same_workout`——寧可漏配對，
不可誤合併。

## Migration

Migration 025 重建 `activities`，並把舊欄位刪除而非保留為 deprecated。理由是
SQLite 無論如何都不能就地移除 UNIQUE 欄位的索引，而讓同一個邏輯身分同時受兩個
獨立約束保護，正是這次遷移要消滅的 bug。

回填只依據列上實際存在的證據：有 `garmin_activity_id` 的是 `garmin`，能從
`fit_file_path` 副檔名判讀的標成 `fit`／`gpx`／`tcx`，其餘保持 `unknown`，
不猜測一個可能從未參與過的提供者。

重建過程必須關閉 foreign keys。`defer_foreign_keys` **不足夠**：它只延後約束
*檢查*，父表被 DROP 時 `ON DELETE CASCADE` 照樣觸發，會靜默刪光 18 個子表的
資料。這在演練中被實測驗證過。migration runner 因此在每個 migration 之後強制
恢復 foreign keys 並執行 `foreign_key_check`，讓設定無法外洩到下一個 migration。

## Verification

使用含多個 FK 子表的合成資料庫副本演練：

- activities、records、laps 與 zones 在表重建後全數保留。
- 有來源證據的列正確回填，未知來源維持 `unknown`。
- `PRAGMA foreign_key_check` 與 `integrity_check` 皆通過。
- 遷移後強制完整重算，衍生分析與遷移前逐值相同。

## Consequences

- `garmin_activity_id` 從 API 回應與 CLI 介面消失。`exclude` 改收內部 activity
  id——那是每個來源都共有、且儀表板 URL 已經在用的識別碼。
- 新增來源的成本降到「一個 adapter + 一個 `KNOWN_SOURCES` 條目」。
- 跨來源重複目前只是被保守地保留下來，尚未提供合併 UI。那是後續工作。

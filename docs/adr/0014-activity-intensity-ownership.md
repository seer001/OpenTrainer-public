# ADR-0014：活動強度與串流語意由 Analysis Core 擁有

- 狀態：Accepted
- 日期：2026-08-31
- 決策者：專案 owner
- 相關：ADR-0001（三層產品）、ADR-0003（archive-before-parse）、ADR-0004（缺值契約）

## Context

活動詳情頁已能畫出心率、配速、功率、步頻與 GPS 路線，但目前只有前端最多
2,000 點的呈現資料，沒有可追溯的個人強度基準、time-in-zone 或跑走比例。
若 React 直接依圖表 min/max 分區，歷史活動會因顯示範圍而改變答案，也會讓 Python
與 TypeScript 各持有一份公式。

來源語意也尚未完全正規化：Garmin running stream 的 `directRunCadence` 是半步頻，
而 summary 與 `directDoubleCadence` 是完整 steps/min；walking 已是完整 steps/min，
cycling 則是 rpm。將所有 cadence 一律乘二會修好跑步、同時破壞走路與單車。
Garmin lactate-threshold latest payload 也可能同時帶 running、cycling 欄位；若不讀
`power.sport`，同一個功率值可能被錯誤歸給另一項運動。

另外，歷史活動只能使用活動開始以前已存在的 threshold。用今天的 LTHR、LT pace
或 FTP 回套過去，會造成無法重現的 future-data leakage。

## Decision

### 1. Source adapter 先正規化語意

`activity_records` 的 canonical cadence 為：

- running／trail／track／treadmill／hiking：完整 steps per minute；
- walking：完整 steps per minute；
- cycling：revolutions per minute；
- 未知 sport：不做破壞性倍率推測。

Garmin parser 依 sport 選 descriptor；running-family 優先
`directDoubleCadence`，只有 `directRunCadence` 時才在已知 sport 內轉為完整步頻。
Walking 與 cycling 不套 running 倍率。Parser 與 projection version 必須分開記錄：
archive capture 保留當時 parser provenance，`activity_data_coverage.parser_version`
記目前資料列由哪版 projector 產生。

歷史修復只能由明確 raw capture 或足夠證據產生計畫；apply 使用 cadence-only update，
不得以舊 capture 全列覆寫可能由 FIT 後續補入的心率、GPS 或其他欄位。沒有 raw 的
ratio heuristic 預設只報告、不自動套用。

### 2. Sport ownership 是 threshold 身分的一部分

LTHR、threshold pace、running threshold power 與 cycling FTP 都帶 sport、source date、
method 與 quality。`lt_estimates` 的自然鍵包含 sport；Garmin latest envelope 依來源欄位
拆成零或多筆 sport-owned rows。Unknown／stale power 不猜 sport，也不當 current basis。

Running threshold power 永遠不使用 cycling FTP；cycling 也不把 running power 當 FTP。
缺少可靠 basis 時，API 回 missing/stale reason，不畫區間。

### 3. 歷史活動使用 as-of resolver

每個 basis 必須符合 `source_date <= activity.start_time/local_date`。來源優先序、有效期、
cutpoints、邊界 inclusivity 與 algorithm version 只在 Python Analysis Core 定義。
Current profile 若沒有可重建的 effective date，不可默默回套到更早活動。

心率採四個 cutpoints／五區作 canonical contract；legacy 五值陣列在相容窗口內可讀，
第五值只視為 deprecated terminal cap，新回應與新寫入使用四值。

### 4. 完整串流才擁有 duration 分析

Time-in-zone、pause/gap 與 running／walking／stopped／unknown 時間直接讀完整、有序的
`activity_records`。前端 `max_points` 降採樣只供呈現，不得成為計算分母。

相鄰 timestamp 只有在正 delta 且不超過演算法 gap 上限時累加；最後一點不虛構時間。
跑走比例的分母只含 running + walking，stopped、unknown、gap 分開回傳。

### 5. API 回傳分析結果，React 只呈現

FastAPI 回傳 versioned basis、zone boundaries、point zone/state、time-in-zone、coverage 與
provenance。React 可以格式化、同步游標、顯示色帶／文字／圖樣及可讀表格，但不得重算
threshold、zone 或跑走分類。

Presentation downsampling 必須優先保留第一／最後點、gap、zone/state transition 及其相鄰
點，再於剩餘配額保留 extrema；不得把轉折平均掉。

## Consequences

- 新增 activity-intensity Analysis Core、typed API 與 algorithm version。
- Garmin stream 與 LT parser 升版；既有 raw capture 可重投影，但資料修復維持獨立
  dry-run/apply 維運動作，不藏在 schema migration 或一般啟動流程。
- `lt_estimates` 需要能同時保存同日不同 sport 的估計；schema migration 必須先在正式
  DB 候選副本演練。
- 圖表顏色只是 presentation token；API 使用 stable semantic zone key，且 UI 仍需文字、
  legend／pattern 與 accessible table，不能只靠顏色。
- 計算成本高於前端直接看 2,000 點，但單活動完整串流可在 SQLite/Python 內有界處理；
  若未來需要 cache，cache key 必須含 source revision、basis provenance 與 algorithm version。

## Verification

- Parser fixtures分別涵蓋 running half/double cadence、walking spm、cycling rpm 與 unknown sport。
- Archive replay 測試證明 v1 capture 可由目前 projector 產生 canonical rows，且 capture
  provenance 不被改寫。
- Property／boundary tests 證明所有 zone 邊界不重疊、不留洞，pace 反向尺度正確。
- API tests 證明 future threshold 不可見、running/cycling power 不交叉、`max_points` 不改
  duration 結果。
- Repair dry-run 對 DB 零變更；apply 只改 cadence 與 coverage version，其他 record columns、
  laps、zones、GPS 全部保持。

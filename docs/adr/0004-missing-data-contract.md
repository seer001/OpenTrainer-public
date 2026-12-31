# ADR-0004：缺資料、過期資料與零值契約

- 狀態：Accepted
- 日期：2026-07-25
- 決策者：專案 owner

## Context

目前正式 sleep stages/score 可能全部缺失，但 Recovery 介面曾顯示 `0`、`current` 與紅色狀態。RR 也可能因裝置未提供而永久為零筆。將「沒有資料」轉成數值 0 會產生錯誤健康結論，也讓 capability health 失真。

## Decision

所有可缺失指標都必須同時傳達：

- `state`：`current`、`stale`、`missing` 或 `not_provided`。
- `value`：只有真的有觀測或計算結果時才存在；真實 0 可保留為 0。
- `source_date`／coverage。
- `source` 與必要 provenance。
- `reason`：使用者可理解的資料不足、過期或裝置能力原因。

其他規則：

- 圖表在缺資料區段斷線，不補 0。
- Missing 不觸發紅/綠表現判斷。
- Recovery 沿用「至少兩個 fresh physiological components」才形成整體分數的規則。
- RR 是 optional capability；裝置未提供時是 `not_provided`，不拖累 DB/archive/sync 整體健康。
- Sleep ownership：FIT 擁有 stages/duration；Garmin API 擁有 sleep score 與補充欄位。來源缺失不得互相以 0 覆蓋。

## Consequences

- DTO 與 UI 需要呈現狀態物件，而非只有 nullable number。
- fixture 必須分辨 missing、stale、not_provided 與 observed zero。
- aggregation、圖表 domain、badge 與 color mapping 都要避免將 null coercion 成 0。

## Verification

- 全 sleep-null fixture 不顯示 0、current 或 red。
- 真實 0 fixture 仍能顯示 0 並保留來源。
- stale snapshot 顯示 source date/reason；missing gap 不連線。
- capability `/health` 對 optional RR 回明確原因。

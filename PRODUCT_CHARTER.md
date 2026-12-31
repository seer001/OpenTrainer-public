# OpenTrainer 產品章程

狀態：**權威文件（Authoritative）**

核准日期：2026-07-25（`1.1.1` 更新：2026-09-01）

適用範圍：Archive Core、Analysis Core、React Experience

目前 source release 為 `1.1.1`、SQL migration head 為 v33。12 條 Streamlit
route 已完成退役 gate 並在 `1.0.0` 刪除，React/FastAPI 是唯一 UI；部署事實
仍必須以 artifact、`/meta` 與 doctor 確認。退役不會補齊歷史資料 coverage，
`partial` 的資料域仍明確標示為 partial。

## 1. 產品使命

OpenTrainer 是單一使用者、本機優先的運動與健康資料系統。它的首要責任是讓使用者能長期保存、驗證、重建並理解自己的 Garmin、FIT 與本機補充資料，而不把資料存續綁定在任何一個 UI、雲端服務或特定分析版本。

產品成功不是「頁面很多」，而是下列三件事能同時成立：

1. 資料可攜、可驗證、可恢復。
2. 計算有來源、版本與缺資料語意。
3. 使用者能在一致的繁中介面完成核心工作流，且 UI 轉換不會犧牲既有能力。

## 2. 目標使用者與部署邊界

- 主要使用者：管理個人訓練、恢復與健康紀錄的單一使用者。
- 主要平台：macOS 本機安裝，搭配 CLI、launchd 與瀏覽器 UI。
- 網路邊界：Dashboard 只允許 loopback 位址 `127.0.0.1`、`localhost`、`::1`。
- 信任模型：應用程式沒有多使用者登入、角色權限或遠端存取控制，不支援未認證 LAN／外網部署。
- 資料邊界：SQLite、raw archive、備份、log、匯出、notebook output 與 Garmin session token 都視為敏感個人資料。

## 3. 三層產品模型

### 3.1 Archive Core

Archive Core 是不可退化的基礎層，負責：

- Garmin Connect、USB FIT、手動 FIT／GPX／TCX 的擷取與匯入。
- 外部 payload 的原始保存、內容雜湊、來源與解析 provenance。
- SQLite migration、資料投影、備份、驗證、還原與完整 replay。
- durable sync jobs、各資料域 cursor、錯誤保留、retry／resume。
- 本機 annotation、plan、equipment、preference、saved view、note 與 health event 的事件帳本。
- schema、archive、sync、backup 與 runtime 健康狀態。

核心承諾：正式資料狀態最終必須能由空資料庫，透過外部 archive、`legacy_db_seed` 與本機事件帳本完整重建。`legacy_db_seed` 必須明確標記為相容性來源，不能冒充 Garmin 原始 payload。

### 3.2 Analysis Core

Analysis Core 是唯一公式擁有者，負責：

- TRIMP、CTL／ATL／TSB、A:C、monotony、strain 與 relative TRIMP。
- Garmin／effective VO₂、marathon shape、Daniels paces、PB 與 race prognosis。
- recovery、RHR、HRV、sleep、sleep debt、體重與體脂趨勢。
- running form、LT／DFA、cycling、statistics、weekly report。
- Training Planning 的目標、階段、生成、readiness、adaptation、matching、adherence 與 feasibility。
- versioned snapshots、source／built revision、algorithm version、coverage 與 invalidation。

所有正式公式由 Python 計算。UI 只呈現結果，不實作第二套計算邏輯。

### 3.3 Experience Layer

Experience Layer 負責操作與呈現：

- React／FastAPI 是唯一 UI。
- FastAPI 是 React 的資料與操作邊界；React 不直接存取 SQLite 或 raw archive。
- 每個模組必須揭露缺少的能力與資料不足原因，不得以空畫面假裝成功。
- UI 退役不刪除 Python Analysis Core；計算、parser 與資料契約獨立於呈現層存活。

## 4. 核心使用旅程

### 4.1 保存與同步

使用者能同步 Garmin 資料、匯入裝置或手動檔案，看到 durable job 的進度、partial error、資料 coverage 與 retry／resume 結果。外部內容必須先 archive、後 parse。

### 4.2 驗證與恢復

使用者能驗證最近或全部備份、在不修改正式資料的情況下演練 restore，並能從空資料庫 replay 後與正式資料對帳。

### 4.3 回顧活動與健康

使用者能搜尋與篩選活動、檢視可信的 streams／laps／zones／route、編輯本機 metadata，並在缺資料時看見 `missing`／`stale`／`not_provided`，而不是誤導性的 0。

### 4.4 計畫與執行

使用者能建立 draft、預覽、啟用唯一 active plan、檢視 readiness／feasibility、調整與追蹤 adherence。預設聚合只讀 active plan；draft 必須以明確 `plan_id` 預覽。

### 4.5 分析與報告

使用者能取得負荷、體能、跑步動態、閾值、騎乘、週報與統計能力，並同時看到資料 coverage、algorithm version、basis、quality 與資料不足原因。

## 5. 不可妥協原則

1. **隱私優先：**真實 DB、raw、報告與非空 notebook output 不得進入 Git；所有 refs 都必須通過同一 privacy scanner。
2. **可重建優先：**不能只依賴當下 SQLite；所有外部資料與本機寫入都必須有可 replay 的來源。
3. **缺資料不是零：**`missing`、`stale`、`not_provided` 與數值 0 是不同狀態。
4. **單一產品事實來源：**本章程、[能力矩陣](CAPABILITY_MATRIX.md)、[路線圖](ROADMAP.md)、[ADR](docs/adr/README.md) 與 [CHANGELOG](CHANGELOG.md) 是現況依據。
5. **可重現發布：**同一 committed ref 的 artifact 內容必須可重現，且 CLI、UI、wheel、runtime 與 `/meta` 必須指向相同 build。
6. **安全遷移：**正式 schema migration 先在候選 DB 演練；失敗以同組備份還原，不執行逆向 SQL downgrade。
7. **漸進替代：**取代介面未通過 parity gate 前不得刪除既有的唯一功能入口。
8. **高風險維運留在 CLI：**restore、schema upgrade 與 credential 管理不提供未充分防護的瀏覽器操作。

## 6. 非目標

- 多使用者、團隊協作、公開分享或雲端 SaaS。
- 未認證的 LAN／外網 dashboard。
- 在 React 重寫 Python 分析公式。
- 以即時監控、社交動態或競賽直播為主要產品方向。
- 在 Archive v2 replay 驗收前，把 raw archive 宣稱為完整獨立備份。
- 為追求單一 UI 而提前移除仍有唯一能力的既有頁面。
- 在沒有正式 consumer、parser owner 與 ADR 的情況下無條件保留所有歷史資料表。

## 7. 功能狀態定義

| 狀態 | 定義 |
|---|---|
| `Implemented` | 已有正式實作、使用入口與至少基本自動化驗證；不表示沒有已知缺陷。 |
| `Partial` | 主路徑存在，但契約、coverage、操作流程、錯誤處理或 UI parity 尚未完成。 |
| `Planned` | 已核准進入有效路線圖，但目前不得對外宣稱可用。 |
| `Deprecated` | 保留相容或過渡用途，已決定由其他介面取代。 |

每個功能的當前狀態、owner 與缺口以 [CAPABILITY_MATRIX.md](CAPABILITY_MATRIX.md) 為準。歷史 plans/specs 的 checkbox 不構成完成證據。

`Implemented` 只描述目前 source 的實作與自動化證據，不表示沒有已知缺陷。
Streamlit 退役採用的 default-deny gate（fixture parity、代表性 DB 唯讀 smoke、
完整 UI 狀態、RWD／axe／鍵盤、維護者驗收、分階段隱藏與觀察）
已在 `1.0.0` 執行；同一模式適用於未來任何介面取代，見
[ADR-0006](docs/adr/0006-streamlit-retirement-gate.md)。

## 8. 完成與發布標準

一項功能只有在下列相關條件都有證據時才能標成 `Implemented`：

- 資料與錯誤契約已明確且 typed。
- success、loading、empty、missing、partial、typed error、unexpected error 已覆蓋。
- 需要時包含 schema current guard、maintenance lock、idempotency 與 replay。
- UI 符合繁中、RWD、鍵盤操作與無障礙要求。
- 代表性 DB 唯讀 smoke 不會修改來源資料。
- 文件、能力矩陣與 CHANGELOG 同步更新。

發布固定依序通過：privacy → full tests → clean artifact → backup verify／restore rehearsal → deploy → doctor → live smoke → changelog → annotated tag。

## 9. 治理與變更

- 產品定位、資料所有權、跨層邊界或退役規則的變更必須新增或取代 ADR。
- 目前有效工作只寫入 [ROADMAP.md](ROADMAP.md)；歷史執行筆記保留作證據，不回頭維護 checkbox。
- 已發布行為記錄於 [CHANGELOG.md](CHANGELOG.md)。
- 內部盤點或環境紀錄不是 release artifact，也不是未來需求清單。

# OpenTrainer 有效路線圖

狀態：**權威文件（Authoritative）**

更新日期：2026-09-01

本文件只記錄目前核准且尚有效的工作。完成事實移入 [CHANGELOG.md](CHANGELOG.md)，能力現況移入 [CAPABILITY_MATRIX.md](CAPABILITY_MATRIX.md)，架構決策移入 [docs/adr](docs/adr/README.md)。歷史 plans/specs 的 checkbox 不在此維護。

`0.2.0`–`0.6.3` 的交付事實已全部移入 CHANGELOG。`0.6.0` 起隱藏的 12 條
Streamlit route 於 2026-08-17 完成 14 個連續合格觀察日，退役 gate 達成，
`1.0.0` 據此刪除全部 legacy UI 並完成開源基線。`1.1.0` 已完成活動串流語意、
可檢視圖表、個人化強度、跑走分類與隱私優先地圖；`1.1.1` 以 cadence provenance
與 coverage gate 修正跑走比例，並在獨立批准後完成 authoritative raw cadence repair。

## 1. 交付策略

- 產品結構：Archive Core、Analysis Core、React Experience。
- React/FastAPI 是唯一介面；分析公式一律由 Python Analysis Core 擁有，UI 不重算。
- Training Planning 是核心模組，不降級為實驗功能。它是規則式週期化引擎，
  不是語言模型；對外描述必須保持這個區分。
- 本機資料採 immutable event ledger；Archive v2 必須支援空 DB replay。
- 只允許 loopback dashboard；高風險維運維持 CLI-only。
- 開源版本必須讓沒有 Garmin 帳號的人也能完整跑起來並看到真實形狀的畫面。

## 2. 版本里程碑

| 版本 | 狀態 | 核心成果 | 發布阻擋條件 |
|---|---|---|---|
| `0.2.0` | Released | Repo 隱私、乾淨建置、版本追蹤、備份驗證、runtime/launchd 修復 | 完成證據見 CHANGELOG。 |
| `0.3.0`–`0.5.0` | Consolidated | Archive v2、資料正確性、typed API、React 核心工作流 | 未單獨發布；交付與驗收併入 `0.6.0`。 |
| `0.6.0` | Released | Archive／資料契約／React 工作流、全部分析功能與 12-route Streamlit parity | 已發布；12 條 route 進入退役觀察。 |
| `0.6.1`–`0.6.3` | Released | Token-first session resume、training-status 空殼容錯、macOS 背景權限 fail-closed | 三次觀察中斷各自修復後重啟窗口。 |
| `1.0.0` | Released | Streamlit 退役、多來源資料模型、手動輸入、改名、開源就緒 | 已發布；完成事實見 CHANGELOG。 |
| `1.1.0` | Released | 活動串流語意、互動圖表、個人化強度、跑走比例、consent-gated OSM | 完整 release gates 與 v32→v33 cutover 已完成；cadence apply 不在本 release。 |
| `1.1.1` | Released | Cadence provenance gate、低覆蓋 ratio suppression、authoritative raw cadence repair | raw-backed activities 已安全修復；inferred candidates 維持 report-only。 |

## 3. `1.0.0`：Streamlit 退役與開源就緒

### 3.1 Legacy 退役（已完成）

- 刪除 12 條 Streamlit route、`analysis/app` 套件、legacy launchd service
  與退役期間才需要的 registry／觀察檢查器。
- `analysis/app/_sync.py` 是 React API 的相依，改名為
  `analysis/sync_adapter.py` 保留。
- 移除 `streamlit`、`plotly` 與未使用的 `pyarrow`／`gitpython`／`pillow`；
  release 不再安裝任何 optional extra。
- launchd 由四個 job 縮為三個（daily、backup、dashboard）；doctor、installer、
  背景權限檢查同步收斂。

### 3.2 使用者可見缺口

- Dashboard 提供每日／每週摘要切換與可選日期，取代固定 30 天窗口。
- Reports 提供可自訂的日期區間，取代硬寫的「as-of 往前一年」。
- 保留既有 `week`／`month`／`year` 分組能力，兩者組合才構成「指定區間訓練總量」。

### 3.3 多來源資料模型（已完成）

- 活動身分改為 `(source, source_activity_id)`；新增來源是 adapter 而非
  schema migration。見 [ADR-0010](docs/adr/0010-provider-neutral-activity-identity.md)。
- 跨來源重複只回報、不自動合併。

### 3.4 手動輸入（已完成）

- 身體組成、運動員檔案（含身高與 BMI 推導）、手動新增訓練。
- 完全不需要任何裝置或帳號即可使用整套分析與訓練計畫。

### 3.5 改名（已完成）

- 專案改名為 OpenTrainer。既有安裝的遷移步驟見
  [改名遷移指南](docs/migration-opentrainer.md)。

### 3.6 開源就緒（已完成）

- 加入 LICENSE、SECURITY.md、CONTRIBUTING.md。
- 提供 demo 模式：以合成資料建立可完整操作的本機實例，讓沒有帳號的人
  也能看到真實形狀的畫面，且不混入任何真人健康資料。
- 對外 README 以英文為主並附繁中副本；內部治理文件維持繁中。
- 明確標示平台限制（macOS launchd／Keychain）與隱私模型。
- 移除內部開發 plan/spec；隱私掃描器加入家目錄路徑規則並對全部歷史通過。

## 3.7 後續（尚未核准）

以下已評估但尚未排入版本，記錄在此避免重複討論：

- **Strava adapter**：覆蓋面最廣，但不提供睡眠／HRV／靜息心率，恢復分析會是空的；
  詳細 streams 需開發者計畫核准；API 條款禁止把取得的資料用於未核准的
  二次模型訓練。
- **跨來源重複的合併介面**：目前只回報，尚無合併操作。
- **Apple Health／Google**：兩者都沒有桌面程式可讀的 server API，不規劃。
- **Reports 頁在手機寬度的水平溢出**：既有缺陷，與本版變更無關。

## 4. `1.1.0`：活動強度與路線脈絡

依 [ADR-0014](docs/adr/0014-activity-intensity-ownership.md) 與
[ADR-0015](docs/adr/0015-consent-gated-map-tiles.md) 分批交付：

1. 先正規化 Garmin running cadence 與 threshold sport ownership，提供 archive-backed
   dry-run/apply 修復；沒有 raw 的推測預設只報告。
2. Python Analysis Core 以活動日期以前的 basis 與完整串流計算 HR／pace／power／cadence
   zones、time-in-zone、gap 及 run/walk/stopped/unknown；前端降採樣不參與公式。
3. Activity Detail 加入滑鼠、觸控、鍵盤共用游標、十字線、精確 tooltip、區間文字／圖樣、
   同步 X 軸與 accessible table。
4. GPS 路線先保留本機 SVG；只有明確 one-time 或 persisted consent 後才 lazy-load OSM，
   attribution、撤銷、network allowlist 及 Referer/privacy gate 缺一不可。
5. Schema 變更先做候選 DB 演練；正式 cadence repair apply 與 UI 發布分開核准、分開回滾。

發布現況：1–4 已落地，schema head 為 v33。完整 release builder（含 privacy、
typed OpenAPI、dependency audit、coverage、wheel install/API smoke、
reproducibility）、Chromium／Firefox／WebKit browser matrix 與 OSM origin-only
Referer gate 已納入。Cadence repair 維持 dry-run、raw-backed 與 inferred candidate
分流，只有明確核准後才套用。

發布阻擋條件：source semantics 與 as-of property tests、typed OpenAPI、完整 Python／web
coverage、Chromium + 三 browser rehearsal、390／768／1440 light/dark axe、外連零請求預設、
production dependency audit、privacy scanner 及每 chunk 160 KiB gzip gate。

## 5. 跨版本品質門檻

- Python 全域與新增/修改模組 coverage 均至少 85%。
- Changed-module gate 必須以 committed base/head 與同次完整 pytest
  `coverage.json` 執行；缺少模組 evidence 視為 0%，不可略過。
- Locked Python production dependencies 與 npm production dependencies 必須通過
  release security audit。
- Web statements/lines/functions 至少 80%，branches 至少 75%。
- PR 跑 Chromium；nightly/release 跑 Chromium、Firefox、WebKit。
- 所有 top-level routes 在 390/768/1440 跑 axe，critical/serious 為 0。
- 維持 light/dark 與三種 viewport visual baselines。
- Frontend gzip hard budget 160 KiB；超標需拆 chunk 或明確核准。
- 正式 schema migration 必須先在候選 DB 演練；失敗只以備份還原。
- Repo privacy scanner 必須對所有 refs 通過；demo 資料必須是合成的。

## 6. 更新規則

- 只有目前版本可標「進行中」；後續版本保持 `Planned`，避免同時開太多未驗收工作。
- 完成項目不在本文件打永久 checkbox；發布時移入 CHANGELOG 並更新能力矩陣。
- 版本範圍或順序若改變，需在 ADR 或 release review 中記錄原因。

# OpenTrainer 能力矩陣

狀態：**權威文件（Authoritative）**

基準日期：2026-09-01

狀態定義：見 [PRODUCT_CHARTER.md](PRODUCT_CHARTER.md#7-功能狀態定義)

本矩陣描述 `1.1.1` released baseline（schema head v33）的產品能力，不以歷史
plan checkbox、過期 runtime 或工作區內未提交的 `web_dist` 判定完成。
`Owner` 是功能規則的擁有層；UI 只負責操作與呈現。Source 中有 route、DTO 或
測試不等於已完成正式部署。

12 條 Streamlit replacement route 已完成 typed API、合成 fixture、六種 UI 狀態、
390／768／1440 RWD、axe、鍵盤與唯讀 smoke 驗證。`1.0.0` 已刪除全部 legacy route；React/FastAPI
是唯一介面。詳見 [ADR-0006](docs/adr/0006-streamlit-retirement-gate.md)。

## 1. Archive Core 與維運

| 能力 | Owner／主要入口 | 狀態 | 現況與完成缺口 |
|---|---|---|---|
| Garmin 密碼保存 | Keychain／CLI `init` | Implemented | 密碼以 service `opentrainer`、account email 存入 OS keyring；session token 另存本機檔案。 |
| Garmin session token | `~/.opentrainer/garth_tokens` | Implemented | 已套目錄 0700、檔案 0600；`auth status` 只顯示非秘密狀態，`auth logout --yes` 清除 Keychain 與本機 token。 |
| 每日 Garmin 同步 | Python sync／CLI | Implemented | 每個資料域／日期都有 durable item 與 cursor；activities 遵守 `through`，partial/failed 可單項 resume，analysis 只在所有資料項目成功後重建並驗證 current。 |
| USB FIT 匯入 | Python sync／CLI | Implemented | current-schema guard、maintenance lock、逐檔 savepoint、capture-first 與 stored/parsed/failed lifecycle 已落地；單檔失敗不回滾其他檔案。 |
| 手動 FIT／GPX／TCX | Import service／API／Settings | Implemented | content validation、capture-first、hash 去重、projection repair、422 error 與一致 source precedence 已落地；壓縮 FIT/ZIP 另有 512 MiB 解壓上限。 |
| 外部 raw capture | Archive repository／capture service | Implemented | activities、streams、laps、zones、wellness、HRV、training、intraday、LT、PR、badges、RR、FIT／GPX／TCX 全部先 archive 後 parse；capture 保留 parsed/failed provenance。 |
| Content-addressed Archive v2 | Archive Core／migration 019 | Implemented | SHA-256 blob、相對 canonical path、domain/source key、capture time、parser、coverage provenance 與 parse status 已落地；同名 FIT 不會覆寫。 |
| 空 DB 完整 replay | CLI `archive replay` | Implemented | 從空 DB 建立 schema、重播 post-seed captures／local events、重建衍生投影與 analysis，並通過 counts/natural keys/coverage/aggregates 對帳。歷史資料由 `legacy_db_seed` 重建現況，不冒充原始 Garmin payload，因此 archive coverage 仍可能為 `partial`。 |
| Legacy DB seed | Archive Core | Implemented | `archive seed-legacy --apply` 會為未保存 payload 的歷史投影建立 canonical seed，coverage 明確標為 `legacy_db_seed`，不冒充 Garmin raw。`reindex` 只處理既有 raw bytes 與 ledger。 |
| 本機事件帳本 | Local event ledger | Implemented | annotation、plan、equipment、preference、saved view、note 與 health event 的寫入會同步建立 immutable、可 idempotent replay 的 projection event。 |
| Durable sync jobs/cursors | Sync orchestrator／CLI／API | Implemented | jobs/items/cursors、202 submit、follow/detach、history、item-boundary cancel、retry/resume 與 partial error 已由 CLI/API 共用同一 orchestrator。 |
| Paired backup | CLI `backup`／launchd | Implemented | DB、raw tar、manifest、checksum、integrity/FK/counts 以完整三件組共同輪替，預設保留最近 8 組；不完整或人工檔案不影響組別排序。 |
| Backup verify | CLI `backup-verify` | Implemented | 支援 `--latest`／`--all` 與 `--restore-smoke`，驗證 hash、SQLite integrity/FK/counts 與 tar path safety。 |
| Restore orchestration | CLI `db restore` | Implemented | dry-run/apply 明確確認、現況安全備份、maintenance lock、候選驗證、同 volume 原子切換與失敗自動切回已落地。 |
| Schema upgrade rehearsal | CLI `db upgrade` | Implemented | 2026-07-25 正式 v18→v24 與 2026-09-01 正式 v32→v33 均完成 paired backup、候選 migration/rebuild/API smoke/rollback rehearsal 與原子 cutover。 |
| Cadence projection repair | CLI `db repair-cadence` | Implemented | Dry-run 唯讀；apply 需確認 token 與 paired backup，只從 checksum 驗證且 timestamp 完整對齊的 authoritative raw capture 重投影 running cadence。無 raw heuristic 永遠 report-only，正式 apply 與 UI 發布分離核准。 |
| Analysis rebuild | CLI／API | Implemented | dry-run、確認、版本快照、revision guard 與 current verification 共用；重建後仍 stale 會拋出 `AnalysisStillStale`。 |
| Doctor | CLI `doctor` | Implemented | Keychain 例外不會中止其他檢查；`--launchd --json` 回三個 plist/loaded state、排程 last exit、persistent service running state、36h 成功 sync、9d external/embedded backup、runtime CLI build 與 live loopback `/meta` build。服務未啟動或非預期 loopback UI/port 會明確降級。 |
| launchd daily/backup/dashboard | Installer／CLI doctor | Implemented | releases/current 原子 runtime、兩版保留、artifact/config smoke、rollback、repair-jobs 與三 job 對帳已落地；React dashboard 只在 8000 綁 loopback。發布 gate 會各 kickstart scheduled backup/daily 一次，要求 terminal exit 0，並由 doctor 驗證 current build、36h sync、9d backup 與 live UI probe。 |
| 可重現 release artifact | `scripts/build_release.py` | Implemented | 單一 builder 由 committed `git archive` 執行 privacy、docs/types/lint/tests、全域與 changed-module coverage、locked Python/production npm dependency audit、React build、wheel、fresh venv 與 SPA/API smoke，並可做雙暫存目錄解包 hash 對帳。 |
| Build/deployment provenance | wheel／`/meta`／Settings | Implemented | build manifest 統一 package version、Git SHA、build ID/time、frontend hash、schema、algorithm 與 Python/Node toolchain；CLI/UI/API 顯示相同 ID。 |
| Exact artifact install | `OPENTRAINER_ARTIFACT_DIR`／installer | Implemented | Installer 可跳過重建，驗證指定目錄中的 wheel/manifest，複製至私有 snapshot 後再次 hash，再以相同 build/version 驗證 candidate、current CLI 與 runtime metadata。 |
| Loopback-only dashboard | CLI dashboard／FastAPI | Implemented | CLI 只接受 `127.0.0.1`、`localhost`、`::1`；Host/Origin/CSP/CORS 同步限制本機來源。 |
| Repo privacy gate | scanner／hooks／CI | Implemented | 共用 scanner 拒絕 tracked DB/raw/generated report/非空 notebook output；CI、pre-commit、pre-push 使用同一規則。 |

## 2. 資料正確性與共通契約

| 能力 | Owner／主要入口 | 狀態 | 現況與完成缺口 |
|---|---|---|---|
| Schema migration | SQL migrations | Implemented | schema head v33；Archive v2、jobs/cursors、local ledger、lap provenance、唯一 active plan、PR UTC、tag archive、routine planning 與 sport-owned LT identity 都由 forward-only SQL migration 定義，重複 ORM schema 已移除。 |
| API current-schema guard | FastAPI | Implemented | 共用 repository guard 讓所有 DB-backed route 一致拒絕 schema 過舊或過新；兩種 fixture 均有測試。 |
| 統一 error envelope | FastAPI | Implemented | validation、typed、schema 與 unexpected error 都回 `{error:{code,message,details,request_id}}`，並以 `X-Request-ID` 關聯 log。 |
| Typed API DTO | FastAPI/Pydantic | Implemented | Planning、Dashboard、Performance、Recovery、Reports、Sync、Settings、Metadata、Equipment 與 Activities 公開回應均使用具名 DTO；Activity intensity 另回 versioned basis、coverage、annotations 與 run/walk audit fields。 |
| Analysis freshness | Analysis Core／API | Implemented | 判定包含 expected activity/daily snapshots、中間缺日、algorithm version、source/built revision 與 unresolved invalidations。 |
| Capability-aware health | `/health` | Implemented | archive、sync、backup、analysis、sleep、laps、zones、HRV、RR 分域回 coverage、last success、state、reason；DB 不可讀時 backup 狀態仍獨立。 |
| Sleep source ownership | Parser/Archive Core | Implemented | Sleep FIT 唯一擁有 stages/duration；Garmin API 只投影 score 與補充欄位，原始 API duration 仍保存在 raw archive 但不覆寫 projection。 |
| Missing-data contract | Analysis Core／API／React | Implemented | `current`／`stale`／`missing`／`not_provided` 與數值 0 已分離；全 sleep-null fixture 不顯示 0 或紅燈。 |
| Recovery 組合規則 | Analysis Core | Implemented | 至少兩個 fresh physiological components 的既有規則保留，API 回 component state、source date 與 reason。 |
| Lap provenance/quality | Archive/Activity API | Implemented | records/laps/zones coverage 分離；raw events 保留，canonical 預設隱藏零距離／極短事件並提供 quality flag 與 raw toggle。 |
| RR optional capability | Archive/Health API | Implemented | 裝置未提供時回 `not_provided`，不拖累 archive/sync/backup/analysis 整體 health。 |
| PR achieved time ISO UTC | Parser／migration 023 | Implemented | ISO、epoch seconds 與 epoch milliseconds 統一正規化成 ISO UTC；既有 epoch-ms 由 migration 轉換並涵蓋早期日期。 |
| 唯一 active plan | Planning Core／DB | Implemented | partial unique index、active→archived 切換與 active-only Dashboard／Activities／Planning 查詢皆已落地；draft 只可由明確 `plan_id` 預覽。 |
| Saved-view validation | Settings API | Implemented | rename/update/duplicate/default/delete 與 filter validation 已落地，錯誤 details 只回 JSON-safe 純資料。 |

## 3. Analysis Core

| 分析域 | Python 能力 | React | 整體狀態與缺口 |
|---|---|---|---|
| Training load | TRIMP、CTL、ATL、TSB、sport CTL、A:C、monotony、strain、relative TRIMP | Implemented | `/performance/load` 的 fixed fixture、完整圖表、六狀態與三瀏覽器 gate 已完成；legacy route 已於 `1.0.0` 刪除。 |
| Fitness/VO₂/shape | Garmin/effective VO₂、marathon shape、Daniels paces、PB、prognosis | Implemented | Shape、prognosis、VO₂ 比較、PB progression 與 browser gate 已完成；legacy route 已於 `1.0.0` 刪除。 |
| Performance curves | pace/power/HR duration curves | Implemented | 多段日期範圍與完整 duration label 已實作；圖表替代資料表及 parity gate 尚未全數登錄。 |
| Recovery | RHR、HRV、sleep/debt、weight/body-fat 與 ATL 組合 | Implemented | 趨勢保留 missing gap 並顯示 provenance；fixture 與 browser gates 已通過。 |
| Running form | cadence、stride、vertical oscillation/ratio、GCT/balance、power、GAP | Implemented | 所有 raw／rolling-10 圖表、資料表、fixed fixture、鍵盤與六狀態 gate 已通過；legacy route 已於 `1.0.0` 刪除。 |
| Thresholds | LTHR、LT pace/power、DFA HRVT | Implemented | Running/cycling ownership、provenance、coverage 與歷史圖表 parity 已通過；legacy route 已於 `1.0.0` 刪除。 |
| Activity intensity | HR／pace／sport-owned power／cadence zones、run/walk | Implemented | `activity-intensity:v2` 只取活動日期以前的歷史 basis，以完整 records 做 left-sample integration；run/walk 僅使用 provenance-confirmed cadence，coverage <70% 或 cadence semantics 未驗證時保留 audit durations 但不回精確 ratios。Bounded API points 不參與公式。 |
| Cycling | FTP provenance、TSS、IF、zones、volume | Implemented | Fixture、完整圖表、六狀態與瀏覽器 gate 已通過；歷史 TSS coverage 仍明確為 partial，不會被回填。 |
| Weekly report | load、distance、ramp、zone coverage、16-week table | Implemented | 週報數值、TSB、VO₂ direction、圖表、表格與六狀態 gate 已通過；legacy route 已於 `1.0.0` 刪除。 |
| Statistics | mileage、records、badges、sport distribution、climb、streak、calendar、YoY | Implemented | Statistics/Achievements 的 fixed fixture、完整圖表與六狀態瀏覽器 gate 已通過；legacy route 已於 `1.0.0` 刪除。 |
| Group comparison | descriptive quartiles/whiskers/mean/count | Implemented | `/reports/group-comparison` 與 boxplot 已落地；`/reports/anova` 僅為 deprecated alias，完整視覺/狀態 gate 未登錄。 |
| Training Planning | AHP、goals、phases、generator、readiness、adaptation、adherence、feasibility | Implemented | React workflow、fixed store fixture、六狀態、RWD／axe／鍵盤 gate 已通過；legacy route 已於 `1.0.0` 刪除。 |
| Versioned snapshots | activity/daily analysis、algorithm version | Implemented | 直接使用 | Freshness coverage、source/built revision、缺日與 invalidation 都納入 current 判定。 |

## 4. React Experience

| 路由／工作流 | 狀態 | 已有能力 | 主要缺口／legacy owner |
|---|---|---|---|
| Dashboard | Implemented | typed panel union、七個 panel 獨立 loading/error/retry、active planning、missing recovery、layout fallback、localised sync state 與 toast | Fixed fixture、六狀態與三瀏覽器 gate 已完成；legacy route 已於 `1.0.0` 刪除。 |
| Activities | Implemented | server filter-options、多值 URL、排序／分頁／columns、完整 saved-view lifecycle、CSV 與 metadata 管理 | 列表與詳情作為單一單位完成全部 automated gates；legacy route 已於 `1.0.0` 刪除。 |
| Activity Detail | Implemented | 完整 metadata 編輯、laps raw toggle、全量 GPX/TCX export；多圖共用 mouse/touch/keyboard cursor、crosshair、後端 zone/state cues、accessible tables、完整串流強度與跑走摘要；route 預設 local SVG，可明確同意後 lazy-load OSM | Intensity 數值由 typed API 擁有；OSM 的 one-time／persisted consent、撤銷、attribution、錯誤 fallback、allowlist 與三瀏覽器 origin-only Referer gate 已落地。 |
| Performance | Implemented | load/fitness/running-form/thresholds/cycling typed routes、完整歷史圖表、可變日期、shape/prognosis/curve 語意修正 | 五條 replacement route 完成全部 automated gates；歷史 Cycling TSS partial 仍保留。 |
| Recovery | Implemented | RHR/HRV/sleep/debt/weight/body-fat 趨勢、missing gap、note/health event CRUD、鍵盤圖表與表格 | Fixed fixture、六狀態與三瀏覽器 gate 已完成；legacy route 已於 `1.0.0` 刪除。 |
| Planning | Implemented | 完整 lifecycle、goal/phase/14-day menu、readiness、feasibility、adaptation、match、adherence/history；active-only 預設與明確 draft preview | Fixture、六狀態、RWD／axe／keyboard gate 已完成；legacy route 已於 `1.0.0` 刪除。 |
| Reports | Partial | weekly/statistics/group-comparison、完整 trend/zone/achievement 圖表與表格、日期/分組、非負 axis、boxplot 與 deprecated anova alias | Weekly／Statistics 已完成 automated gates；Group Comparison 未納入 12-route 退役單位的完整視覺 gate，仍以 Partial 追蹤。 |
| Equipment | Implemented | purchased date、notes、max duration、default sports、single/multiple category constraint、retire/reactivate 與 Activity Detail attach | 本機寫入同步進 event ledger。 |
| Metadata | Implemented | activity types/tags typed CRUD、引用中的 archive-only lifecycle 與篩選選項 | 被活動引用者不允許 hard-delete。 |
| Settings | Implemented | server display/analysis preference 是權威來源，localStorage 只作首次 render cache；顯示 build/schema/algorithm/timezone/sync/backup freshness，並可記住或撤銷 OSM tile consent | restore/schema upgrade/credential 與正式 cadence repair apply 維持 CLI-only。 |
| Sync | Implemented | durable job submit/progress/history、partial item errors、cancel/resume；analysis rebuild 採 dry-run→確認→current verification | Partial/resume/history fixture、六狀態與瀏覽器 gate 已完成；legacy route 已於 `1.0.0` 刪除。 |
| Global Search/AppShell | Implemented | 唯一 `<main>`、ARIA combobox、drawer inert/focus trap/Escape/return focus/route close、44px touch targets 與 responsive shell | Chromium、Firefox、WebKit 及 light/dark × 390/768/1440 axe／視覺契約已納入 release gate；route-specific parity 仍依各列追蹤。 |

## 5. 已退役的 Legacy Streamlit

12 條 Streamlit route（總覽、活動、週報、負荷與狀態、訓練計畫、體能、統計、
跑步動態、騎乘、乳酸閾值、恢復與健康、同步）已在 `0.6.0` 隱藏主導覽、於
2026-08-04 至 2026-08-17 完成 14 個連續合格觀察日，並在 `1.0.0` 全部刪除，
連同 `analysis/app` 套件、legacy launchd service 與 `streamlit`／`plotly` 依賴。

Python Analysis Core、parser、資料契約與 fixture 全部保留——退役 gate 從一開始
就要求區分「刪 UI」與「刪計算」。公開決策摘要見
[ADR-0006](docs/adr/0006-streamlit-retirement-gate.md)。

## 6. 低使用或 owner 未定資料表

| 資料表 | 狀態 | 決策規則 |
|---|---|---|
| `activity_splits_auto` | Partial | 目前無 parser owner／consumer；依 [ADR-0009](docs/adr/0009-unowned-specialized-activity-tables.md) 自 `0.2.0` 起觀察兩個正式版本。 |
| `activity_best_efforts` | Partial | 目前無 parser owner／consumer；依 ADR-0009 進行版本化觀察。 |
| `strength_sets` | Partial | 目前無 parser owner／consumer；依 ADR-0009 進行版本化觀察。 |
| `swim_lengths` | Partial | 目前無 parser owner／consumer；依 ADR-0009 進行版本化觀察。 |
| `personal_records` | Implemented | 已有同步 owner，並納入 Statistics／Achievements API 結果。 |
| `badges` | Implemented | 已有同步 owner，並納入 Statistics／Achievements API 結果。 |

## 7. 更新規則

- PR 或 release 若改變公開能力，必須同時更新本矩陣。
- 狀態由 `Partial`／`Planned` 改為 `Implemented` 時，變更說明須連到測試或驗收證據。
- 正式 runtime 若落後 HEAD，不回頭把本矩陣標成舊版；由 `/meta` build ID 與部署紀錄辨識實際版本。
- 歷史 plans/specs 只作決策來源與工程證據，不能覆蓋本矩陣。

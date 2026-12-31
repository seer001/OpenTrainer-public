# OpenTrainer

**把訓練資料變成你自己的。** OpenTrainer 把你的訓練與健康歷史留在你自己的
電腦上，計算平台沒有揭露的訓練科學指標，再從只綁 `127.0.0.1` 的私有儀表板呈現。

OpenTrainer 沒有帳號、託管伺服器或遙測，核心資料留在本機。只有你明確設定的
來源會使用網路，例如 Garmin 同步，以及你主動啟用的 OpenStreetMap 圖磚。

它的設計是要活得比你現在用的平台久：活動會帶著「它到底來自哪個來源」的身分，
原始回應在解析前就先封存，所以資料庫可以整個重建；而且就算你一台裝置都沒有，
每一場訓練都可以手動輸入。

![License MIT](https://img.shields.io/badge/license-MIT-green)

**English: [README.md](README.md)**

---

## 為什麼做這個

兩個問題，而且會互相加乘。

**你的資料放在你控制不了的地方。** 錶廠與訓練平台把你好幾年的歷史握在他們的
帳號裡、用他們的格式、依他們的條款。換一支錶就等於重新開始，平台收掉就等於
資料消失。

**平台只告訴你做了什麼，不告訴你那代表什麼。** 負荷正在怎麼累積、近期與長期
訓練量的比值是不是走向受傷、有氧閾值到底有沒有進步，以及因為以上這些，
下週該練什麼。

能回答第二個問題的指標——TRIMP、CTL/ATL/TSB、acute-to-chronic ratio、
monotony 與 strain、有效 VO₂max、乳酸閾值趨勢、坡度調整配速、單車 TSS 與
IF——在訓練科學文獻裡都有明確定義，而且用那些平台手上已有的資料就算得出來。
OpenTrainer 在你的機器上把它們算出來、做版本化保存，而且絕不假裝自己知道
它其實不知道的事。

## 兩分鐘試用，不需要任何帳號

```bash
uv sync --python 3.12 --locked --extra dev
npm ci --prefix web && npm run build:local --prefix web
cp config.toml.example config.toml
uv run opentrainer --config config.toml demo --apply
uv run opentrainer --config config.toml dashboard
```

然後開啟 `http://127.0.0.1:8000`。第二行會把前端建置進 Python 套件裡；
release wheel 內含建置好的前端，原始碼 checkout 沒有。

第一次使用？**[docs/getting-started.md](docs/getting-started.md)**
從 clone 到接上真實帳號完整走一遍。

`demo` 會產生一位確定性的合成運動員：約 18 個月、3 週建構加 1 週恢復的
週期結構，附帶對應的 wellness、HRV、睡眠分期、分段、心率區間、閾值估計、
個人紀錄，以及一份已啟用的半程馬拉松訓練計畫。同一個 seed 永遠產生同一組資料。

它會拒絕覆蓋已經有真實活動的資料庫，也不會偽造同步、封存或備份紀錄——
demo 實例會誠實地把這些能力顯示為 `missing`。

## 功能

### 資料可以從哪裡來

| 來源 | 狀態 | 說明 |
|---|---|---|
| **Garmin Connect** | 已實作 | 完整每日同步：活動、streams、分段、心率區間、wellness、HRV、睡眠、訓練狀態、閾值 |
| **FIT / GPX / TCX 檔案** | 已實作 | Garmin、Polar、Suunto、COROS、Wahoo、Zwift 的共同語言。可上傳，也可從 USB 連接的錶匯入 |
| **手動輸入** | 已實作 | 裝置沒記錄到的訓練，以及體重計或 InBody 的身體組成。完全不需要任何裝置 |
| **Strava** | 規劃中 | 覆蓋面最廣（幾乎每支錶都能同步過去），但它不提供睡眠、HRV 與靜息心率，恢復分析會是空的 |
| **Apple Health / Google** | 不規劃 | 兩者都沒有桌面程式可讀的 server API。Google Fit REST API 已於 2025-06 停止服務；HealthKit 與 Health Connect 都只在裝置端 |

活動帶著 `(source, source_activity_id)`，所以第二個來源有地方記錄自己的身分，
不會跟第一個撞在一起。兩個來源描述同一場訓練時，重複會被**顯示出來**而不是
默默合併——看得見的重複人可以自己解決，被默默覆蓋的資料不行。詳見
[ADR-0010](docs/adr/0010-provider-neutral-activity-identity.md)。

### 每日自動擷取

launchd 排程每天早上同步。每個資料域與日期都有**耐久的 job item 與 cursor**，
所以部分失敗會從中斷處精確續傳，而不是整批重來或默默跳過一天。只有當天所有
項目都成功後，才會重建分析快照。

所有外部 payload 都是**先封存、後解析**，以 SHA-256 做 content-addressing。
這讓封存（而非資料庫）成為真實來源：`archive replay` 可以從一個空檔案重建
整個 SQLite 投影，並就筆數、自然鍵、coverage 與聚合值與原本對帳。

### 訓練分析

| 領域 | 計算內容 |
|---|---|
| 訓練負荷 | TRIMP、CTL、ATL、TSB、分項 CTL、acute-to-chronic ratio、monotony、strain |
| 體能 | Garmin 與有效 VO₂max、馬拉松狀態、Daniels 等效配速、成績預測 |
| 跑步動態 | 步頻、步幅、垂直振幅與比例、觸地時間與平衡、跑步功率、坡度調整配速 |
| 閾值 | LTHR、乳酸閾值配速與功率、DFA α1 HRV 閾值 |
| 單車 | FTP 來源追溯、TSS、IF、區間分布 |
| 恢復 | 靜息心率、HRV、睡眠與睡眠債、體重與體脂，並與急性負荷組合判定 |
| 報告 | 週負荷與增幅、統計、年對年、個人紀錄、群組比較 |
| 身體組成 | 體重、體脂、肌肉量、體水分、BMI——手動輸入；體重計沒回報 BMI 時，會用已填的身高推算 |

### 訓練計畫生成

一套 **Adaptive Hybrid Periodization** 引擎使用明確且可測試的規則，從目標
賽事與日期建出完整週期化計畫。它依 ability residual 排序建構期區塊、用你實際的
CTL 調整週負荷、遵守 load governor，並依據 HRV、靜息心率、睡眠、body battery
與 TSB 推導的每日準備狀態調整處方。目標可行性以明確的信心指數呈現，而不是承諾。

### 缺資料永遠不等於零

`current`、`stale`、`missing`、`not_provided` 與真正的 `0` 是五種不同狀態，
介面全部分開呈現。沒有 HRV 讀數的一天顯示為缺口，不是 0。無法記錄 R-R 間隔的
裝置回報 `not_provided`，不會拖累整體健康度。每個分析面板都帶著自己的
coverage 比例、algorithm version 與資料不足的原因。

這是這個專案最堅持的設計決定：一個會默默用 0 補洞的分析工具，遲早會對你自己的
身體說謊。

## 架構

三層，邊界很硬：

- **Archive Core** 負責耐久擷取。外部 payload 先封存再解析，每一次本機寫入
  也會附加一筆不可變、可 idempotent 重播的事件。
- **Analysis Core** 擁有所有公式。純 Python 疊在 pandas 上，指標層 IO-free、
  可單元測試。結果存成帶 algorithm version 的版本化快照，所以公式改變會使
  歷史失效，而不是被默默改寫。
- **Experience** 是 React 19 SPA，經過 typed FastAPI 邊界。前端不讀 SQLite，
  也不重新實作任何計算。

架構圖與理由見 [README.md](README.md#architecture) 與
[ADR-0001](docs/adr/0001-three-layer-product.md)。

## 工程重點

**用 replay 當正確性證明。** 因為每個 payload 都是先封存後解析，資料庫是投影
而不是紀錄本身。`archive replay` 會把它從零重建到一份拋棄式副本，再與原本對帳。
早於完整原始擷取的歷史資料標記為 `legacy_db_seed`，不會冒充成原始 Garmin
payload，所以封存 coverage 會誠實顯示為 `partial`。

**退役 UI，但不退役邏輯。** 這個專案在遷移期間同時跑 Streamlit 與 React 兩套前端。
與其在「替代品看起來做完了」就刪頁面，
[ADR-0006](docs/adr/0006-streamlit-retirement-gate.md) 定義了一道 default-deny、
機器可檢查的 gate：逐路由 API contract 測試、合成 fixture parity、六種 UI 狀態、
RWD／無障礙／鍵盤證據，再經過分階段觀察。`1.0.0` 據此刪除全部 12 條路由，
而所有 Python 計算原封不動。

**維運 fail-closed。** schema 漂移、缺少背景執行權限、未驗證的 artifact，或
live `/meta` 的 build 與套件不一致，都會直接中止操作，而不是默默降級。還原與
schema 升級會先在拋棄式副本上完整演練——包含 rollback——才碰到真正的資料庫。

**發布可重現。** wheel 由 committed git ref 在拋棄式 checkout 中建置，同一個
commit 解包到兩個暫存目錄的內容 hash 必須一致。CLI、wheel manifest、已安裝
runtime、設定頁與 `/api/v1/meta` 必須回報同一個 build ID，否則不算安裝成功。

## 品質門檻

以下每一項都在 CI 執行且會擋住建置：

| 門檻 | 標準 |
|---|---|
| Python 測試 | 完整 `pytest` 套件 |
| Python coverage | 全域 ≥ 85%，**且**每個變更的 production 模組 ≥ 85% |
| Web 測試 | 完整 Vitest + MSW 套件，statements/lines/functions ≥ 80%，branches ≥ 75% |
| 型別 | `mypy` 涵蓋整個 `src`；archive、sync jobs 與 API schemas 為 `--strict` |
| Lint | `ruff` 與 `eslint --max-warnings=0` |
| 瀏覽器 | Playwright 於 390/768/1440；PR 跑 Chromium，nightly 加 Firefox 與 WebKit |
| 無障礙 | 每條 top-level route 跑 `axe`，critical/serious 為 0 |
| Bundle | gzip 硬上限 160 KiB |
| 依賴 | `pip-audit` 掃 locked production graph，`npm audit` 掃 production deps |
| 隱私 | history scanner 拒絕個資格式、秘密、本機路徑、內部驗收材料與貢獻工具署名 |
| 文件 | 相對連結壞掉、或發布版本沒有對應 changelog 條目，直接失敗 |

## 隱私模型

資料庫、原始回應、FIT 檔、備份與匯出檔含有健康量測、精確 GPS 路線、時間戳與
裝置識別碼。

- 伺服器只綁 loopback。其他 `--address` 一律**拒絕**，不是警告。
- Garmin 密碼存在 OS keyring，不在設定檔也不在資料庫。session token 放在
  `0700` 目錄、`0600` 檔案，並刻意排除在備份之外。
- 還原、schema 升級與憑證管理維持 CLI-only，刻意不開放瀏覽器操作。

詳見 [SECURITY.md](SECURITY.md) 與 [docs/privacy.md](docs/privacy.md)。

## 平台支援

| | macOS | Linux | Windows |
|---|---|---|---|
| 核心、API、儀表板、所有 CLI 指令 | ✅ | ✅ | ✅ |
| CI 完整測試套件 ‡ | ✅ | ✅ | ✅ |
| 憑證儲存 | Keychain | Secret Service / KWallet † | 認證管理員 |
| 排程同步、備份、儀表板 | launchd | systemd user units | 工作排程器 |
| 隔離 runtime、原子版本切換與回滾 | ✅ | — | — |

† 無頭 Linux 機器常常沒有跑 Secret Service，處理方式見
[新手上路](docs/getting-started.md)。

‡ 某個平台上不可能存在的行為，其測試就在該平台跳過：launchd 與隔離 runtime
的 symlink 版面在非 macOS 上跳過，POSIX 權限位元在 Windows 上跳過（那裡的
`chmod` 只切換唯讀旗標）。其餘測試三個平台都跑。

每一列都由該作業系統上的 CI job 驗證，不是在這裡宣稱而已。隔離 runtime
installer 仍是 macOS 專屬；Linux 與 Windows 提供的是針對 checkout 的排程，
也就是讓每日同步自動化的那一部分。

三個平台的設定步驟都在 **[docs/getting-started.md](docs/getting-started.md)**。

## 文件

| 文件 | 用途 |
|---|---|
| **[新手上路](docs/getting-started.md)** | **macOS／Linux／Windows 的首次設定** |
| [維運指南](docs/operations.md) | 安裝、同步、備份、升級、疑難排解 |
| [改名遷移指南](docs/migration-opentrainer.md) | 從舊的 `garmin-tracker` 安裝遷移過來 |
| [產品章程](PRODUCT_CHARTER.md) | 範圍、不可妥協原則、完成定義 |
| [能力矩陣](CAPABILITY_MATRIX.md) | 每項能力的 owner、狀態與缺口 |
| [路線圖](ROADMAP.md) | 只記錄目前核准的工作 |
| [ADR](docs/adr/README.md) | 跨層契約與已接受決策 |
| [CHANGELOG](CHANGELOG.md) | 每個版本的使用者可見變更 |
| [貢獻指南](CONTRIBUTING.md) | 基本規則與本機該跑的 gate |

## 授權

[MIT](LICENSE)。這是個人專案，與 Garmin 無隸屬關係，也未獲其背書或支援。

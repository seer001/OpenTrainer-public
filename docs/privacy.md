# 隱私、認證與本機資料模型

本專案保存個人訓練、健康與精確路線，採 local-first、single-user 模型。React 遷移不加入 telemetry、analytics SDK、remote fonts、cloud account 或背景上傳。

## 1. 敏感資料分類

以下內容都不得進入 Git 或未加密的同步空間：

- SQLite DB、WAL/SHM、raw Garmin API payload、FIT/GPX/TCX 與 archive blob。
- 心率、HRV、sleep、體重、體脂、恢復、訓練狀態與健康事件。
- GPS 座標、路線、時間戳、device/account identifiers。
- 備份、log、匯出、產生報告、notebook outputs、execution error/attachment。
- Garmin 密碼、garth session token、cookie、MFA code。

Config 的 account email 與本機路徑不是登入秘密，但仍可識別使用者與機器配置，也不得納入公開 repo。

## 2. 認證資料實際儲存位置

### Garmin 密碼

- 儲存：作業系統 Keychain/keyring。
- Service：`opentrainer`。
- Account key：active config 的 Garmin email。
- 寫入入口：`opentrainer --config <path> init`。
- 密碼不寫入 `config.toml`、SQLite、raw archive、log 或專案備份。

### Garmin session token

- 預設路徑：`~/.opentrainer/garth_tokens/`。
- 用途：保存 garth/garminconnect session，避免每次同步都重新登入與觸發 rate limit/MFA。
- POSIX 權限：目錄 0700；其中一般檔案 0600。登入流程會修復這些權限。
- Token 能代表帳戶 session，安全等級等同登入憑證；不得印到 log、貼到 issue、納入 Git 或傳給前端。
- DB/raw paired backup **不包含** Keychain 或此 token 目錄。不要另行把 token 加進備份；新機或 restore 後重新登入即可。

原始 2026-05-29 規格曾寫「token 只存 Keychain」，那是歷史設計，已由上述實作契約取代。

## 3. 查看、登出與清除

`0.2.0` 的標準介面是：

```bash
opentrainer --config "/path/to/config.toml" auth status
opentrainer --config "/path/to/config.toml" auth logout --yes
```

`auth status` 只能回報 Keychain password/session token 是否存在、token 目錄位置與權限狀態，不得顯示秘密內容。`auth logout --yes` 應刪除 active email 的 Keychain password 與本機 garth token files；刪除前必須明確確認。

若已安裝 runtime 早於 `0.2.0` 而沒有上述命令：

1. 停止 dashboard、同步程序與 launchd daily job。
2. 在 macOS「鑰匙圈存取」刪除 service `opentrainer`、account 為 active Garmin email 的項目。
3. 刪除 `~/.opentrainer/garth_tokens/` 中的 token files；不要檢視、複製或輸出內容。
4. 確認沒有背景同步後，再處理遺失裝置或帳戶撤銷。

本機 logout 只移除這台機器可使用的秘密，不能保證 Garmin 伺服器端所有既有 session 都立刻撤銷。電腦遺失、token 可能外洩或帳戶疑似遭存取時，應立即使用 Garmin 帳戶安全設定變更密碼、撤銷可疑 session/裝置並重新啟用 MFA，再從可信裝置重新登入。

## 4. 檔案與備份權限

- Config/data/raw/log root：0700。
- SQLite、raw files、manifest、backup DB/raw tar：0600。
- Backup destination：0700。
- Off-device backup 必須使用加密儲存，並在還原前驗證 checksum、SQLite integrity/FK 與 raw tar。
- DB、raw、manifest 必須以同 timestamp 三件組保存與輪替，不混用不同備份組。
- 若 paired backup 在 `data_dir` 外，使用 `[paths].backup_dir` 作為 launchd／API／
  doctor 都能讀到的持久設定；`OPENTRAINER_BACKUP_DIR` 只會影響實際繼承該
  environment 的 process。
- Git private bundle 即使只作七天 history rewrite 回滾，也必須放在隔離 0700 目錄、bundle 0600，並於到期後安全移除。

## 5. Dashboard 與 API 邊界

- 正式 dashboard 只接受 `127.0.0.1`、`localhost`、`::1`。
- 專案沒有遠端使用者認證、TLS termination 或 access-control layer，因此不支援 LAN、VPN 公開位址或外網 bind。
- API 使用 restrictive CSP（`script-src 'self'`、`connect-src 'self'`）、`nosniff`、`no-referrer`、trusted local host 與無 production CORS。
- 開發 CORS 只允許 localhost Vite origins。
- 反向代理、tunnel、port forwarding 或 container port publish 都會改變威脅模型，不屬於支援範圍。

## 6. 匯入、匯出與地圖

- 手動上傳以實際 FIT magic/XML root 判斷格式，不信任 client filename，限制 25 MiB。
- 檔名不得直接變成儲存路徑；content-addressed digest 是 canonical identity。
- Archive v2 規則是解析失敗仍保留 raw evidence，並標記 `failed`；舊版可能仍採 temporary cleanup，能力現況見 [CAPABILITY_MATRIX.md](../CAPABILITY_MATRIX.md)。
- Upload API 只回 format、digest、activity id 與 status，不回 raw XML、FIT bytes 或 GPS points。
- Activity CSV 排除 raw JSON 與 coordinates；health CSV 包含 wellness/notes/events 但不含 GPS。
- 單一活動 GPX/TCX 含本機完整 projection route，不做 2,000 點 UI
  downsampling，並保留可用的高度、心率、功率、步頻、配速與溫度欄位。UI
  必須明示這是完整投影匯出，不等同原始 Garmin/FIT 位元組。
- Local SVG route 永遠先顯示，且不使用 remote map tiles；僅開啟活動或路線不會產生
  外部請求。
- 依 [ADR-0015](adr/0015-consent-gated-map-tiles.md) 實作的 OSM 模式預設關閉。載入前會
  明示 `tile.openstreetmap.org` 可看到 IP、請求時間、User-Agent、應用程式 loopback
  origin，以及由 tile `{z}/{x}/{y}` 推得的近似 viewport。GPS 原始座標不會送往
  geocoding、routing 或 analytics API。
- 「僅本次載入」只存於目前活動頁 session，不寫 SQLite；「允許並記住」寫入本機
  display preference 並產生 immutable local event。活動頁與 Settings 都可停用；撤銷、
  離線或 provider 失敗會卸載 tile layer，繼續保留 local SVG route。
- 外連 allowlist 固定為 `https://tile.openstreetmap.org/{z}/{x}/{y}.png`，不可由使用者
  改 host，不預抓、不離線保存、不 aggressive retry。Attribution
  `© OpenStreetMap contributors` 在地圖啟用時持續可見並連到 copyright 頁。
- 全站 `Referrer-Policy: no-referrer` 與 `connect-src 'self'` 維持不變；只有 OSM tile
  `<img>` 使用 `referrerPolicy="origin"`。Chromium、Firefox、WebKit browser gate 會攔截
  tile request，證明 Referer 只有 `http://127.0.0.1:<port>/` origin、不含
  `/activities/<id>`、query、fragment 或座標；若任一瀏覽器無法維持此條件，功能必須
  fail closed，不能為底圖降低全站 header。
- 圖磚使用遵守 [OSM tile usage policy](https://operations.osmfoundation.org/policies/tiles/)
  與 [tile-user privacy FAQ](https://osmfoundation.org/wiki/Services_and_tile_users_privacy_FAQ)。

## 7. Repo 與 notebook 規則

- Tracked file 禁止 DB、raw、真實 FIT/GPX/TCX、generated health report 與非空 notebook output。
- Notebook 所有 code cell 必須 `outputs=[]`、`execution_count=null`，且不得保留 attachments 或 error output。
- `.gitignore` 只阻止新檔，不會清除已 tracked blob 或 Git history；新增 remote/push 前必須讓所有 refs 通過 privacy scanner。
- CI、pre-commit、pre-push 使用同一 scanner，避免不同規則漂移。
- Release installer 若使用 `OPENTRAINER_ARTIFACT_DIR`，只接受 builder
  manifest 指定的 regular wheel/manifest；驗證後複製到私有暫存、再次計算 hash，
  避免共享目錄在驗證與安裝之間被替換。
- Dependency audit 僅匯出 `uv.lock` 中 base + analysis production graph，不能把
  token、config、DB 或 raw 內容送進 audit input。

## 8. 事件回報

若發現 credential 或健康資料可能外洩：

1. 立即停止 sync/dashboard 與任何 remote push。
2. 保存不含秘密內容的時間、路徑、commit/build ID 與事件範圍。
3. 先撤銷 credential，再清理工作樹與 Git history。
4. 驗證所有 refs、bundle、備份與 remote，不只檢查目前 branch。
5. 在 CHANGELOG 的 Security 區段記錄不含個資的修復摘要。

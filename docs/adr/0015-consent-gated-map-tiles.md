# ADR-0015：外部地圖圖磚採明確同意與 fail-closed

- 狀態：Accepted
- 日期：2026-08-31
- 決策者：專案 owner
- 相關：ADR-0001（三層產品）、ADR-0004（缺值契約）

## Context

活動 GPS 路線目前只在本機 SVG 中呈現。加入 OpenStreetMap 底圖能提供道路與地形脈絡，
但瀏覽器向外部 tile server 請求 `{z}/{x}/{y}` 時，供應商可看到使用者 IP、時間、
瀏覽器資訊與近似 viewport。即使應用程式沒有把 GPX 上傳，viewport 仍可能暴露活動位置。

OpenTrainer 的預設是 loopback-only、remote map provider 必須 opt-in；現行 CSP 只允許
self/data images，`Referrer-Policy` 為 `no-referrer`。OpenStreetMap 標準圖磚政策同時要求
可見 attribution、正常 browser caching、不可 bulk download，並可能要求有效 Referer。
直接放寬全站安全 header 會讓地圖便利性凌駕既有隱私契約。

## Decision

### 1. 預設不發出任何外部請求

本機 SVG route plot 永遠可用。只有 route tab 已可見且使用者明確選擇後，才 lazy import
Leaflet 並 mount tile layer。初始 render、prefetch、SSR、測試 fixture 與
其他頁面不得觸發 tile request。

Consent 提供兩個不同範圍：

- **僅本次載入**：只在目前 tab/session 記憶，不寫 durable preference；
- **允許並記住**：寫入本機 preference 與 immutable local event；之後 route tab 可自動載入。

Settings 必須可撤銷。撤銷後不再 mount external tile layer，立即回到本機 fallback。

### 2. 外連範圍最小化

第一版只允許 `https://tile.openstreetmap.org/{z}/{x}/{y}.png`：

- 不使用 geocoding、routing、telemetry 或第三方 marker assets；
- 不預抓、不提供離線下載、不繞過 browser cache、不 aggressive retry；
- CSP 只增加該 origin 至 `img-src`；`connect-src` 維持 `'self'`，除非 browser evidence
  證明必須改變並經另一次 review；
- 路線原始點仍只由 loopback FastAPI 回傳；tile path 只含底圖必要的 `{z}/{x}/{y}`，
  不附 activity id、原始 route point 或額外查詢參數。

### 3. OSM policy 與隱私 header 必須同時成立

Attribution 在地圖可見區永久顯示並連到 OpenStreetMap copyright。

Browser gate 必須證明 tile-level origin-only Referer（若政策要求）可在不傳 activity
path 的情況下送出，優先使用 tile element 的 scoped `referrerPolicy='origin'`，不改全站
`Referrer-Policy: no-referrer`。若 browser／Leaflet 無法同時滿足 OSM policy 與這個隱私
限制，功能 fail closed：只發布本機 route plot，等自架 tile 或另行審核的 proxy 設計；
不得靜默放寬全站 header。

### 4. 外部失敗不影響活動資料

Tile timeout、offline、429、policy rejection 或 JS chunk load error 只讓 map 降級；活動詳情、
GPS 路線、圖表與匯出仍可使用。UI 明確顯示 retry、只用本機圖或撤銷選項。

## Consequences

- 新增不會 invalidates analysis 的 map preference，並透過 local event 支援 replay。
- Leaflet 放在 route-specific lazy chunk；不能把地圖依賴拉入 App Shell。
- `docs/privacy.md` 必須說明 IP／時間／User-Agent／近似 viewport、one-time/persisted consent、
  revocation、attribution 與 OSM policy links。
- 記住同意提升便利性，但外部服務可用性不屬於 OpenTrainer SLA；本機 fallback 是產品契約。

## Verification

- Playwright network interception 證明 consent 前 non-loopback requests 為零。
- Consent 後只允許精確 tile host/path；測試拒絕其他 origin、geocoder 或 route query data。
- Browser evidence 驗證 attribution、scoped Referer 與撤銷；無法符合時 map gate 必須失敗。
- 390／768／1440、light/dark、keyboard/touch 與 axe critical/serious gate 全部通過。
- Production dependency audit 與每個 emitted JavaScript chunk 的 160 KiB gzip gate 通過。

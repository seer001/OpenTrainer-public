# 瀏覽器、RWD、無障礙與視覺基線

Playwright 使用兩種執行層級。一般本機、branch push 與 pull request 預設只跑
Chromium，維持快速回饋；nightly、tag push 與手動 release rehearsal 設定
`PLAYWRIGHT_ALL_BROWSERS=1`，以獨立 CI matrix 跑 Chromium、Firefox、WebKit。
三個 engine 都使用同一個 seeded FastAPI、完整 E2E、axe critical／serious
gate 與下述視覺契約。

Chromium 與 Firefox 在 Linux runner 執行，WebKit 在 macOS runner 執行，因為
Safari 只出現在 Apple 平台。Linux 版 WebKit 在 GitHub runner 上明顯較慢，也
曾把磁碟用滿，原因尚未查明，因此目前不在 Linux 上驗證 WebKit。

```bash
cd web
npm run test:e2e
PLAYWRIGHT_ALL_BROWSERS=1 npm run test:e2e -- --project=firefox
```

主要 React route 以 `React.lazy` 分包；App Shell 在 route chunk 載入期間仍保留，
內容區以 `Suspense` 提供可讀的 loading 狀態。release builder 對每個 emitted
JavaScript chunk 使用固定 `mtime=0` 的 gzip 計算，任何單一 chunk 超過
160 KiB 都會直接阻擋發布。

## 視覺基線策略

`e2e/visual-baseline-manifest.json` 是 fail-closed 的視覺基線。它必須完整列出
light／dark × 390／768／1440 六種情境，並固定 viewport、theme、density、
CSS 色彩 token、App Shell breakpoint geometry、導覽可見性與零水平溢位。
Playwright 逐項精確比對該結構化契約，同時在每個 browser job 產生實際 PNG
並保留 14 天作為人工審查證據。

固定 CSS 尺寸與 token 使用 exact match；唯一由字型行高影響的 mobile
topbar 高度採 manifest 內明示的窄幅上下界。這個容許範圍只吸收不同 engine
的 1px 字形量測差異，不容許 breakpoint、寬度、overflow 或導覽模式漂移。

目前不把開發者 Mac 產生的 pixel bitmap 當作 Linux CI 的 golden image。
即使 Chromium 版本相同，作業系統字型 fallback、字形 rasterizer 與 emoji
會造成非產品回歸的逐像素差異。結構化 manifest 因此是自動化阻擋基線；
實際 PNG 是同一個 pinned Playwright/browser 環境內的可追溯證據。若未來將
visual job 固定在版本化 container 並內嵌同一套授權字型，才可將 gate 升級成
跨執行環境的 `toHaveScreenshot` pixel baseline。

manifest 的 Node 測試會拒絕遺漏、重複或不完整的情境；Playwright test
則會拒絕 theme token、breakpoint、shell geometry、overflow 或 axe gate
漂移。修改版面契約時，必須同一個 review 明確更新 manifest。

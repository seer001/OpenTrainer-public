# ADR-0008：OpenAPI 產生器建置期公告的限期例外

狀態：Accepted
日期：2026-07-25
到期日：2026-09-30

## 決策

`openapi-typescript` 固定使用目前最新版 7.13.x。完整相依性稽核暫時接受其
`@redocly/openapi-core` 1.34.17 傳遞相依中的兩個 high 公告：

- `GHSA-52cp-r559-cp3m`（`js-yaml`）
- `GHSA-mh99-v99m-4gvg`（`brace-expansion`）

例外只適用於完整開發相依稽核，不適用於 production dependency 稽核。安全閘門會
確認 OpenAPI 輸入仍是由本機 `scripts/export_openapi.py` 直接產生、寫入私有暫存
目錄的 JSON；若改為接受外部輸入，例外立即失效。

## 理由

這兩個套件只在產生 TypeScript 型別時執行，不會包入瀏覽器 artifact 或 Python
wheel。最新版 `openapi-typescript` 仍限制 Redocly 1.x，而其可相容的最新版尚未
包含修補。強制覆寫 Redocly 2.x 會繞過上游相容性契約。

## 後續

- CI 與 release preflight 執行 `npm run audit:security --prefix web`。
- 2026-09-30 前重新檢查上游版本；有相容修補時立即移除例外。
- 不得讓產生器讀取下載內容、使用者上傳 YAML 或 repository 外部 schema。

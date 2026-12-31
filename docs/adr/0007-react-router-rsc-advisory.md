# ADR-0007：React Router RSC 公告的限期例外

狀態：Accepted
日期：2026-07-25
到期日：2026-10-31

## 決策

前端固定使用 `react-router-dom` 7.18.1。正式依賴安全閘門只暫時接受
`GHSA-qwww-vcr4-c8h2`，並在每次 CI 驗證下列前提：

- Experience Layer 是由 FastAPI 提供靜態檔案的純 BrowserRouter SPA。
- 專案沒有 React Server Components、server action 或 React Router RSC API。
- Dashboard 僅允許 loopback host，沒有未認證 LAN／外網部署。
- 例外於 2026-10-31 自動失效；上游有不受影響版本時立即升級並刪除例外。

`web/scripts/audit-production.mjs` 仍拒絕其他任何 high／critical 公告，也會在
source 出現 RSC/server API 時使例外失效。

## 理由

7.18.1 已修補舊版多個 open redirect、XSS、反序列化與 route matching 問題。
目前唯一 high 公告只影響本專案未使用的 RSC action handling。退回舊版會重新引入
多個可由一般 routing path 觸發的 high 公告，因此風險更高。

## 後續

- 每次 release 執行 `npm run audit:prod --prefix web`。
- 到期日前檢查上游修補版本；不得只延長日期而沒有新風險評估。

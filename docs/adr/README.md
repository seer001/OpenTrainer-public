# 架構決策紀錄（ADR）

ADR 記錄已接受且會約束實作的跨模組決策。狀態為 `Accepted` 的 ADR 是權威文件；若決策改變，新增 ADR 並在新舊文件互相標示 `Superseded by`／`Supersedes`，不覆寫歷史理由。

| ADR | 狀態 | 決策 |
|---|---|---|
| [0001](0001-three-layer-product.md) | Accepted | 產品採 Archive Core、Analysis Core、Experience Layer 三層。 |
| [0002](0002-react-progressive-replacement.md) | Accepted | React 為主要入口，逐路由替代 Streamlit。 |
| [0003](0003-archive-replay-local-ledger.md) | Accepted | 外部 payload 先 archive 後 parse；本機寫入以 event ledger 支援空 DB replay。 |
| [0004](0004-missing-data-contract.md) | Accepted | Missing/stale/not_provided 與數值 0 必須分離。 |
| [0005](0005-single-active-plan.md) | Accepted | Planning 同一時間只能有一份 active plan。 |
| [0006](0006-streamlit-retirement-gate.md) | Accepted | Streamlit 逐路由通過 parity 與觀察期後才退役。 |
| [0007](0007-react-router-rsc-advisory.md) | Accepted（限期） | React Router RSC 公告只在未使用 RSC 且 loopback-only 的前提下例外。 |
| [0008](0008-openapi-generator-build-advisories.md) | Accepted（限期） | OpenAPI 產生器的建置期公告不進入 production artifact，並設到期日。 |
| [0009](0009-unowned-specialized-activity-tables.md) | Accepted | 無 parser owner 的專項活動表需經兩個正式版本觀察，才能在 1.0.0 決定移除。 |
| [0010](0010-provider-neutral-activity-identity.md) | Accepted | 活動身分改為 `(source, source_activity_id)`；新增來源是 adapter 而非 schema migration。 |
| [0011](0011-cross-platform-support.md) | Accepted | 核心三平台可用且由各平台 CI 驗證；排程各自原生；隔離 runtime 維持 macOS 專屬。 |
| [0012](0012-time-driven-periodization.md) | Accepted | 週期化改為週內時間驅動、跨週負荷管控；強度分佈成為排課目標與驗收條件。 |
| [0013](0013-routine-without-a-goal.md) | Accepted | 沒有目標賽事時提供日常課表：不建立 plan、以單次採用落地、以已實現訓練量錨定漸進超負荷。 |
| [0014](0014-activity-intensity-ownership.md) | Accepted | 活動串流先正規化 source semantics；Analysis Core 以 as-of basis 與完整串流擁有強度區間、time-in-zone 及跑走分類。 |
| [0015](0015-consent-gated-map-tiles.md) | Accepted | 外部地圖圖磚預設關閉；只有明確同意後才能載入，且 OSM policy 與隱私 header 無法同時滿足時 fail closed。 |

ADR 不記工作清單；執行順序與版本見 [ROADMAP.md](../../ROADMAP.md)。

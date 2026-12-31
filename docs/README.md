# 文件索引與權威層級

本頁是 OpenTrainer 文件入口。文件若互相衝突，依下列順序判定；歷史 plan/spec 的 checkbox 不得覆蓋權威文件或已驗證的程式行為。

目前 released baseline 為 package `1.1.1`、schema head v33。部署版本必須由
annotated tag、CLI `--version`、artifact manifest、`/api/v1/meta` 與 doctor
共同確認。12 條 Streamlit route 已於 2026-08-17 完成 14 天觀察，並在 `1.0.0`
刪除；React/FastAPI 是唯一介面，Python Analysis Core 完整保留。

## 1. 權威產品文件

1. [產品章程](../PRODUCT_CHARTER.md)：使命、範圍、不可妥協原則與完成定義。
2. [能力矩陣](../CAPABILITY_MATRIX.md)：每項能力的 owner、Implemented/Partial/Planned/Deprecated 狀態與缺口。
3. [有效路線圖](../ROADMAP.md)：目前核准的版本成果與發布門檻。
4. [架構決策紀錄](adr/README.md)：跨層契約與已接受決策。
5. [CHANGELOG](../CHANGELOG.md)：已發布與尚未發布的使用者可見變更。

## 2. 已完成的工程遷移

Streamlit 介面已於 `1.0.0` 退役，React/FastAPI 成為唯一介面。驗收策略與
不刪除 Python 計算層的約束保留在
[ADR-0006](adr/0006-streamlit-retirement-gate.md)；公開 repository 不收錄含
環境資料的內部執行紀錄。

## 3. 架構與維運指南

- [新手上路](getting-started.md)：從 clone 到看到自己的資料，涵蓋 macOS／Linux／Windows。
- [維運指南](operations.md)：安裝、同步、備份、還原、schema 升級與疑難排解。
- [React/FastAPI 架構](react-architecture.md)：React、API、SQLite 與 Python Analysis Core 的邊界。
- [瀏覽器品質 gate](browser-quality-gates.md)：三 browser release matrix、RWD／axe 與視覺基線策略。
- [改名遷移指南](migration-opentrainer.md)：從 `garmin-tracker` 遷移到 `opentrainer` 的一次性步驟。
- [React 切換與回滾](migration-react.md)：schema rehearsal、正式 cutover、rollback 與 launchd 操作。
- [隱私、認證與本機資料](privacy.md)：資料分類、token、權限、登出與遺失裝置處理。
- [公開發布流程](public-release-workflow.md)：獨立 repository、批次 promotion 與歷史驗證。
- [RR recording setup](rr-recording-setup.md)：optional RR 資料來源設定。
- [訓練科學知識庫](training-science.md)：排課參數的證據來源、七套訓練哲學與已知空白。

指南描述目前或目標操作方式；若與 active runtime 不同，先用 CLI version、`/meta` build ID、schema 與 CHANGELOG 確認實際部署版本。
Release builder、exact-artifact install、external backup discovery、doctor live
build probe、Python dependency audit 與 changed-module coverage 的操作入口集中在
[維運指南](operations.md) 與 [React 切換與回滾](migration-react.md)。
專案定位、架構與品質門檻的對外說明在 [README](../README.md)。

## 4. 歷史設計與執行紀錄

開發期的 plan/spec 文件不隨開源發布：它們描述當時的意圖與過程，其中的
「complete」、checkbox、版本、schema 或 route 敘述多半已經過期，對外部讀者
是噪音而非說明。已驗收的決策留在 [ADR](adr/README.md)，已發布的事實留在
[CHANGELOG](../CHANGELOG.md)。


## 5. 文件維護規則

- 新增公開能力時，同步更新能力矩陣與 CHANGELOG。
- 改變資料所有權、跨層邊界、產品範圍或退役 gate 時，新增或取代 ADR。
- 只在路線圖維護有效工作，不回頭更新歷史計畫 checkbox。
- 文件不得嵌入真實健康資料、GPS、帳號、token、非匿名報告或 notebook outputs。
- 文件連結與版本在 release preflight 驗證。
- Release preflight 同時驗證 locked Python/npm production dependencies、global
  coverage 與 changed production module coverage；文件不得宣稱尚未產生的
  deployment/parity evidence。

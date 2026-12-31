# ADR-0011：跨平台支援的範圍與界線

- 狀態：Accepted
- 日期：2026-08-25
- 決策者：專案 owner

## Context

專案原本只在 macOS 上開發與使用。README 宣稱「Linux 可跑但不在 CI 覆蓋範圍」，
而 Windows 完全沒有提及。

實際情況與宣稱都不符：Linux CI job 其實一直在跑完整測試套件，而 Windows 上
**整個套件連 import 都會失敗**——`db/coordination.py` 在模組層 `import fcntl`。

產品方向改為「讓使用者擺脫單一平台依賴」之後，只支援一個作業系統是自相矛盾的。

## Decision

**核心（分析、API、儀表板、全部 CLI 指令）在三個平台都必須可用，且由該平台上的
CI job 驗證。** 平台支援是被驗證的事實，不是 README 裡的一句話。

**排程在三個平台都提供，但實作各自原生。**

| 平台 | 排程 | 憑證 |
|---|---|---|
| macOS | launchd LaunchAgent | Keychain |
| Linux | systemd **user** units | Secret Service / KWallet |
| Windows | 工作排程器（目前使用者） | 認證管理員 |

一律是使用者層級而非系統層級：資料是個人健康史、放在個人家目錄、憑證在個人
keyring 裡。系統層 daemon 需要 root 存取這些東西。

三者都必須支援「休眠錯過的排程在喚醒後補跑」（launchd `RunAtLoad`、
systemd `Persistent=true`、Task Scheduler `StartWhenAvailable`），因為筆電
在早上五點半通常是關著的。

**隔離 runtime 與原子版本切換維持 macOS 專屬。** `install.sh` 會建置可驗證的
release artifact、原子切換 `current` symlink、保留兩個版本以供回滾。把這一整套
複製到另外兩個平台是獨立的大工程，而它解決的問題（安全升級一個長期運行的安裝）
不是新使用者的第一個問題。Linux 與 Windows 提供的是針對 checkout 的排程，
也就是讓每日同步自動化的那一部分。

## Consequences

### 這個決定揭露的缺陷

在 POSIX 上被平台掩蓋、但其實是真實 bug 的四件事：

1. `import fcntl` 在模組層——Windows 沒有這個模組，套件無法 import。
   檔案鎖改為依平台分派。
2. TOML 把雙引號字串裡的反斜線當逃逸序列，所以 Windows 路徑
   `"C:\Users\..."` 以 "Invalid hex value" 失敗，訊息完全誤導。
3. `sqlite3.Connection.__exit__` 只結束交易而不關閉連線。POSIX 可以刪除
   開啟中的檔案所以無感；Windows 的開啟控制代碼會擋住刪除與取代。
   這在任何平台上都是控制代碼洩漏。
4. `read_text()` 未指定編碼。POSIX 預設 UTF-8；Windows 預設 cp1252，
   讀封存的 JSON 會炸。非 UTF-8 locale 的 Linux 也會。

第 3、4 點即使只支援 macOS 也應該修——只是永遠不會被發現。**在第二個作業
系統上執行測試，比任何靜態檢查都更能找出關於環境的隱含假設。**

### 後續

- 平台專屬測試必須同時加 skipif **與**對應平台的 CI job。只加 skipif 會讓
  「支援某平台」變成沒人驗證的宣稱。
- README 的平台表格必須反映 CI 的實際結果。Windows 目前標為 partial，
  因為測試套件仍有部分在該平台失敗；等它全綠再改。

## Verification

- `.github/workflows/ci.yml` 有三個平台的 job：Linux（完整套件、coverage、
  release 建置）、macOS（installer、doctor、Keychain）、Windows（import、
  完整套件、PowerShell 解析、實際註冊一個拋棄式排程工作）。
- `tests/test_analysis/test_connection_lifetime.py` 鎖住連線關閉的保證。
- `tests/test_config.py` 鎖住 Windows 路徑的兩種正確寫法與錯誤訊息。

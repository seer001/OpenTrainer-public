# 從 `garmin-tracker` 遷移到 `opentrainer`

文件角色：一次性操作指南。適用於在 `1.0.0` 改名前就已經安裝並運行的機器。

改名只發生在專案自己的識別字上。**Garmin 來源介接完全沒有改變**：
`garminconnect` 相依、`GarminAPI` 介接層、`sources/garmin_api.py`
與資料列上的 `source = 'garmin'` 都保持原樣。改的是專案叫什麼名字，不是它跟
Garmin 怎麼講話。

## 什麼變了

| 項目 | 舊 | 新 |
|---|---|---|
| Python 套件 | `garmin_tracker` | `opentrainer` |
| CLI 指令 | `garmin-tracker` | `opentrainer` |
| 環境變數 | `GARMIN_TRACKER_*` | `OPENTRAINER_*` |
| launchd label | `com.user.garmin-tracker.*` | `com.user.opentrainer.*` |
| 執行環境目錄 | `~/Library/Application Support/GarminTracker` | `…/OpenTrainer` |
| 記錄檔目錄 | `~/Library/Logs/GarminTracker` | `~/Library/Logs/OpenTrainer` |
| Keychain service | `garmin-tracker` | `opentrainer` |
| Garth token 目錄 | `~/.garmin-tracker/garth_tokens` | `~/.opentrainer/garth_tokens` |

**沒有變的**：資料庫格式、schema 版本序列、封存版面、備份 manifest 格式，
以及所有分析公式。資料檔案直接搬過去就能用，不需要轉換。

## 遷移步驟

以下每一步都可以先停下來檢查。整個過程中你的資料只有被複製，沒有被刪除。

### 1. 先備份，並確認備份是好的

```bash
garmin-tracker --config "$HOME/Library/Application Support/GarminTracker/config.toml" \
  backup --out "$HOME/Backups/garmin-tracker" --keep 8
garmin-tracker --config "$HOME/Library/Application Support/GarminTracker/config.toml" \
  backup-verify --out "$HOME/Backups/garmin-tracker" --latest --restore-smoke
```

沒有通過 `backup-verify` 就不要往下走。

### 2. 停掉舊的排程

```bash
for job in daily backup dashboard legacy-dashboard; do
  launchctl bootout "gui/$UID/com.user.garmin-tracker.$job" 2>/dev/null || true
done
launchctl list | grep garmin-tracker || echo "舊 job 已全部卸載"
```

`legacy-dashboard` 只有在 `1.0.0` 之前的版本才存在，找不到是正常的。

### 3. 複製資料到新位置

用複製而不是搬移，舊目錄留著當退路：

```bash
OLD="$HOME/Library/Application Support/GarminTracker"
NEW="$HOME/Library/Application Support/OpenTrainer"
mkdir -p "$NEW"
cp -R "$OLD/data" "$NEW/data"
cp -R "$OLD/backups" "$NEW/backups"
cp "$OLD/config.toml" "$NEW/config.toml"
chmod 700 "$NEW" "$NEW/data" "$NEW/backups"
```

編輯 `$NEW/config.toml`，把裡面所有 `GarminTracker` 路徑改成 `OpenTrainer`。

### 4. 搬移認證

Garth session token 只是檔案，直接複製：

```bash
cp -R "$HOME/.garmin-tracker" "$HOME/.opentrainer"
chmod 700 "$HOME/.opentrainer" "$HOME/.opentrainer/garth_tokens"
chmod 600 "$HOME/.opentrainer/garth_tokens/"*
```

Keychain 的密碼**不會**自動搬移，因為 service 名稱改了。重新存一次：

```bash
opentrainer --config "$NEW/config.toml" init
```

`init` 對一個已經存在且為 current schema 的資料庫是安全的：它只補上缺少的
migration，並要求輸入密碼。

### 5. 安裝新的執行環境

```bash
scripts/install.sh
```

第一次執行會建立私有設定但不載入任何 job。確認設定正確後再跑一次，
它才會載入三個 `com.user.opentrainer.*` job。

macOS 會把新的背景項目視為全新的東西，所以要到
系統設定 → 一般 → 登入項目與擴充功能 → 允許在背景執行，
把每一個 `opentrainer` 項目打開。installer 會驗證這件事，沒開就會 fail-closed。

### 6. 驗證

```bash
opentrainer --config "$NEW/config.toml" doctor --launchd
opentrainer --config "$NEW/config.toml" status
```

`status` 的活動筆數與涵蓋範圍應該跟遷移前一模一樣。確認之後，
再手動觸發一次每日同步確認認證有效：

```bash
launchctl kickstart -k "gui/$UID/com.user.opentrainer.daily"
tail -20 "$HOME/Library/Logs/OpenTrainer/daily.log"
```

### 7. 清掉舊的（確認新環境穩定運作幾天之後再做）

```bash
rm -rf "$HOME/Library/Application Support/GarminTracker"
rm -rf "$HOME/.garmin-tracker"
rm -rf "$HOME/Library/Logs/GarminTracker"
```

Keychain 裡舊的 `garmin-tracker` 項目要用「鑰匙圈存取」手動刪除。

## 回退

在第 7 步之前，回退就是反向操作：卸載 `com.user.opentrainer.*` job，
重新 bootstrap 舊的 plist。舊的資料目錄、token 與 Keychain 項目都還在原處，
從來沒有被動過。

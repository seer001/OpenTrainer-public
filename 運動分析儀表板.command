#!/bin/bash
# 運動分析儀表板啟動器 — 在 Finder 雙擊即可開啟
# (OpenTrainer 本機儀表板：FastAPI + React，預設 http://127.0.0.1:8000)

cd "$(dirname "$0")" || { echo "找不到專案資料夾"; exit 1; }

HOST="127.0.0.1"
PORT="${OPENTRAINER_PORT:-${1:-8000}}"

pause_and_exit() {
  echo
  echo "（按 Enter 關閉此視窗）"
  read -r
  exit "${1:-1}"
}

# 這個埠上是不是「我們的」儀表板：health 有回 2xx 才算
dashboard_alive() {
  curl -fsS -o /dev/null --max-time 2 "http://$HOST:$1/api/v1/health" 2>/dev/null
}

# 這個埠有沒有人在聽（不靠 lsof，bash 內建的 /dev/tcp 就夠）
port_busy() {
  (exec 3<>"/dev/tcp/$HOST/$1") >/dev/null 2>&1
}

# 已經開著就別再啟一份，直接把網頁叫出來
if dashboard_alive "$PORT"; then
  echo "▶ 儀表板已在執行中"
  echo "  開啟 http://$HOST:$PORT"
  open "http://$HOST:$PORT"
  exit 0
fi

# 埠被別的程式佔走時，往後找一個空的，而不是撞上 address already in use
if port_busy "$PORT"; then
  busy_port="$PORT"
  for p in $(seq $((busy_port + 1)) $((busy_port + 10))); do
    if dashboard_alive "$p"; then
      echo "▶ 儀表板已在執行中（埠 $p）"
      echo "  開啟 http://$HOST:$p"
      open "http://$HOST:$p"
      exit 0
    fi
    if ! port_busy "$p"; then PORT="$p"; break; fi
  done
  if [ "$PORT" = "$busy_port" ]; then
    echo "埠 $busy_port 之後 10 個埠都被佔用，請先關掉其他程式再試。"
    pause_and_exit 1
  fi
  echo "（埠 $busy_port 被其他程式佔用，改用 $PORT）"
fi

# 找 uv（Finder 啟動的 Terminal 可能沒載入完整 PATH）
if ! command -v uv >/dev/null 2>&1; then
  for p in "$HOME/.local/bin/uv" "/opt/homebrew/bin/uv" "/usr/local/bin/uv"; do
    [ -x "$p" ] && export PATH="$(dirname "$p"):$PATH" && break
  done
fi
if ! command -v uv >/dev/null 2>&1; then
  echo "找不到 uv。請先安裝：curl -LsSf https://astral.sh/uv/install.sh | sh"
  pause_and_exit 1
fi

URL="http://$HOST:$PORT"
echo "▶ 啟動運動分析儀表板…"
echo "  網址：$URL（伺服器就緒後會自動打開瀏覽器）"
echo "  關閉：在此視窗按 Ctrl+C"
echo

# 開瀏覽器的事丟到背景等，伺服器留在前景，Ctrl+C 才停得掉
(
  for _ in $(seq 1 60); do
    if dashboard_alive "$PORT"; then
      open "$URL"
      exit 0
    fi
    sleep 1
  done
  echo "（等了 60 秒伺服器仍未就緒，請手動開啟 $URL）"
) &
opener_pid=$!
trap 'kill "$opener_pid" 2>/dev/null; exit 130' INT TERM

uv run opentrainer dashboard --port "$PORT"
status=$?

kill "$opener_pid" 2>/dev/null
wait "$opener_pid" 2>/dev/null

# Ctrl+C（130）和正常結束就讓視窗收掉；真的出錯才停下來讓人看得到訊息
if [ "$status" -ne 0 ] && [ "$status" -ne 130 ]; then
  echo
  echo "儀表板結束，狀態碼 $status。"
  pause_and_exit "$status"
fi
exit "$status"

#!/usr/bin/env bash
# 统一入口：先把错误日志和脚本权限修好，再跑仓脚本。
# 飞牛的存储空间会把文件权限重置成 000；脚本不可执行 → cron 静默失败；
# 日志不可写 → 重定向失败 → 整轮不执行。这两处都要在每次跑之前修。
set -u
REPO="${1:-}"
BASE="${MONITOR_BASE:-/vol2/monitors}"
LOG="$BASE/logs/cron-errors.log"
mkdir -p "$BASE/logs" 2>/dev/null || true
touch "$LOG" 2>/dev/null || true
chmod 666 "$LOG" 2>/dev/null || true
SCRIPT="$BASE/repos/$REPO/scripts/run_nas.sh"
if [ ! -f "$SCRIPT" ]; then
  echo "$(date -Is) 缺少脚本 $SCRIPT" >> "$LOG" 2>/dev/null || true
  exit 1
fi
chmod 755 "$SCRIPT" 2>/dev/null || true
exec >>"$LOG" 2>&1
exec /bin/bash "$SCRIPT"

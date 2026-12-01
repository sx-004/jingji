#!/usr/bin/env bash
# 统一部署入口：拉最新代码 + 修权限。
# 必须用它，不要手动 git reset --hard —— 飞牛的目录权限会让 git checkout 把文件落成 000，
# 脚本不可执行，cron 会静默失败（stderr 被吞，日志一个字都没有）。
set -u
P="${MONITOR_PROXY:-http://127.0.0.1:7890}"
B="${MONITOR_BASE:-/vol2/monitors}/repos"
for repo in jiaoyisuo-jiankong bianquan-xinwen jujing-zhuanzhang redian-shijian guanjianci-jiance jingji; do
  cd "$B/$repo" || { echo "$repo 目录不存在"; continue; }
  printf '%-22s ' "$repo"
  if timeout 120 git -c http.proxy="$P" -c http.sslVerify=false fetch --depth 1 origin main >/dev/null 2>&1 \
     && git reset --hard FETCH_HEAD >/dev/null 2>&1; then
    chmod 755 "$B/$repo/scripts/run_nas.sh" 2>/dev/null
    chmod 755 "$B/$repo/scripts" 2>/dev/null
    echo "OK $(git rev-parse --short HEAD) 权限=$(ls -l scripts/run_nas.sh | awk '{print $1}')"
  else
    echo "拉取失败（保留现有代码）"
  fi
done

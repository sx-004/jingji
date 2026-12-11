#!/usr/bin/env python3
"""NAS 监控看门狗：定期检查「一切是否正常」，有问题才发邮件告警。

覆盖邮件告警本身盖不到的盲区：
- 代理整体不可用，但某些仓只判「部分源失败」（退出码 1）→ 任务层不告警；
- crontab 被删 / cron 停了 / NAS 重启后没恢复 → 任务根本没跑；
- 某个仓长时间没跑、或跑了一直没产出；
- mihomo 进程挂了、磁盘满了。

一切正常时安静退出，不发任何东西。
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE = Path(os.environ.get("MONITOR_BASE", "/vol2/monitors"))
LOGS = BASE / "logs"
STATE = BASE / "state" / "watchdog.json"
PROXY = os.environ.get("MONITOR_PROXY", "http://127.0.0.1:7890")
TZ = timezone(timedelta(hours=8))

# 仓名 -> 允许的最大间隔（分钟）。比 cron 周期宽裕，容忍偶发延迟。
REPOS = {
    "jiaoyisuo-jiankong": 60,     # cron 13,43（30 分钟）→ 2 倍即 60
    "jujing-zhuanzhang": 65,      # cron 5,35（30 分钟）；2 倍即 60，留 5 分钟余量
    "bianquan-xinwen": 120,       # 每小时 28 分
    "redian-shijian": 120,        # 每小时 51 分
    "guanjianci-jiance": 120,     # 每小时 37 分
    "jingji": 120,                # 每小时 8 分
}
LINE = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})\+08:00\s+(\S+)\s+exit=(\d+)")


def recent_runs(repo: str, count: int = 2):
    """返回该仓最近 count 轮 [(时间, 退出码)]，按时间正序；不够就有几条给几条。"""
    found = []
    for day in range(0, 3):
        path = LOGS / f"{repo}-{(datetime.now(TZ) - timedelta(days=day)).strftime('%Y%m%d')}.log"
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            m = LINE.match(line.strip())
            if m and m.group(2) == repo:
                found.append((datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=TZ),
                              int(m.group(3))))
        if len(found) >= count:
            break
    found.sort(key=lambda item: item[0])
    return found[-count:]


def last_run(repo: str):
    """返回 (最后运行时间, 退出码)；找不到返回 (None, None)。"""
    runs = recent_runs(repo, 1)
    return runs[-1] if runs else (None, None)


TS_ANY = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})\+08:00")
PUSH_FAIL = "Telegram 推送失败"


def recent_push_failure(minutes: int = 20) -> str:
    """最近 N 分钟内是否有仓出现 Telegram 推送失败；返回日志文件名，否则空串。

    失败行本身没有时间戳，用同一轮结尾的 `exit=` 行时间归位。
    这样即使看门狗检查时代理已恢复，也能发现"刚刚抖过一下"。
    """
    now = datetime.now(TZ)
    cutoff = now - timedelta(minutes=minutes)
    hits = []
    for day in (0, 1):
        day_tag = (now - timedelta(days=day)).strftime("%Y%m%d")
        for path in sorted(LOGS.glob(f"*-{day_tag}.log")):
            try:
                lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
            except Exception:
                continue
            stamps = []
            for index, line in enumerate(lines):
                m = TS_ANY.match(line.strip())
                if m:
                    stamps.append((index, datetime.strptime(
                        m.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=TZ)))
            for index, line in enumerate(lines):
                if PUSH_FAIL not in line:
                    continue
                after = [stamp for pos, stamp in stamps if pos > index]
                when = after[0] if after else (stamps[-1][1] if stamps else None)
                if when and when >= cutoff:
                    hits.append((when, path.name))
    return max(hits)[1] if hits else ""


def proxy_ok(url: str, attempts: int = 3) -> bool:
    """连着试几次再判定：单次抖动就报警会变成噪音。"""
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": PROXY, "https": PROXY}))
    for _ in range(max(1, attempts)):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with opener.open(req, timeout=25) as resp:
                if resp.status < 500:
                    return True
        except Exception:
            pass
        time.sleep(3)
    return False


MIHOMO_CONFIG = BASE / "proxy" / "config.yaml"


def _mihomo_api(path: str, method: str = "GET", body=None, timeout: int = 15):
    """调 mihomo 控制接口（外部控制器）。secret 可能在配置里带引号，要剥掉。"""
    import re as _re
    try:
        cfg = MIHOMO_CONFIG.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return None
    m = _re.search(r"^secret:\s*\"?([^\"\n]+)\"?", cfg, _re.M)
    secret = m.group(1).strip().strip('"') if m else ""
    mh = _re.search(r"^external-controller:\s*(\S+)", cfg, _re.M)
    host = mh.group(1).strip() if mh else "127.0.0.1:9090"
    url = "http://" + host + path
    req = urllib.request.Request(url, method=method,
                                 data=json.dumps(body).encode() if body else None,
                                 headers={"Authorization": "Bearer " + secret,
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "ignore")
        return json.loads(raw) if raw.strip().startswith(("{", "[")) else raw
    except Exception:
        return None


def _heal_proxy() -> str:
    """代理不通时自动换节点：逐个试 PROXY 组里的节点，換到能用为止。

    背景（2026-11-26）：韩国节点挂了，mihomo 的 URLTest 一小时都没自动跳走，
    导致六仓推送全停。这里用控制接口手动切。
    """
    proxies = _mihomo_api("/proxies")
    if not isinstance(proxies, dict):
        return ""
    groups = proxies.get("proxies") or {}
    group = groups.get("PROXY") or {}
    nodes = group.get("all") or []
    current = group.get("now") or ""
    for node in nodes:
        if node == current:
            continue
        if _mihomo_api("/proxies/PROXY", method="PUT", body={"name": node}) is None:
            continue
        time.sleep(2)
        if proxy_ok("https://api.telegram.org", attempts=1):
            return node
    return ""

def disk_free_gb(path: str) -> float:
    st = os.statvfs(path)
    return st.f_bavail * st.f_frsize / (1024 ** 3)


def load_state() -> dict:
    if STATE.exists():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_state(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    problems = []
    now = datetime.now(TZ)
    state = load_state()
    now_ts = time.time()

    tg_ok = proxy_ok("https://api.telegram.org")
    if not tg_ok:
        healed = _heal_proxy()
        if healed:
            problems.append(f"代理节点失效，已自动切换到「{healed}」")
            tg_ok = True
        else:
            problems.append("代理不通：经 127.0.0.1:7890 访问 api.telegram.org 失败（自动换节点也没救回来）")
    if tg_ok and not proxy_ok("https://api.binance.com/api/v3/ping"):
        problems.append("代理通了 Telegram 但访问 api.binance.com 失败")

    # 2026-12-01：凌晨推送 URLError 后，看门狗 15 分钟再查时代理已恢复，
    # 于是没换节点，下次抖动照样发生。这里改成"近期抖过就主动巡检"。
    if tg_ok and now_ts - float(state.get("__last_proactive_heal", 0)) > 6 * 3600:
        failed_log = recent_push_failure(20)
        if failed_log:
            healed = _heal_proxy()
            state["__last_proactive_heal"] = now_ts
            if healed:
                problems.append(
                    f"近期有 Telegram 推送失败（{failed_log}），已主动切换节点到「{healed}」")
            else:
                problems.append(
                    f"近期有 Telegram 推送失败（{failed_log}），主动巡检没找到更好的节点")

    for repo, limit in REPOS.items():
        ran_at, code = last_run(repo)
        if ran_at is None:
            problems.append(f"{repo}：最近三天没有运行记录")
        elif now - ran_at > timedelta(minutes=limit):
            problems.append(f"{repo}：已 {int((now - ran_at).total_seconds() // 60)} 分钟没跑（上限 {limit}）")
        elif code is not None and code > 1:
            # 2026-12-11：单轮失败不再告警。主人忙着时根本没空看，单轮抖动只是噪音；
            # 只有连续两轮都是真故障才报，单轮失败由每日汇总里提一句。
            recent = recent_runs(repo, 2)
            if len(recent) >= 2 and all(code_ > 1 for _, code_ in recent):
                codes = "、".join(str(code_) for _, code_ in recent)
                problems.append(f"{repo}：连续两轮真故障（退出码 {codes}）")

    if subprocess.run(["pgrep", "-f", "mihomo"], capture_output=True).returncode != 0:
        problems.append("mihomo（代理）进程不在了")

    # 脚本权限自检：飞牛目录权限会让 git checkout 把文件落成 000，cron 会静默失败
    for repo in REPOS:
        script = BASE / "repos" / repo / "scripts" / "run_nas.sh"
        if not script.exists():
            problems.append(f"{repo}：运行脚本不存在（{script}）")
            continue
        if not os.access(str(script), os.R_OK):
            try:
                os.chmod(str(script), 0o755)
                problems.append(f"{repo}：运行脚本没有读权限，已自动 chmod 755（可能是 git checkout 把权限落成 0）")
            except Exception as exc:
                problems.append(f"{repo}：运行脚本没有读权限且修不了：{exc}")
        elif not os.access(str(script), os.X_OK):
            try:
                os.chmod(str(script), 0o755)
                problems.append(f"{repo}：运行脚本没有执行权限，已自动 chmod 755")
            except Exception as exc:
                problems.append(f"{repo}：运行脚本没有执行权限且修不了：{exc}")

    # cron 的 stderr 落盘文件：里面有新内容说明有任务起不来
    err_log = LOGS / "cron-errors.log"
    if err_log.exists() and err_log.stat().st_size > 0:
        try:
            age_min = int((time.time() - err_log.stat().st_mtime) // 60)
            if age_min < 120:
                tail = err_log.read_text(encoding="utf-8", errors="ignore").strip().splitlines()[-3:]
                problems.append(f"cron 有报错（{age_min} 分钟前）：" + " | ".join(t[:120] for t in tail))
        except Exception:
            pass

    try:
        free = disk_free_gb("/vol2")
        if free < 5:
            problems.append(f"/vol2 剩余空间不足：{free:.1f} GB")
    except Exception as exc:
        problems.append(f"磁盘检查失败：{exc}")

    fresh = []
    for item in problems:
        last = state.get(item, 0)
        if now_ts - last > 6 * 3600:      # 同一问题 6 小时内只报一次
            fresh.append(item)
            state[item] = now_ts
    save_state(state)

    if not fresh:
        return 0
    text = "\n".join(["【看门狗告警】NAS 监控体检发现异常："] + [f"- {x}" for x in fresh]
                     + [f"\n检查时间：{now.strftime('%Y-%m-%d %H:%M')}（北京时间）"])
    print(text)
    helper = BASE / "bin" / "notify_email.py"
    if helper.exists():
        env = dict(os.environ)
        common = BASE / "env" / "common.env"
        if common.exists():
            for line in common.read_text(encoding="utf-8").splitlines():
                if "=" in line and not line.strip().startswith("#"):
                    k, _, v = line.partition("=")
                    env.setdefault(k.strip(), v.strip())
        env["SMTP_SUBJECT"] = "【看门狗告警】NAS 监控体检异常"
        subprocess.run([sys.executable, str(helper), text], env=env)
    return 1


if __name__ == "__main__":
    sys.exit(main())

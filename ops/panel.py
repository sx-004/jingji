#!/usr/bin/env python3
"""监控面板：手机/电脑浏览器打开，可调每个仓的推送频率、平时/熊市模式、立即运行。

访问： http://192.168.1.250:8787/?t=<token>
token 存在 /vol2/monitors/panel.token（600），丢了就看那个文件。
配置存在 /vol2/monitors/panel.json，保存时自动重写 crontab。
"""
import json
import os
import re
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

BASE = os.environ.get("MONITOR_BASE", "/vol2/monitors")
PORT = int(os.environ.get("MONITOR_PANEL_PORT", "8787"))
CFG = BASE + "/panel.json"
TOKEN_FILE = BASE + "/panel.token"
LOGS = BASE + "/logs"
REPOS = BASE + "/repos"
PYTHON = BASE + "/venv/bin/python"
LABELS = {"jiaoyisuo-jiankong": "交易所风险", "bianquan-xinwen": "币圈新闻",
              "jujing-zhuanzhang": "巨鲸转账", "redian-shijian": "热点事件",
              "guanjianci-jiance": "关键词监控", "jingji": "全球经济"}
REPO_NAMES = ["jiaoyisuo-jiankong", "bianquan-xinwen", "jujing-zhuanzhang",
              "redian-shijian", "guanjianci-jiance", "jingji"]
MINUTES = {"jiaoyisuo-jiankong": 13, "jujing-zhuanzhang": 5, "bianquan-xinwen": 28,
           "redian-shijian": 51, "guanjianci-jiance": 37, "jingji": 8}
INTERVALS = [15, 20, 30, 60, 120, 180, 360, 720]
# 各仓设计频率（面板没配置时用这个），别改成全是 60
BEAR_INTERVALS = {"jiaoyisuo-jiankong": 15}  # 熊市：交易所调密到 15 分钟
DEFAULT_INTERVALS = {"jiaoyisuo-jiankong": 30, "jujing-zhuanzhang": 30,
                     "bianquan-xinwen": 60, "redian-shijian": 60,
                     "guanjianci-jiance": 60, "jingji": 60}


def read_token():
    try:
        return open(TOKEN_FILE).read().strip()
    except Exception:
        return ""


def load_cfg():
    try:
        return json.load(open(CFG, encoding="utf-8"))
    except Exception:
        return {}


def save_cfg(cfg):
    json.dump(cfg, open(CFG, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


def last_run(repo):
    today = __import__("datetime").date.today().strftime("%Y%m%d")
    path = f"{LOGS}/{repo}-{today}.log"
    try:
        lines = [l for l in open(path, encoding="utf-8", errors="ignore").read().splitlines() if "exit=" in l]
        return lines[-1][:40] if lines else "今日未跑"
    except Exception:
        return "无日志"


def cron_expr(minutes: int, repo: str) -> str:
    """间隔分钟 → cron 表达式。带起始分钟偏移，保持“错开整点”的原设计。"""
    offset = MINUTES.get(repo, 0)
    if minutes < 60:
        return f"{offset}-{59}/{minutes} * * * *"   # 如 30 分钟、偏移 13 → 13,43
    hours = max(1, minutes // 60)
    if hours == 1:
        return f"{offset} * * * *"
    return f"{offset} */{hours} * * * *"

def regen_crontab(cfg):
    """按 panel.json 整体重建 crontab（六仓 + 看门狗 + 面板开机自启）。"""
    lines = [
        "SHELL=/bin/bash",
        "PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "# 六仓监控（频率由面板控制）；看门狗每 15 分钟；面板开机自启",
        f"*/15 * * * * {PYTHON} {BASE}/bin/watchdog.py >> {LOGS}/watchdog.log 2>&1",
        f"@reboot {PYTHON} {BASE}/bin/panel.py >> {LOGS}/panel.log 2>&1",
    ]
    for repo in REPO_NAMES:
        c = cfg.get(repo, {})
        minutes = int(c.get("interval") or DEFAULT_INTERVALS.get(repo, 60))
        expr = cron_expr(minutes, repo)
        lines.append(f"{expr} flock -n /tmp/mon-{repo}.lock /bin/bash {REPOS}/{repo}/scripts/run_nas.sh >/dev/null 2>>{LOGS}/cron-errors.log")
    proc = subprocess.run(["crontab", "-"], input="\n".join(lines) + "\n",
                          capture_output=True, text=True)
    return proc.returncode == 0


def run_now(repo):
    subprocess.Popen(["/vol2/monitors/bin/run_repo.sh", repo],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


def status_payload():
    cfg = load_cfg()
    out = {"repos": [], "server_time": __import__("datetime").datetime.now().strftime("%m-%d %H:%M"),
           "BEAR": BEAR_INTERVALS}
    for repo in REPO_NAMES:
        c = cfg.get(repo, {"interval": 60, "mode": "normal", "enabled": True})
        out["repos"].append({"name": repo, "label": LABELS.get(repo, repo), "interval": int(c.get("interval") or DEFAULT_INTERVALS.get(repo, 60)),
                             "mode": c.get("mode", "normal"),
                             "enabled": c.get("enabled", True),
                             "last": last_run(repo)})
    return out


PAGE = """<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>监控面板</title><style>
body{font-family:system-ui,-apple-system,sans-serif;background:#f2f5f7;color:#1c2b33;margin:0;padding:16px}
h1{font-size:20px}.card{background:#fff;border-radius:12px;padding:14px;margin-bottom:12px;box-shadow:0 1px 4px rgba(0,0,0,.08)}
.row{display:flex;justify-content:space-between;align-items:center;margin:6px 0}.name{font-weight:600}
select,button{padding:6px 10px;border-radius:8px;border:1px solid #cbd5dd;background:#fff;font-size:14px}
button{background:#2563eb;color:#fff;border:0;cursor:pointer}.btn2{background:#eef2f7;color:#1c2b33}
.ok{color:#15803d;font-size:12px}.err{color:#dc2626;font-size:12px}.last{color:#64748b;font-size:12px}
.badge{display:inline-block;padding:2px 8px;border-radius:6px;background:#fef3c7;color:#92400e;font-size:12px;margin-left:6px}
</style></head><body>
<h1>监控推送面板</h1><div id="msg" class="ok"></div><div id="list"></div>
<script>
const T=new URLSearchParams(location.search).get('t');
async function load(){const r=await fetch('/api/status?t='+T);const d=await r.json();const el=document.getElementById('list');el.innerHTML='';
for(const x of d.repos){const c=document.createElement('div');c.className='card';
c.innerHTML=`<div class="row"><span class="name">${x.name}</span><span class="badge">${x.label}</span><span class="last">${x.last}</span></div>
<div class="row"><label>间隔 <select id="iv_${x.name}">${[15,20,30,60,120,180,360,720].map(v=>`<option ${v==x.interval?'selected':''}>${v}</option>`).join('')}</select> 分钟</label></div>
<div class="row"><button onclick="save('${x.name}')">保存</button> <button class="btn2" onclick="runnow('${x.name}')">立即运行</button>
<span id="st_${x.name}" class="last">上次：${x.last}</span></div>`;el.appendChild(c);}}
async function save(n){const b={repo:n,interval:+document.getElementById('iv_'+n).value};
const r=await fetch('/api/save?t='+T,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)});
const d=await r.json();msg(d.ok?'已保存并更新定时':'保存失败：'+(d.error||''),d.ok);}
async function runnow(n){document.getElementById('msg').textContent='已触发，结果稍后见 Telegram';
await fetch('/api/run?t='+T,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({repo:n})});}
function msg(t,ok){const e=document.getElementById('msg');e.textContent=t;e.className=ok?'ok':'err';}
load();setInterval(load,60000);
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def _auth(self, qs):
        return qs.get("t", [""])[0] == read_token() and read_token() != ""

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path); qs = parse_qs(u.query)
        if not self._auth(qs):
            self.send_response(401); self.end_headers(); self.wfile.write(b"token missing"); return
        if u.path == "/api/status":
            return self._json(status_payload())
        if u.path == "/":
            body = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers(); self.wfile.write(body); return
        self.send_response(404); self.end_headers(); self.wfile.write(b"not found")

    def do_POST(self):
        u = urlparse(self.path); qs = parse_qs(u.query)
        if not self._auth(qs):
            return self._json({"ok": False, "error": "token missing"}, 401)
        length = int(self.headers.get("Content-Length") or 0)
        try:
            data = json.loads(self.rfile.read(length).decode()) if length else {}
        except Exception:
            return self._json({"ok": False, "error": "bad json"}, 400)
        if u.path == "/api/save":
            repo = data.get("repo", "")
            if repo not in REPO_NAMES:
                return self._json({"ok": False, "error": "unknown repo"}, 400)
            cfg = load_cfg()
            c = cfg.get(repo, {})
            c["interval"] = max(15, min(720, int(data.get("interval", 60))))
            c["mode"] = "bear" if data.get("mode") == "bear" else "normal"
            c["enabled"] = True
            cfg[repo] = c
            save_cfg(cfg)
            ok = regen_crontab(cfg)
            return self._json({"ok": ok, "error": "" if ok else "crontab 更新失败"})
        if u.path == "/api/run":
            repo = data.get("repo", "")
            if repo not in REPO_NAMES:
                return self._json({"ok": False, "error": "unknown repo"}, 400)
            run_now(repo)
            return self._json({"ok": True})
        return self._json({"ok": False, "error": "not found"}, 404)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    token = read_token()
    if not token:
        import secrets
        token = secrets.token_hex(8)
        open(TOKEN_FILE, "w").write(token + "\n")
        os.chmod(TOKEN_FILE, 0o600)
    print(f"面板已启动: http://0.0.0.0:{PORT}/?t={token}")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()

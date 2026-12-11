"""看门狗：近期推送失败要能被发现（哪怕当前探测是通的）。"""
import importlib.util
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("wd", ROOT / "watchdog.py")
wd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wd)


def test_detects_recent_failure(monkeypatch):
    now = datetime.now(wd.TZ)
    with tempfile.TemporaryDirectory() as tmp:
        logs = Path(tmp)
        day = now.strftime("%Y%m%d")
        stamp = (now - timedelta(minutes=3)).strftime("%Y-%m-%dT%H:%M:%S")
        (logs / f"jingji-{day}.log").write_text(
            f"{stamp}+08:00 jingji 本轮开始\n"
            "Telegram 推送失败，1 秒后重试（1/2）：URLError\n"
            f"{stamp}+08:00 jingji exit=5 elapsed=39s\n",
            encoding="utf-8")
        monkeypatch.setattr(wd, "LOGS", logs)
        assert wd.recent_push_failure(20) == f"jingji-{day}.log"


def test_ignores_old_failure(monkeypatch):
    now = datetime.now(wd.TZ)
    with tempfile.TemporaryDirectory() as tmp:
        logs = Path(tmp)
        day = now.strftime("%Y%m%d")
        stamp = (now - timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%S")
        (logs / f"jingji-{day}.log").write_text(
            f"{stamp}+08:00 jingji 本轮开始\n"
            "Telegram 推送失败：URLError\n"
            f"{stamp}+08:00 jingji exit=5 elapsed=39s\n",
            encoding="utf-8")
        monkeypatch.setattr(wd, "LOGS", logs)
        assert wd.recent_push_failure(20) == ""


def test_recent_runs_collects_two(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        logs = Path(tmp)
        day = datetime.now(wd.TZ).strftime("%Y%m%d")
        (logs / f"jingji-{day}.log").write_text(
            "2026-12-11T08:00:00+08:00 jingji exit=2 elapsed=40s\n"
            "2026-12-11T09:00:00+08:00 jingji exit=5 elapsed=41s\n",
            encoding="utf-8")
        monkeypatch.setattr(wd, "LOGS", logs)
        runs = wd.recent_runs("jingji", 2)
        assert [c for _, c in runs] == [2, 5]

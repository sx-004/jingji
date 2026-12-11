"""连续故障闸门：单轮失败不发信，连续到阈值才发。"""
import importlib.util
import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("notify_email", ROOT / "notify_email.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def test_gate_counts_up_to_threshold(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "sub", "repo.count")
        monkeypatch.setenv("FAIL_GATE_FILE", path)
        monkeypatch.setenv("FAIL_GATE_THRESHOLD", "3")
        assert mod._failure_gate() == 0     # 第 1 次：不发
        assert mod._failure_gate() == 0     # 第 2 次：不发
        assert mod._failure_gate() == 3     # 第 3 次：发，带连续次数


def test_gate_absent_env_always_sends(monkeypatch):
    monkeypatch.delenv("FAIL_GATE_FILE", raising=False)
    assert mod._failure_gate() == 1

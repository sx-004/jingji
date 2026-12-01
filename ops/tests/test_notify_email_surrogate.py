"""告警邮件必须能吞下日志里的坏字节，否则第二道防线会失效。"""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("notify_email", ROOT / "notify_email.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def test_surrogate_is_cleaned():
    bad = "日志\udce6中文"
    cleaned = mod._safe_text(bad)
    assert "\udce6" not in cleaned
    assert "日志" in cleaned and "中文" in cleaned
    # email 模块能接受清洗后的文本
    from email.message import EmailMessage
    msg = EmailMessage()
    msg.set_content(cleaned)
    assert "日志" in msg.get_content()

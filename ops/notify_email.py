#!/usr/bin/env python3
"""用 163 邮箱发告警信。Telegram 挂掉时的备用通道，不依赖 VPN。

环境变量：
  SMTP_USER   发件邮箱（需在 163 后台开启 SMTP 并拿到客户端授权码）
  SMTP_PASS   客户端授权码，不是登录密码
  SMTP_TO     收件邮箱，逗号分隔；默认发给 SMTP_USER 自己
  SMTP_HOST   默认 smtp.163.com，端口 465(SSL) / 587(STARTTLS)
"""
import os
import smtplib
import ssl
import sys
from email.message import EmailMessage
from email.utils import formataddr, formatdate


def _failure_gate() -> int:
    """连续故障闸门：只有同一仓连续失败到阈值才真发邮件。

    背景（2026-12-11）：主人忙时根本不看邮件和 Telegram，单轮失败发信只是噪音。
    改成"连续 N 轮才发"，单轮抖动直接静默——由巡检任务每 2 小时报给定时任务管家。
    环境变量 FAIL_GATE_FILE 指向计数文件；不设则该函数返回 1（每次都发，保持兼容）。
    """
    path = (os.environ.get("FAIL_GATE_FILE") or "").strip()
    if not path:
        return 1
    try:
        threshold = int(os.environ.get("FAIL_GATE_THRESHOLD") or "3")
    except ValueError:
        threshold = 3
    current = 0
    try:
        with open(path, "r", encoding="utf-8") as handle:
            current = int((handle.read() or "0").strip() or 0)
    except (OSError, ValueError):
        current = 0
    current += 1
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(str(current))
    except OSError:
        return 1
    return current if current >= threshold else 0


def _safe_text(value: str) -> str:
    """把日志里带进来的代理字符（surrogate）替换掉，否则 set_content 会抛 UnicodeEncodeError。

    飞牛上的中文日志偶尔含坏字节，Python 以 surrogateescape 读进来后送给 email 模块就炸，
    结果告警邮件发不出去——第二道防线失效，所以这里必须先净化。
    """
    return str(value).encode("utf-8", "replace").decode("utf-8")


def main() -> int:
    user = (os.environ.get("SMTP_USER") or "").strip()
    password = (os.environ.get("SMTP_PASS") or "").strip()
    if not user or not password:
        print("SMTP_USER / SMTP_PASS 未配置，跳过邮件告警")
        return 2
    streak = _failure_gate()
    if not streak:
        print("连续故障未达阈值，本轮不发邮件（单轮抖动交给巡检报给定时任务管家）")
        return 0
    body = _safe_text(" ".join(sys.argv[1:]) or "（无内容）")
    if streak:
        body = f"（同一仓已连续失败 {streak} 轮）\n" + body
    recipients = [x.strip() for x in (os.environ.get("SMTP_TO") or "").split(",") if x.strip()]
    if not recipients:
        recipients = [user]
    host = (os.environ.get("SMTP_HOST") or "smtp.163.com").strip()
    port = int((os.environ.get("SMTP_PORT") or "465").strip())

    msg = EmailMessage()
    msg["From"] = formataddr(("监控告警", user))
    msg["To"] = ", ".join(recipients)
    msg["Subject"] = _safe_text(os.environ.get("SMTP_SUBJECT") or "【监控告警】NAS 定时任务异常")
    msg["Date"] = formatdate(localtime=True)
    msg.set_content(body)

    try:
        if port == 465:
            ctx = ssl.create_default_context()
            with smtplib.SMTP_SSL(host, port, timeout=25, context=ctx) as s:
                s.login(user, password)
                s.send_message(msg, from_addr=user, to_addrs=recipients)
        else:
            with smtplib.SMTP(host, port, timeout=25) as s:
                s.starttls(context=ssl.create_default_context())
                s.login(user, password)
                s.send_message(msg, from_addr=user, to_addrs=recipients)
    except Exception as exc:  # noqa: BLE001
        print(f"邮件告警发送失败: {type(exc).__name__}: {exc}")
        return 1
    print(f"邮件告警已发往 {', '.join(recipients)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

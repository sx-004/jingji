"""华尔街见闻官方接口优先、RSSHub 兜底的回归测试。"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from monitor import http, rsshub, sources  # noqa: E402

ROUTE = next(r for r in sources.RSS_ROUTES if r.id == "wscn-global")


def _payload(ts):
    return {"code": 20000, "data": {"items": [
        {"id": 123, "content_text": "美联储快讯", "display_time": ts,
         "uri": "https://wallstreetcn.com/livenews/123"}]}}


def test_direct_api_first(monkeypatch):
    now = int(time.time())
    calls = []

    def fake_fetch(url, **kwargs):
        calls.append(url)
        return http.FetchResult(url, json.dumps(_payload(now)).encode(), 200)

    monkeypatch.setattr(rsshub.http, "fetch", fake_fetch)
    result = rsshub.fetch_route(ROUTE, since_ms=(now - 3600) * 1000, now_ms=now * 1000)
    assert result.ok and result.instance == "wscn_api"
    assert result.items and result.items[0].title == "美联储快讯"
    assert calls[0].startswith("https://api-one-wscn.awtmt.com/")


def test_falls_back_to_rsshub(monkeypatch):
    now = int(time.time())
    rss = ("<?xml version='1.0'?><rss><channel><item><title>备用快讯</title>"
           "<link>https://example.com/1</link>"
           f"<pubDate>{now}</pubDate></item></channel></rss>")

    def fake_fetch(url, **kwargs):
        if url.startswith("https://api-one-wscn.awtmt.com/"):
            return http.FetchResult(url, error_type="provider_error", error="模拟 502")
        return http.FetchResult(url, rss.encode(), 200)

    monkeypatch.setattr(rsshub.http, "fetch", fake_fetch)
    result = rsshub.fetch_route(ROUTE, since_ms=(now - 3600) * 1000, now_ms=now * 1000)
    assert result.ok and result.instance.startswith("https://")
    assert result.items and result.items[0].title == "备用快讯"

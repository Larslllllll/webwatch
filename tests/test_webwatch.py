"""Tests use fabricated HTML and a fake fetcher: no network is touched."""
from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from webwatch.diffing import compare, unified
from webwatch.extract import find_availability, find_prices, snapshot, strip_html
from webwatch.monitor import Target, check_target, expand_env, fetch, run_once
from webwatch.notify import ConsoleNotifier, WebhookNotifier, build
from webwatch.storage import Store

PAGE_V1 = """
<html><head><style>.x{color:red}</style><script>var a=1;</script></head>
<body><h1>Widget Pro</h1><p>Price: $199.00</p><p>In stock</p>
<div id="desc">Ships in two days.</div></body></html>
"""
PAGE_V2 = """
<html><head><style>.x{color:red}</style><script>var a=2;</script></head>
<body><h1>Widget Pro</h1><p>Price: $149.00</p><p>Out of stock</p>
<div id="desc">Ships in two days.</div></body></html>
"""


def test_strip_html_removes_script_and_style():
    text = strip_html(PAGE_V1)
    assert "var a=1" not in text
    assert "color:red" not in text
    assert "Widget Pro" in text


def test_price_and_availability_extraction():
    text = strip_html(PAGE_V1)
    assert "$199.00" in find_prices(text)
    assert "in_stock" in find_availability(text)


def test_snapshot_digest_is_stable_and_sensitive():
    a = snapshot("u", PAGE_V1)
    b = snapshot("u", PAGE_V1)
    c = snapshot("u", PAGE_V2)
    assert a.digest == b.digest
    assert a.digest != c.digest


def test_compare_first_seen():
    change = compare(None, snapshot("u", PAGE_V1))
    assert change.kinds == ["first_seen"]


def test_compare_detects_price_and_availability():
    change = compare(snapshot("u", PAGE_V1), snapshot("u", PAGE_V2))
    assert "price" in change.kinds
    assert "availability" in change.kinds
    assert change.price_before == ["$199.00"]
    assert change.price_after == ["$149.00"]


def test_compare_identical_pages_reports_no_change():
    change = compare(snapshot("u", PAGE_V1), snapshot("u", PAGE_V1))
    assert not change.changed
    assert change.summary().endswith("no change")


def test_unified_diff_mentions_changed_line():
    text = unified(snapshot("u", PAGE_V1), snapshot("u", PAGE_V2))
    assert "$149.00" in text


def test_store_roundtrip(tmp_path: Path):
    with Store(tmp_path / "t.db") as store:
        assert store.latest("u") is None
        store.save(snapshot("u", PAGE_V1))
        got = store.latest("u")
        assert got is not None and "Widget Pro" in got.text
        store.record_event("u", ["price"], "changed")
        assert store.events()[0]["kinds"] == "price"
        assert len(store.history("u")) == 1


def test_check_target_alerts_only_on_change(tmp_path: Path):
    pages = [PAGE_V1, PAGE_V1, PAGE_V2]
    sent = []

    class Spy(ConsoleNotifier):
        def send(self, subject, body):
            sent.append(subject)
            return True

    def fake_fetch(url, **kw):
        return pages.pop(0)

    target = Target(url="u")
    with Store(tmp_path / "t.db") as store:
        sinks = [Spy()]
        first = check_target(target, store, sinks, fetcher=fake_fetch)
        assert first.kinds == ["first_seen"]
        assert sent == []           # first_seen is not in alert_on
        second = check_target(target, store, sinks, fetcher=fake_fetch)
        assert not second.changed
        assert sent == []           # unchanged page must stay silent
        third = check_target(target, store, sinks, fetcher=fake_fetch)
        assert third.changed
        assert len(sent) == 1       # exactly one alert for the real change


def test_run_once_survives_a_failing_target(tmp_path: Path, capsys):
    def boom(url, **kw):
        raise RuntimeError("network down")
    with Store(tmp_path / "t.db") as store:
        results = run_once([Target(url="bad")], store, [], fetcher=boom)
    assert results == []
    assert "network down" in capsys.readouterr().out


def test_fetch_retries_then_succeeds():
    calls = {"n": 0}

    class FakeResp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b"<html>ok</html>"

    def flaky(req, timeout=None):
        calls["n"] += 1
        if calls["n"] < 3:
            raise OSError("temporary")
        return FakeResp()

    html = fetch("http://x", retries=3, backoff=0, opener=flaky)
    assert "ok" in html
    assert calls["n"] == 3


def test_fetch_gives_up_with_clear_error():
    def always_fail(req, timeout=None):
        raise OSError("dead")
    with pytest.raises(RuntimeError) as err:
        fetch("http://x", retries=2, backoff=0, opener=always_fail)
    assert "fetch failed" in str(err.value)


def test_expand_env_pulls_secrets_from_environment(monkeypatch):
    monkeypatch.setenv("MY_HOOK", "https://hook.example/abc")
    cfg = expand_env({"notify": {"webhook_url": "${MY_HOOK}", "console": True}})
    assert cfg["notify"]["webhook_url"] == "https://hook.example/abc"


def test_missing_env_becomes_empty_not_literal(monkeypatch):
    monkeypatch.delenv("NOPE", raising=False)
    assert expand_env("${NOPE}") == ""


def test_build_skips_unconfigured_sinks():
    sinks = build({"notify": {"console": True}})
    assert [s.name for s in sinks] == ["console"]


def test_webhook_failure_is_soft(capsys):
    hook = WebhookNotifier(url="http://127.0.0.1:9/none")
    assert hook.send("s", "b") is False
    assert "delivery failed" in capsys.readouterr().out


def test_fetch_does_not_retry_on_404():
    import urllib.error
    calls = {"n": 0}

    def not_found(req, timeout=None):
        calls["n"] += 1
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)

    with pytest.raises(RuntimeError) as err:
        fetch("http://x/missing", retries=3, backoff=0, opener=not_found)
    assert "HTTP 404" in str(err.value)
    assert calls["n"] == 1  # permanent error: exactly one attempt


def test_fetch_retries_on_429():
    import urllib.error
    calls = {"n": 0}

    class FakeResp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b"<html>ok</html>"

    def limited(req, timeout=None):
        calls["n"] += 1
        if calls["n"] < 2:
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {}, None)
        return FakeResp()

    assert "ok" in fetch("http://x", retries=3, backoff=0, opener=limited)
    assert calls["n"] == 2

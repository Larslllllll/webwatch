"""The monitoring loop: fetch, compare, persist, alert."""
from __future__ import annotations

import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from .diffing import Change, compare
from .extract import snapshot
from .notify import Notifier
from .storage import Store

_ENV_RE = re.compile(r"\$\{([A-Z0-9_]+)\}")


def expand_env(value):
    """Expand ${VAR} so secrets live in the environment, not in the config file."""
    if isinstance(value, str):
        return _ENV_RE.sub(lambda m: os.environ.get(m.group(1), ""), value)
    if isinstance(value, dict):
        return {k: expand_env(v) for k, v in value.items()}
    if isinstance(value, list):
        return [expand_env(v) for v in value]
    return value


@dataclass
class Target:
    url: str
    selector: str | None = None
    min_lines: int = 1
    alert_on: tuple[str, ...] = ("text", "price", "availability")


def fetch(url: str, timeout: int = 30, retries: int = 3, backoff: float = 2.0,
          opener=urllib.request.urlopen) -> str:
    """GET with bounded retries. Transient network failures must not crash the watcher."""
    last: Exception | None = None
    for attempt in range(retries):
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (compatible; webwatch/1.0; +monitoring)",
            "Accept": "text/html,application/xhtml+xml",
        })
        try:
            with opener(req, timeout=timeout) as resp:
                raw = resp.read()
            return raw.decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            # 4xx means the request itself is wrong; retrying cannot help.
            # 408 (timeout) and 429 (rate limited) are the two worth retrying.
            if 400 <= exc.code < 500 and exc.code not in (408, 429):
                raise RuntimeError(f"fetch failed for {url}: HTTP {exc.code} {exc.reason}") from exc
            last = exc
            if attempt < retries - 1:
                time.sleep(backoff * (2 ** attempt))
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            last = exc
            if attempt < retries - 1:
                time.sleep(backoff * (2 ** attempt))
    raise RuntimeError(f"fetch failed for {url}: {last}")


def check_target(target: Target, store: Store, sinks: list[Notifier],
                 fetcher=fetch) -> Change:
    """One full cycle for a single URL. Returns the classified change."""
    html = fetcher(target.url)
    new = snapshot(target.url, html, target.selector)
    old = store.latest(target.url)
    change = compare(old, new, min_lines=target.min_lines)

    if old is None or change.changed:
        store.save(new)

    interesting = [k for k in change.kinds if k in target.alert_on]
    if interesting:
        summary = change.summary()
        store.record_event(target.url, change.kinds, summary)
        subject = f"webwatch: {', '.join(interesting)} on {target.url}"
        for sink in sinks:
            sink.send(subject, summary)
    return change


def run_once(targets: list[Target], store: Store, sinks: list[Notifier],
             fetcher=fetch) -> list[Change]:
    results = []
    for target in targets:
        try:
            results.append(check_target(target, store, sinks, fetcher=fetcher))
        except Exception as exc:  # noqa: BLE001 - one bad URL must not stop the rest
            print(f"[error] {target.url}: {exc}")
    return results


def run_forever(targets: list[Target], store: Store, sinks: list[Notifier],
                interval_seconds: int = 86400, sleeper=time.sleep) -> None:
    while True:
        run_once(targets, store, sinks)
        sleeper(interval_seconds)

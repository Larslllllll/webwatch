"""Command line interface: init, check, watch, history, events, diff."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .diffing import unified
from .extract import snapshot
from .monitor import Target, expand_env, fetch, run_forever, run_once
from .notify import build as build_sinks
from .storage import Store

DEFAULT_CONFIG = {
    "database": "webwatch.db",
    "interval_seconds": 86400,
    "targets": [
        {"url": "https://example.com", "selector": None, "min_lines": 1,
         "alert_on": ["text", "price", "availability"]}
    ],
    "notify": {
        "console": True,
        "webhook_url": "${WEBWATCH_WEBHOOK_URL}",
        "email": {
            "host": "", "port": 587, "username": "${SMTP_USER}",
            "password": "${SMTP_PASSWORD}", "sender": "", "recipient": "", "use_tls": True
        }
    }
}


def load_config(path: str) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return expand_env(data)


def to_targets(config: dict) -> list[Target]:
    out = []
    for t in config.get("targets", []):
        out.append(Target(
            url=t["url"], selector=t.get("selector"),
            min_lines=int(t.get("min_lines", 1)),
            alert_on=tuple(t.get("alert_on", ["text", "price", "availability"])),
        ))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="webwatch", description="Monitor web pages and alert on changes.")
    parser.add_argument("--version", action="version", version=f"webwatch {__version__}")
    parser.add_argument("-c", "--config", default="webwatch.config.json")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="write a starter config file")
    sub.add_parser("check", help="run one pass over all targets")
    sub.add_parser("watch", help="run continuously on the configured interval")
    sub.add_parser("events", help="show recent change events")

    h = sub.add_parser("history", help="show stored snapshots for a URL")
    h.add_argument("url")

    d = sub.add_parser("diff", help="show a unified diff between the stored version and live")
    d.add_argument("url")

    args = parser.parse_args(argv)

    if args.command == "init":
        path = Path(args.config)
        if path.exists():
            print(f"{path} already exists; not overwriting")
            return 1
        path.write_text(json.dumps(DEFAULT_CONFIG, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {path}")
        return 0

    config = load_config(args.config)
    store = Store(config.get("database", "webwatch.db"))
    try:
        if args.command == "events":
            for e in store.events():
                print(f"{e['created_at']}  {e['kinds']:<22} {e['url']}")
            return 0

        if args.command == "history":
            for row in store.history(args.url):
                print(f"{row['seen_at']}  {row['digest'][:12]}  prices={row['prices'] or '-'}"
                      f"  avail={row['availability'] or '-'}")
            return 0

        if args.command == "diff":
            old = store.latest(args.url)
            if old is None:
                print("no stored version yet; run check first")
                return 1
            targets = {t.url: t for t in to_targets(config)}
            selector = targets[args.url].selector if args.url in targets else None
            new = snapshot(args.url, fetch(args.url), selector)
            text = unified(old, new)
            print(text or "no differences")
            return 0

        sinks = build_sinks(config)
        targets = to_targets(config)
        if args.command == "check":
            changes = run_once(targets, store, sinks)
            changed = [c for c in changes if c.changed]
            print(f"checked {len(changes)} target(s); {len(changed)} changed")
            return 0

        if args.command == "watch":
            interval = int(config.get("interval_seconds", 86400))
            print(f"watching {len(targets)} target(s) every {interval}s; Ctrl-C to stop")
            run_forever(targets, store, sinks, interval)
            return 0
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

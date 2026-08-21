# webwatch

Monitor web pages and get alerted only when something meaningful actually changes.

Built for the case where you care about one or a few pages and you need a dependable,
auditable answer to "did anything change, and what exactly?" — without false alarms.

## What it detects

- **Text changes** — added and removed lines, shown as a readable diff
- **Price changes** — `$199.00 -> $149.00`, including `USD/EUR/GBP/CHF/JPY` suffix formats
- **Availability changes** — `in_stock`, `out_of_stock`, `preorder`

Scripts, styles and markup are stripped before comparison, so a changed analytics tag or a
rotating CSS hash never triggers a false alert.

## Install

```bash
python3 -m pip install -e .
# optional: CSS selector support to narrow monitoring to one region of the page
python3 -m pip install -e ".[selectors]"
```

Requires Python 3.9+. The core has **no third-party dependencies**.

## Quick start

```bash
webwatch init                 # writes webwatch.config.json
# edit the config, then:
webwatch check                # one pass
webwatch watch                # continuous, on the configured interval
```

## Configuration

```json
{
  "database": "webwatch.db",
  "interval_seconds": 86400,
  "targets": [
    {
      "url": "https://example.com/product/123",
      "selector": "#product-detail",
      "min_lines": 1,
      "alert_on": ["text", "price", "availability"]
    }
  ],
  "notify": {
    "console": true,
    "webhook_url": "${WEBWATCH_WEBHOOK_URL}",
    "email": {
      "host": "smtp.example.com", "port": 587,
      "username": "${SMTP_USER}", "password": "${SMTP_PASSWORD}",
      "sender": "alerts@example.com", "recipient": "you@example.com",
      "use_tls": true
    }
  }
}
```

| Field | Meaning |
|---|---|
| `selector` | CSS selector to monitor one region only. Requires the `selectors` extra. Omit for the whole page. |
| `min_lines` | Raise above 1 to ignore tiny one-line churn and only alert on larger edits. |
| `alert_on` | Which change kinds trigger a notification. First capture never alerts. |
| `interval_seconds` | Delay between passes in `watch` mode. 86400 = daily. |

**Secrets never go in the config file.** Any `${VAR}` is expanded from the environment at load time:

```bash
export WEBWATCH_WEBHOOK_URL="https://hooks.slack.com/services/..."
export SMTP_USER="alerts@example.com"
export SMTP_PASSWORD="..."
```

The webhook body works with Slack and Discord out of the box. For Slack set
`"webhook_field": "text"`; Discord uses the default `"content"`.

## Commands

| Command | Purpose |
|---|---|
| `webwatch init` | Write a starter config (refuses to overwrite an existing one) |
| `webwatch check` | Run one pass over every target |
| `webwatch watch` | Run continuously on the configured interval |
| `webwatch events` | Recent change events, newest first |
| `webwatch history <url>` | Stored snapshots for one URL with digest, price and availability |
| `webwatch diff <url>` | Unified diff between the stored version and the page right now |

## Running it unattended

cron, daily at 07:00:

```cron
0 7 * * * cd /opt/webwatch && /usr/bin/python3 -m webwatch.cli -c webwatch.config.json check >> webwatch.log 2>&1
```

systemd service for `watch` mode:

```ini
[Unit]
Description=webwatch page monitor
After=network-online.target

[Service]
WorkingDirectory=/opt/webwatch
Environment=WEBWATCH_WEBHOOK_URL=https://...
ExecStart=/usr/bin/python3 -m webwatch.cli -c webwatch.config.json watch
Restart=always
RestartSec=30

[Install]
WantedBy=multi-user.target
```

## Reliability behaviour

- **Retries with backoff** on network errors, timeouts, `408` and `429`.
- **No retry on other 4xx** — a `404` is answered once with a clear error instead of three pointless attempts.
- **One bad URL never stops the run.** The error is reported and the remaining targets still get checked.
- **Notification failures are soft.** A dead webhook logs a warning; monitoring continues.
- **First capture never alerts.** You do not get a notification just for starting to watch a page.

## Storage

Everything lands in SQLite (`webwatch.db`), so history is queryable and replayable:

- `snapshots` — every stored version with digest, extracted prices, availability, timestamp
- `events` — every alert that fired, with its summary

A new snapshot is stored only when the content digest actually changes, so the database
stays small even on a daily schedule.

## Tests

```bash
python3 -m pip install -e ".[dev]"
python3 -m pytest -q
```

18 tests cover HTML stripping, price and availability extraction, digest stability, diff
classification, storage round-trips, retry and no-retry behaviour, environment expansion,
soft notification failure, and the full alert cycle. **No test touches the network** — a fake
fetcher supplies page versions.

## Design notes

- Comparison happens on normalized text, not raw HTML, which is what removes false positives.
- The fetcher is injectable (`fetcher=`), so the whole pipeline is testable offline.
- Notification sinks share one small interface, so adding Telegram or a ticket system is a
  single class, not a rewrite.

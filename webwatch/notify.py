"""Notification sinks. Every sink fails soft so one broken channel never stops monitoring."""
from __future__ import annotations

import json
import smtplib
import urllib.error
import urllib.request
from dataclasses import dataclass
from email.message import EmailMessage


class Notifier:
    name = "base"
    def send(self, subject: str, body: str) -> bool:  # pragma: no cover - interface
        raise NotImplementedError


@dataclass
class ConsoleNotifier(Notifier):
    name: str = "console"
    def send(self, subject: str, body: str) -> bool:
        print(f"[{self.name}] {subject}\n{body}")
        return True


@dataclass
class WebhookNotifier(Notifier):
    url: str
    name: str = "webhook"
    timeout: int = 15
    # Discord and Slack both accept a JSON body with a text field; key is configurable.
    field: str = "content"

    def send(self, subject: str, body: str) -> bool:
        payload = json.dumps({self.field: f"**{subject}**\n{body}"[:1900]}).encode()
        req = urllib.request.Request(
            self.url, data=payload,
            headers={"Content-Type": "application/json", "User-Agent": "webwatch/1.0"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return 200 <= resp.status < 300
        except (urllib.error.URLError, OSError) as exc:
            print(f"[webhook] delivery failed: {exc}")
            return False


@dataclass
class EmailNotifier(Notifier):
    host: str
    port: int
    username: str
    password: str
    sender: str
    recipient: str
    name: str = "email"
    use_tls: bool = True
    timeout: int = 30

    def send(self, subject: str, body: str) -> bool:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = self.sender
        msg["To"] = self.recipient
        msg.set_content(body)
        try:
            with smtplib.SMTP(self.host, self.port, timeout=self.timeout) as smtp:
                if self.use_tls:
                    smtp.starttls()
                if self.username:
                    smtp.login(self.username, self.password)
                smtp.send_message(msg)
            return True
        except Exception as exc:  # noqa: BLE001 - never let mail kill the loop
            print(f"[email] delivery failed: {exc}")
            return False


def build(config: dict) -> list[Notifier]:
    """Create sinks from config. Secrets come from env-expanded config, never hardcoded."""
    sinks: list[Notifier] = []
    n = config.get("notify", {}) or {}
    if n.get("console", True):
        sinks.append(ConsoleNotifier())
    if n.get("webhook_url"):
        sinks.append(WebhookNotifier(url=n["webhook_url"], field=n.get("webhook_field", "content")))
    email = n.get("email") or {}
    if email.get("host") and email.get("recipient"):
        sinks.append(EmailNotifier(
            host=email["host"], port=int(email.get("port", 587)),
            username=email.get("username", ""), password=email.get("password", ""),
            sender=email.get("sender", email.get("username", "")),
            recipient=email["recipient"], use_tls=bool(email.get("use_tls", True)),
        ))
    return sinks

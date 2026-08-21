"""Fetch a page and reduce it to the content that actually matters."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

_TAG_RE = re.compile(r"<(script|style|noscript)[^>]*>.*?</\1>", re.I | re.S)
_HTML_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"[ \t\r\f\v]+")
_BLANK_RE = re.compile(r"\n{3,}")

# Money like $1,299.00 / 1299.00 USD / EUR 49,99
_PRICE_RE = re.compile(
    r"(?:(?P<sym>[$\u20ac\u00a3\u00a5])\s?(?P<a>\d[\d.,]*)"
    r"|(?P<b>\d[\d.,]*)\s?(?P<cur>USD|EUR|GBP|CHF|JPY))",
    re.I,
)

_AVAIL_PATTERNS = [
    ("in_stock", re.compile(r"\b(in stock|available now|add to (?:cart|basket)|buy now)\b", re.I)),
    ("out_of_stock", re.compile(r"\b(out of stock|sold out|unavailable|back\s?order|notify me)\b", re.I)),
    ("preorder", re.compile(r"\b(pre-?order|coming soon)\b", re.I)),
]


def strip_html(html: str) -> str:
    """Turn markup into readable text without pulling in a parser dependency."""
    text = _TAG_RE.sub(" ", html)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"</(p|div|li|tr|h[1-6])>", "\n", text, flags=re.I)
    text = _HTML_RE.sub(" ", text)
    text = (text.replace("&nbsp;", " ").replace("&amp;", "&")
                .replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"'))
    text = _WS_RE.sub(" ", text)
    text = "\n".join(line.strip() for line in text.splitlines())
    return _BLANK_RE.sub("\n\n", text).strip()


def select(html: str, selector: str | None) -> str:
    """Optionally narrow to a region. Uses bs4 when present, else falls back to the whole page."""
    if not selector:
        return html
    try:
        from bs4 import BeautifulSoup  # optional dependency
    except Exception:
        return html
    soup = BeautifulSoup(html, "html.parser")
    parts = soup.select(selector)
    return "".join(str(p) for p in parts) if parts else html


def find_prices(text: str) -> list[str]:
    out = []
    for m in _PRICE_RE.finditer(text):
        if m.group("a") is not None:
            out.append(f"{m.group('sym')}{m.group('a')}")
        else:
            out.append(f"{m.group('b')} {m.group('cur').upper()}")
    return out


def find_availability(text: str) -> list[str]:
    return [name for name, rx in _AVAIL_PATTERNS if rx.search(text)]


@dataclass
class Snapshot:
    url: str
    text: str
    prices: list[str] = field(default_factory=list)
    availability: list[str] = field(default_factory=list)

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()

    def to_row(self) -> dict:
        return {
            "url": self.url,
            "digest": self.digest,
            "text": self.text,
            "prices": ",".join(self.prices),
            "availability": ",".join(self.availability),
        }


def snapshot(url: str, html: str, selector: str | None = None) -> Snapshot:
    """Build a normalized, comparable view of a page."""
    text = strip_html(select(html, selector))
    return Snapshot(url=url, text=text, prices=find_prices(text), availability=find_availability(text))

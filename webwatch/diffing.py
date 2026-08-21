"""Compare two snapshots and classify what changed."""
from __future__ import annotations

import difflib
from dataclasses import dataclass, field

from .extract import Snapshot


@dataclass
class Change:
    url: str
    kinds: list[str] = field(default_factory=list)
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    price_before: list[str] = field(default_factory=list)
    price_after: list[str] = field(default_factory=list)
    avail_before: list[str] = field(default_factory=list)
    avail_after: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.kinds)

    def summary(self) -> str:
        if not self.changed:
            return f"{self.url}: no change"
        bits = [f"{self.url}: {', '.join(self.kinds)}"]
        if "price" in self.kinds:
            bits.append(f"  price: {self.price_before or ['-']} -> {self.price_after or ['-']}")
        if "availability" in self.kinds:
            bits.append(f"  availability: {self.avail_before or ['-']} -> {self.avail_after or ['-']}")
        for line in self.added[:5]:
            bits.append(f"  + {line[:160]}")
        for line in self.removed[:5]:
            bits.append(f"  - {line[:160]}")
        extra = (len(self.added) - 5) + (len(self.removed) - 5)
        if extra > 0:
            bits.append(f"  ... {extra} more changed lines")
        return "\n".join(bits)


def _lines(text: str) -> list[str]:
    return [l for l in (s.strip() for s in text.splitlines()) if l]


def compare(old: Snapshot | None, new: Snapshot, min_lines: int = 1) -> Change:
    """Classify the difference. `min_lines` suppresses trivial one-line noise when raised."""
    change = Change(url=new.url)
    if old is None:
        change.kinds.append("first_seen")
        return change

    if old.digest == new.digest:
        return change

    old_lines, new_lines = _lines(old.text), _lines(new.text)
    matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in ("replace", "delete"):
            change.removed.extend(old_lines[i1:i2])
        if tag in ("replace", "insert"):
            change.added.extend(new_lines[j1:j2])

    if old.prices != new.prices:
        change.kinds.append("price")
        change.price_before, change.price_after = old.prices, new.prices
    if old.availability != new.availability:
        change.kinds.append("availability")
        change.avail_before, change.avail_after = old.availability, new.availability

    if (len(change.added) + len(change.removed)) >= min_lines and (change.added or change.removed):
        if "text" not in change.kinds:
            change.kinds.append("text")

    return change


def unified(old: Snapshot, new: Snapshot, context: int = 2) -> str:
    return "\n".join(difflib.unified_diff(
        _lines(old.text), _lines(new.text),
        fromfile="previous", tofile="current", lineterm="", n=context,
    ))

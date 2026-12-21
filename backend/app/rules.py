"""Offline, rule-based extractor.

Used when no Claude credentials are configured, and as a safety net if the
API call fails. It is deliberately simple: split the text into sentences,
find a date in each one, and classify the sentence by keywords.
"""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from typing import Optional

from dateutil import parser as dateparser

from .models import Item, Kind

MONTHS = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

DATE_PATTERNS = [
    # December 28, 2026 / Dec 28 / Dec. 28th
    re.compile(rf"\b{MONTHS}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s+\d{{4}})?\b", re.I),
    # 28 December 2026
    re.compile(rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+{MONTHS}(?:,?\s+\d{{4}})?\b", re.I),
    # 12/28/2026 or 12/28
    re.compile(r"\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b"),
    # 2026-12-28
    re.compile(r"\b\d{4}-\d{2}-\d{2}\b"),
]
RELATIVE = re.compile(
    r"\b(today|tonight|tomorrow|(?:this|next)\s+(?:" + "|".join(WEEKDAYS) + r")|"
    r"in\s+(\d{1,2})\s+days?)\b",
    re.I,
)
TIME_RE = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)", re.I)
MONEY_RE = re.compile(r"(?:\$|USD\s?)(\d{1,5}(?:,\d{3})*(?:\.\d{2})?)")

KEYWORDS: list[tuple[Kind, tuple[str, ...]]] = [
    (Kind.trial, ("free trial", "trial ends", "trial period", "trial expires")),
    (Kind.renewal, ("renew", "auto-renew", "subscription", "will be charged", "membership")),
    (Kind.bill, ("bill", "payment due", "amount due", "pay by", "invoice", "rent", "balance due", "autopay")),
    (Kind.appointment, ("appointment", "interview", "meeting", "check-in", "reservation", "office hours", "visit")),
    (Kind.deadline, ("due", "deadline", "submit", "submission", "last day", "closes", "expires", "register by", "apply by")),
]


def _sentences(text: str) -> list[str]:
    text = re.sub(r"[ \t]+", " ", text)
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    return [p.strip() for p in parts if len(p.strip()) > 3]


def _resolve_relative(match: re.Match, today: date) -> date:
    word = match.group(1).lower()
    if word in ("today", "tonight"):
        return today
    if word == "tomorrow":
        return today + timedelta(days=1)
    if match.group(2):
        return today + timedelta(days=int(match.group(2)))
    which, day = word.split()
    target = WEEKDAYS.index(day)
    if which == "this":
        return today + timedelta(days=(target - today.weekday()) % 7)
    # "next Tuesday" means the Tuesday of next week (US usage).
    next_monday = today + timedelta(days=7 - today.weekday())
    return next_monday + timedelta(days=target)


def _parse_date(sentence: str, today: date) -> Optional[tuple[date, str]]:
    for pat in DATE_PATTERNS:
        m = pat.search(sentence)
        if not m:
            continue
        raw = m.group(0)
        try:
            default = datetime(today.year, today.month, today.day)
            parsed = dateparser.parse(raw, default=default, fuzzy=True).date()
        except (ValueError, OverflowError):
            continue
        # A date with no year that already passed most likely means next year.
        if not re.search(r"\d{4}|/\d{2,4}\b", raw) and parsed < today - timedelta(days=30):
            parsed = parsed.replace(year=parsed.year + 1)
        return parsed, raw
    m = RELATIVE.search(sentence)
    if m:
        return _resolve_relative(m, today), m.group(0)
    return None


def _parse_time(sentence: str) -> Optional[time]:
    m = TIME_RE.search(sentence)
    if not m:
        return None
    hour, minute = int(m.group(1)), int(m.group(2) or 0)
    pm = m.group(3).lower().startswith("p")
    if hour > 12 or minute > 59:
        return None
    if pm and hour != 12:
        hour += 12
    if not pm and hour == 12:
        hour = 0
    return time(hour, minute)


def _classify(sentence: str) -> Optional[Kind]:
    low = sentence.lower()
    for kind, words in KEYWORDS:
        if any(w in low for w in words):
            return kind
    return None


def _title(kind: Kind, sentence: str, date_text: str) -> str:
    clean = sentence.replace(date_text, "").strip(" .,:;-")
    clean = re.sub(r"\s+", " ", clean)
    clean = re.sub(r"^(reminder|note|fyi)\s*:\s*", "", clean, flags=re.I)
    clean = re.sub(r"\s+(?:on|by|is|at|for|the|before)\s+(?=(?:at|and|,|$))", " ", clean)
    clean = re.sub(r"\s+(?:on|by|is|at|for|the|before)$", "", clean).strip(" ,")
    if len(clean) > 70:
        clean = clean[:67].rsplit(" ", 1)[0] + "..."
    prefix = {
        Kind.trial: "Cancel or keep trial",
        Kind.renewal: "Renewal",
        Kind.bill: "Pay",
        Kind.appointment: "Appt",
        Kind.deadline: "Due",
        Kind.event: "",
    }[kind]
    return f"{prefix}: {clean}" if prefix else clean


def extract_with_rules(text: str, today: date) -> list[Item]:
    items: list[Item] = []
    seen: set[tuple[str, date]] = set()
    sentences = _sentences(text)
    for idx, sentence in enumerate(sentences):
        found = _parse_date(sentence, today)
        if not found:
            continue
        due, raw = found
        kind = _classify(sentence)
        if kind is None:
            continue  # a date with no action word is usually noise ("Posted Dec 3")
        if kind == Kind.trial and re.search(r"\b(started|begins|began)\b", sentence, re.I):
            continue  # the start of a trial is not the date to act on
        # Prices often sit in the sentence right before or after the date.
        window = [sentence] + sentences[max(0, idx - 1):idx] + sentences[idx + 1:idx + 2]
        money = next((m for m in (MONEY_RE.search(s) for s in window) if m), None)
        item = Item(
            kind=kind,
            title=_title(kind, sentence, raw),
            due_date=due,
            due_time=_parse_time(sentence),
            amount=float(money.group(1).replace(",", "")) if money else None,
            currency="USD" if money else None,
            evidence=sentence[:300],
            confidence=0.5,
        )
        key = (item.title.lower(), item.due_date)
        if key not in seen:
            seen.add(key)
            items.append(item)
    return items

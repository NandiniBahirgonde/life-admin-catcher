"""Read the user's existing calendar so new items can be checked against it.

Point LAC_CALENDAR_ICS at an .ics file or URL. Every major calendar can give you
one: Google Calendar ("Secret address in iCal format"), Apple Calendar (File >
Export), Outlook ("Publish calendar"). Nothing is uploaded anywhere: the backend
runs on your own machine.
"""
from __future__ import annotations

import logging
import os
import time as _time
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Optional

import httpx
from icalendar import Calendar

from .models import Item, Kind

log = logging.getLogger(__name__)
CACHE_SECONDS = 600


@dataclass
class BusyBlock:
    summary: str
    start: datetime
    end: datetime
    all_day: bool


def _to_naive(value) -> tuple[datetime, bool]:
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone().replace(tzinfo=None)  # local wall-clock time
        return value, False
    return datetime.combine(value, time.min), True


def parse_ics(data: bytes | str) -> list[BusyBlock]:
    cal = Calendar.from_ical(data)
    blocks = []
    for ev in cal.walk("VEVENT"):
        if ev.get("dtstart") is None:
            continue
        start, all_day = _to_naive(ev.decoded("dtstart"))
        if ev.get("dtend") is not None:
            end, _ = _to_naive(ev.decoded("dtend"))
        else:
            end = start + (timedelta(days=1) if all_day else timedelta(hours=1))
        blocks.append(BusyBlock(str(ev.get("summary", "Busy")), start, end, all_day))
    return blocks


class Schedule:
    def __init__(self, source: Optional[str] = None):
        self.source = source if source is not None else os.environ.get("LAC_CALENDAR_ICS")
        self._cache: list[BusyBlock] = []
        self._loaded_at = 0.0

    def blocks(self) -> list[BusyBlock]:
        if not self.source:
            return []
        if _time.time() - self._loaded_at < CACHE_SECONDS:
            return self._cache
        try:
            if self.source.startswith(("http://", "https://", "webcal://")):
                url = self.source.replace("webcal://", "https://", 1)
                data = httpx.get(url, timeout=10, follow_redirects=True).content
            else:
                data = Path(self.source).expanduser().read_bytes()
            self._cache = parse_ics(data)
            self._loaded_at = _time.time()
        except Exception as exc:
            log.warning("Could not load calendar %s: %s", self.source, exc)
        return self._cache

    def conflicts_for(self, item: Item) -> list[str]:
        """Timed events that overlap an appointment, or a packed day before a deadline."""
        out = []
        day_blocks = [b for b in self.blocks() if b.start.date() <= item.due_date <= (b.end - timedelta(seconds=1)).date()]
        if item.due_time and item.kind in (Kind.appointment, Kind.event):
            start = datetime.combine(item.due_date, item.due_time)
            end = datetime.combine(item.due_date, item.end_time) if item.end_time else start + timedelta(hours=1)
            for b in day_blocks:
                if not b.all_day and b.start < end and start < b.end:
                    out.append(f"Overlaps '{b.summary}' ({b.start:%-I:%M %p}-{b.end:%-I:%M %p})")
        busy_hours = sum(
            (b.end - b.start).total_seconds() / 3600 for b in day_blocks if not b.all_day
        )
        if busy_hours >= 6:
            out.append(f"Busy day: {busy_hours:.0f}h already booked on {item.due_date:%a %b %-d}")
        return out

    def annotate(self, items: list[Item]) -> list[Item]:
        for item in items:
            item.conflicts = self.conflicts_for(item)
        return items

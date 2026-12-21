"""Build an .ics file that Apple Calendar, Google Calendar and Outlook can import."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from icalendar import Alarm, Calendar, Event

from .models import Item
from .reminders import LEAD_DAYS


def describe(item: Item) -> str:
    lines = []
    if item.amount is not None:
        lines.append(f"Amount: {item.currency or ''} {item.amount:,.2f}".replace("  ", " "))
    if item.notes:
        lines.append(item.notes)
    if item.evidence:
        lines.append(f'From the page: "{item.evidence}"')
    if item.source_url:
        lines.append(f"Source: {item.source_url}")
    lines.append("Added by Life Admin Catcher")
    return "\n".join(lines)


def build_ics(items: list[Item], tz: Optional[str] = None) -> bytes:
    zone = ZoneInfo(tz) if tz else None
    cal = Calendar()
    cal.add("prodid", "-//Life Admin Catcher//EN")
    cal.add("version", "2.0")
    now = datetime.now(timezone.utc)
    for i, item in enumerate(items):
        ev = Event()
        ev.add("uid", f"lac-{item.due_date.isoformat()}-{i}-{abs(hash(item.title))}@life-admin-catcher")
        ev.add("dtstamp", now)
        ev.add("summary", item.title)
        if item.due_time:
            start = datetime.combine(item.due_date, item.due_time, tzinfo=zone)
            end = (
                datetime.combine(item.due_date, item.end_time, tzinfo=zone)
                if item.end_time and item.end_time > item.due_time
                else start + timedelta(minutes=30)
            )
            ev.add("dtstart", start)
            ev.add("dtend", end)
        else:
            ev.add("dtstart", item.due_date)
            ev.add("dtend", item.due_date + timedelta(days=1))
        if item.location:
            ev.add("location", item.location)
        ev.add("description", describe(item))
        ev.add("categories", [item.kind.value])
        alarm = Alarm()
        alarm.add("action", "DISPLAY")
        alarm.add("description", item.title)
        alarm.add("trigger", timedelta(days=-LEAD_DAYS[item.kind]))
        ev.add_component(alarm)
        cal.add_component(ev)
    return cal.to_ical()

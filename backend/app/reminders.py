"""Decide when to remind someone, based on what kind of item it is.

The point is to remind early enough to *act*, not on the day itself:
cancelling a trial on the last day is risky, and a bill paid on the due
date can still post late.
"""
from __future__ import annotations

from datetime import date, timedelta

from .models import Item, Kind

LEAD_DAYS = {
    Kind.trial: 2,
    Kind.renewal: 3,
    Kind.bill: 3,
    Kind.deadline: 2,
    Kind.appointment: 1,
    Kind.event: 1,
}


def remind_on(item: Item, today: date) -> date:
    target = item.due_date - timedelta(days=LEAD_DAYS[item.kind])
    # Never schedule a reminder in the past; remind today instead.
    return max(target, today) if item.due_date >= today else item.due_date


def apply_reminders(items: list[Item], today: date) -> list[Item]:
    for item in items:
        item.remind_on = remind_on(item, today)
    return items

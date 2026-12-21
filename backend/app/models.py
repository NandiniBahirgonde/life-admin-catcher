"""Data models shared by the API, the extractors and the store."""
from __future__ import annotations

from datetime import date, time
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class Kind(str, Enum):
    deadline = "deadline"          # assignment, application, form due
    bill = "bill"                  # rent, utilities, credit card payment
    appointment = "appointment"    # doctor, advising, interview
    trial = "trial"                # free trial that turns into a paid plan
    renewal = "renewal"            # subscription renewal / auto-charge
    event = "event"                # anything else with a date


class Item(BaseModel):
    """One actionable thing pulled out of a page."""

    kind: Kind
    title: str = Field(description="Short, calendar-ready title, e.g. 'Pay Verizon bill'")
    due_date: date
    due_time: Optional[time] = None
    end_time: Optional[time] = None
    amount: Optional[float] = None
    currency: Optional[str] = None
    location: Optional[str] = None
    notes: Optional[str] = None
    evidence: Optional[str] = Field(default=None, description="The sentence the item came from")
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    # Filled in by the backend, not the extractor:
    remind_on: Optional[date] = None
    conflicts: list[str] = Field(default_factory=list)
    source_url: Optional[str] = None
    id: Optional[int] = None


class ExtractRequest(BaseModel):
    text: str = Field(min_length=1, max_length=200_000)
    source_url: Optional[str] = None
    page_title: Optional[str] = None
    today: Optional[date] = Field(default=None, description="The user's local date; defaults to server date")
    timezone: Optional[str] = Field(default=None, description="IANA zone of the user, e.g. America/Phoenix")


class ExtractResponse(BaseModel):
    items: list[Item]
    engine: str  # "claude" or "rules"


class SaveRequest(BaseModel):
    items: list[Item]


class IcsRequest(BaseModel):
    items: list[Item]
    timezone: Optional[str] = None

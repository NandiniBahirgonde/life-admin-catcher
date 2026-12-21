"""Turn messy page text into dated, actionable items.

The main path asks Claude for structured JSON. If no credentials are set up,
or the call fails, we fall back to the offline rule-based extractor so the
extension still works.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import date
from typing import Optional

from .models import Item, Kind
from .rules import extract_with_rules

log = logging.getLogger(__name__)

MODEL = os.environ.get("LAC_MODEL", "claude-opus-5-5")
MAX_INPUT_CHARS = 60_000  # long pages are trimmed to the most relevant chunk below

SYSTEM_PROMPT = """You help a busy person keep track of their life admin.
You read text the person copied from a web page or email and pull out the things
they must act on by a specific date: deadlines, bills, appointments, free trials
that will start charging, and subscription renewals.

Rules:
- Only include items that have (or clearly imply) a calendar date. Resolve relative
  dates ("tomorrow", "next Friday", "in 7 days", "30-day trial starting today")
  against the person's local date given below.
- For a free trial, the due date is the last day they can cancel without being
  charged. Put the price after the trial in amount.
- Titles are short and calendar-ready, start with a verb when natural, and name
  the company or course, e.g. "Cancel Spotify trial", "Submit CSE 463 Milestone 2",
  "Pay SRP electric bill".
- Leave out marketing dates, past events, publication dates and anything the person
  does not have to do something about.
- evidence is the exact sentence the item came from (max 300 characters).
- confidence is 0 to 1: how sure you are the item and date are right.
- If nothing is actionable, return an empty list."""

ITEM_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": [k.value for k in Kind]},
                    "title": {"type": "string"},
                    "due_date": {"type": "string", "description": "YYYY-MM-DD"},
                    "due_time": {"type": ["string", "null"], "description": "HH:MM, 24h"},
                    "end_time": {"type": ["string", "null"], "description": "HH:MM, 24h"},
                    "amount": {"type": ["number", "null"]},
                    "currency": {"type": ["string", "null"]},
                    "location": {"type": ["string", "null"]},
                    "notes": {"type": ["string", "null"]},
                    "evidence": {"type": "string"},
                    "confidence": {"type": "number"},
                },
                "required": [
                    "kind", "title", "due_date", "due_time", "end_time", "amount",
                    "currency", "location", "notes", "evidence", "confidence",
                ],
                "additionalProperties": False,
            },
        }
    },
    "required": ["items"],
    "additionalProperties": False,
}


def _trim(text: str) -> str:
    """Keep the request a sensible size. Most pages put the useful part near the top."""
    text = text.strip()
    return text if len(text) <= MAX_INPUT_CHARS else text[:MAX_INPUT_CHARS]


def _make_client():
    """Return an Anthropic client, or None when no credentials are configured.

    The SDK also picks up a profile from `ant auth login`, so we only skip the
    client when the user explicitly opts out with LAC_OFFLINE=1.
    """
    if os.environ.get("LAC_OFFLINE") == "1":
        return None
    try:
        import anthropic

        return anthropic.Anthropic()
    except Exception as exc:  # missing credentials raise at construction or first call
        log.info("Claude client unavailable, using rules: %s", exc)
        return None


class Extractor:
    def __init__(self, client=None, use_claude: Optional[bool] = None):
        self.client = client if client is not None else (_make_client() if use_claude is not False else None)

    def extract(
        self,
        text: str,
        today: date,
        timezone: Optional[str] = None,
        page_title: Optional[str] = None,
    ) -> tuple[list[Item], str]:
        if self.client is not None:
            try:
                return self._extract_claude(text, today, timezone, page_title), "claude"
            except Exception as exc:
                log.warning("Claude extraction failed, falling back to rules: %s", exc)
        return extract_with_rules(text, today), "rules"

    def _extract_claude(
        self, text: str, today: date, timezone: Optional[str], page_title: Optional[str]
    ) -> list[Item]:
        context = f"Today is {today.strftime('%A, %B %d, %Y')}"
        if timezone:
            context += f" ({timezone})"
        if page_title:
            context += f".\nPage title: {page_title}"
        response = self.client.beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            system=SYSTEM_PROMPT,
            output_config={
                "effort": "low",
                "format": {"type": "json_schema", "schema": ITEM_SCHEMA},
            },
            # If a safety classifier declines, retry on the recommended fallback model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=[
                {
                    "role": "user",
                    "content": f"{context}\n\n<page_text>\n{_trim(text)}\n</page_text>",
                }
            ],
        )
        if response.stop_reason == "refusal":
            raise RuntimeError("Claude declined this page")
        if response.stop_reason == "max_tokens":
            raise RuntimeError("Response was cut off")
        raw = next(b.text for b in response.content if b.type == "text")
        data = json.loads(raw)
        items = []
        for entry in data.get("items", []):
            try:
                items.append(Item.model_validate(entry))
            except Exception as exc:  # skip a malformed date rather than failing the page
                log.info("Skipping item %r: %s", entry.get("title"), exc)
        return items

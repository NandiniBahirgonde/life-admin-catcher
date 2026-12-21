# Life Admin Catcher

**A Chrome extension that finds the deadlines, bills, appointments and free trials buried in your emails and web pages, and gets them onto your calendar before they cost you.**

![Python](https://img.shields.io/badge/python-3.11%2B-blue) ![FastAPI](https://img.shields.io/badge/FastAPI-backend-009688) ![Chrome MV3](https://img.shields.io/badge/Chrome-Manifest%20V3-4285F4) ![Claude](https://img.shields.io/badge/AI-Claude-d97757)

## The problem

Everyday life admin arrives as unstructured text: a syllabus PDF, a "your trial has started" email, a utility bill, an appointment confirmation. The date that matters is in there somewhere, but nobody copies it into a calendar, so people:

- get charged for free trials they meant to cancel,
- pay bills late (and pay late fees),
- miss assignment and application deadlines,
- double-book appointments on top of classes or shifts.

Calendar apps only help once the date is *in* the calendar. This project closes that gap.

## What it does

1. **Catch.** Click the extension on any page (Gmail, Canvas, a receipt, a portal), or highlight text and right-click **Catch dates in selection**.
2. **Understand.** The backend sends the text to Claude, which returns structured items: kind (deadline, bill, appointment, trial, renewal), a calendar-ready title, date, time, amount, location, and the exact sentence it came from. Relative dates like "next Tuesday" or "14-day trial starting today" are resolved against your local date.
3. **Remind early enough to act.** Each kind gets its own lead time: trials 2 days before the charge, bills and renewals 3 days, deadlines 2 days, appointments 1 day.
4. **Check your schedule.** If you connect your calendar's .ics feed, new appointments are checked for overlaps ("Overlaps 'CSE 463 lecture' 2:00-3:15 PM"), and deadlines that land on a packed day get flagged.
5. **Add it.** One click opens a pre-filled Google Calendar event, or download a single `.ics` for Apple Calendar or Outlook, with alarms set.
6. **Keep track.** Saved items show up under **Coming up** (next 14 days plus anything overdue) and **Subscriptions** (every trial and renewal, with the total about to be charged).

It works without an API key too: a rule-based extractor (regex + `dateutil`) handles common phrasings offline, and is also the fallback if the AI call fails.

## Architecture

```
Chrome extension (MV3)                     Local backend (FastAPI, 127.0.0.1:8765)
┌───────────────────────┐   POST /extract  ┌──────────────────────────────────────────┐
│ popup.js              │ ───────────────▶ │ Extractor ── Claude (structured JSON)     │
│  - reads page or      │                  │      └─ fallback: rule-based extractor    │
│    selection          │ ◀─────────────── │ Reminders (lead time per kind)            │
│  - review + select    │   items          │ Schedule (your .ics feed → conflicts)     │
│  - Google Cal link    │   POST /items    │ Store (SQLite: upcoming, subscriptions)   │
│  - .ics download      │   POST /ics      │ ICS builder (events + alarms)             │
└───────────────────────┘                  └──────────────────────────────────────────┘
```

Design choices worth calling out:

- **Structured outputs, not prompt-and-pray.** The Claude call uses a JSON schema (`output_config.format`), so every response parses into a validated Pydantic `Item`. Items with a bad date are skipped one at a time instead of failing the page.
- **Graceful degradation.** No credentials, a network error, or a declined request all fall back to the rule engine, and the popup shows which engine ran.
- **Privacy by default.** The backend runs on your own machine and only accepts requests from the extension and localhost (CORS). Your calendar feed is read locally and never sent to the model.
- **Evidence for every item.** Each item carries the sentence it came from, so you can see why it was flagged before you add it.

## Run it on a Mac

**1. Start the backend**

```bash
git clone https://github.com/NandiniBahirgonde/life-admin-catcher.git
cd life-admin-catcher/backend
./run.sh            # creates a virtualenv on first run, then serves on :8765
```

For the AI extractor, sign in to the Claude API once in your terminal with `ant auth login`, or set an API key with `export ANTHROPIC_API_KEY=...` before `./run.sh`. Without either, it uses the offline rules.

Optional settings (environment variables):

| Variable | What it does |
|---|---|
| `LAC_CALENDAR_ICS` | Path or URL of your calendar's .ics feed, for conflict checks. In Google Calendar: Settings → your calendar → "Secret address in iCal format". |
| `LAC_MODEL` | Claude model to use (default `claude-opus-5-5`). |
| `LAC_OFFLINE=1` | Force the rule-based extractor. |
| `LAC_DB` | Where saved items live (default `~/.life-admin-catcher/items.db`). |

**2. Load the extension**

1. Open `chrome://extensions` and turn on **Developer mode** (top right).
2. Click **Load unpacked** and pick the `extension/` folder.
3. Pin it, open [`docs/demo-page.html`](docs/demo-page.html) in Chrome, and click the icon (or press **⌘⇧L**). It should find six items.

## Tests

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest
```

The tests cover the rule extractor (absolute, slash, relative and yearless dates; times; prices), the full API flow with a mocked Claude client, the fallback path, past-date filtering, saving and de-duplication, the subscriptions total, the .ics export, and the schedule-conflict checks.

## API

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Which engine is active, and whether a calendar is connected |
| `POST` | `/extract` | `{text, source_url?, page_title?, today?, timezone?}` → items |
| `POST` | `/items` | Save selected items (upserts on title + date) |
| `GET` | `/items/upcoming?days=14` | Saved items due soon |
| `GET` | `/items/overdue` | Saved items past due and not done |
| `GET` | `/subscriptions` | Trials and renewals, plus the total about to be charged |
| `POST` | `/items/{id}/done` | Mark an item done |
| `POST` | `/ics` | Download selected items as an .ics file with alarms |

## Roadmap

- Read PDFs (syllabi, leases) directly, not just page text
- Gmail add-on that scans new mail in the background and sends a weekly digest
- Two-way Google Calendar sync through OAuth instead of template links
- Learn your preferred reminder lead times from what you edit

## License

MIT

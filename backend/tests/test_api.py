import json
from datetime import date
from types import SimpleNamespace

from fastapi.testclient import TestClient
from icalendar import Calendar

from app.extractor import Extractor
from app.main import create_app
from app.schedule import Schedule
from app.store import Store

TODAY = "2026-12-21"

CAL = b"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//test//EN
BEGIN:VEVENT
UID:1
SUMMARY:CSE 463 lecture
DTSTART:20261229T140000
DTEND:20261229T151500
END:VEVENT
END:VCALENDAR
"""


class FakeMessages:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            stop_reason="end_turn",
            content=[SimpleNamespace(type="text", text=json.dumps(self.payload))],
        )


def fake_client(payload):
    return SimpleNamespace(beta=SimpleNamespace(messages=FakeMessages(payload)))


def make(tmp_path, client=None, calendar=None):
    cal_path = None
    if calendar:
        cal_path = tmp_path / "cal.ics"
        cal_path.write_bytes(calendar)
    ex = Extractor(client=client) if client else Extractor(use_claude=False)
    app = create_app(ex, Store(tmp_path / "t.db"), Schedule(str(cal_path) if cal_path else ""))
    return TestClient(app)


def test_rules_engine_end_to_end(tmp_path):
    c = make(tmp_path)
    r = c.post("/extract", json={"text": "Your free trial ends Dec 30. Then $9.99/mo.", "today": TODAY})
    body = r.json()
    assert body["engine"] == "rules"
    item = body["items"][0]
    assert item["kind"] == "trial"
    assert item["remind_on"] == "2026-12-28"  # two days early, so there's time to cancel


def test_claude_engine_parses_structured_output(tmp_path):
    payload = {"items": [{
        "kind": "appointment", "title": "Advising appointment", "due_date": "2026-12-29",
        "due_time": "14:30", "end_time": "15:00", "amount": None, "currency": None,
        "location": "BYENG 210", "notes": None, "evidence": "next Tuesday at 2:30 pm",
        "confidence": 0.95,
    }]}
    client = fake_client(payload)
    c = make(tmp_path, client=client, calendar=CAL)
    r = c.post("/extract", json={"text": "...", "today": TODAY, "timezone": "America/Phoenix"})
    body = r.json()
    assert body["engine"] == "claude"
    assert body["items"][0]["conflicts"][0].startswith("Overlaps 'CSE 463 lecture'")
    sent = client.beta.messages.calls[0]
    assert sent["model"] == "claude-opus-5-5"
    assert sent["output_config"]["format"]["type"] == "json_schema"
    assert "Tuesday, December 22" not in sent["messages"][0]["content"]
    assert "Monday, December 21, 2026 (America/Phoenix)" in sent["messages"][0]["content"]


def test_claude_failure_falls_back_to_rules(tmp_path):
    class Broken:
        class beta:
            class messages:
                @staticmethod
                def create(**_):
                    raise RuntimeError("no credentials")
    c = make(tmp_path, client=Broken())
    r = c.post("/extract", json={"text": "Rent payment due Jan 1, 2027.", "today": TODAY})
    assert r.json()["engine"] == "rules"
    assert r.json()["items"][0]["kind"] == "bill"


def test_past_items_are_dropped(tmp_path):
    c = make(tmp_path)
    r = c.post("/extract", json={"text": "Payment due December 1, 2026.", "today": TODAY})
    assert r.json()["items"] == []


def test_save_upcoming_subscriptions_done(tmp_path):
    c = make(tmp_path)
    items = c.post("/extract", json={
        "text": "Free trial ends Dec 30, 2026, then $9.99. Netflix membership renews Jan 2, 2027 for $15.49.",
        "today": TODAY,
    }).json()["items"]
    saved = c.post("/items", json={"items": items}).json()
    assert len(saved) == 2 and all(s["id"] for s in saved)
    # saving twice doesn't duplicate
    c.post("/items", json={"items": items})
    up = c.get("/items/upcoming", params={"today": TODAY}).json()
    assert len(up) == 2
    subs = c.get("/subscriptions").json()
    assert subs["total_at_stake"] == 25.48
    assert c.post(f"/items/{saved[0]['id']}/done").json() == {"ok": True}
    assert len(c.get("/items/upcoming", params={"today": TODAY}).json()) == 1
    assert c.post("/items/9999/done").status_code == 404


def test_ics_export_has_events_and_alarms(tmp_path):
    c = make(tmp_path)
    items = c.post("/extract", json={
        "text": "Your advising appointment is Dec 29 at 2:30 pm. Rent payment due Jan 1, 2027.",
        "today": TODAY,
    }).json()["items"]
    r = c.post("/ics", json={"items": items, "timezone": "America/Phoenix"})
    assert r.headers["content-type"].startswith("text/calendar")
    cal = Calendar.from_ical(r.content)
    events = list(cal.walk("VEVENT"))
    assert len(events) == 2
    assert all(list(e.walk("VALARM")) for e in events)
    rent = [e for e in events if "Rent" in str(e["summary"]) or "rent" in str(e["summary"])][0]
    assert rent.decoded("dtstart") == date(2027, 1, 1)  # all-day


def test_busy_day_warning(tmp_path):
    busy = b"BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:x\n" + b"".join(
        f"BEGIN:VEVENT\nUID:{h}\nSUMMARY:Shift\nDTSTART:20261230T{h:02d}0000\nDTEND:20261230T{h+1:02d}0000\nEND:VEVENT\n".encode()
        for h in range(9, 16)
    ) + b"END:VCALENDAR\n"
    c = make(tmp_path, calendar=busy)
    items = c.post("/extract", json={"text": "Project report due Dec 30, 2026.", "today": TODAY}).json()["items"]
    assert any("Busy day" in w for w in items[0]["conflicts"])

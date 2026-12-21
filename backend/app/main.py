"""FastAPI app the browser extension talks to.

Run with: uvicorn app.main:create_app --factory --port 8765
"""
from __future__ import annotations

import logging
from datetime import date, time
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response

from .extractor import Extractor
from .ics import build_ics
from .models import ExtractRequest, ExtractResponse, IcsRequest, Item, SaveRequest
from .reminders import apply_reminders
from .schedule import Schedule
from .store import Store

logging.basicConfig(level=logging.INFO)


def create_app(
    extractor: Optional[Extractor] = None,
    store: Optional[Store] = None,
    schedule: Optional[Schedule] = None,
) -> FastAPI:
    app = FastAPI(title="Life Admin Catcher", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        # Only the extension (and local tools) should call this server.
        allow_origin_regex=r"^(chrome-extension://.*|http://(localhost|127\.0\.0\.1)(:\d+)?)$",
        allow_methods=["*"],
        allow_headers=["*"],
    )
    ex = extractor or Extractor()
    st = store or Store()
    sc = schedule or Schedule()

    @app.get("/health")
    def health():
        return {"ok": True, "engine": "claude" if ex.client is not None else "rules",
                "calendar_connected": bool(sc.source)}

    @app.post("/extract", response_model=ExtractResponse)
    def extract(req: ExtractRequest):
        today = req.today or date.today()
        items, engine = ex.extract(req.text, today, req.timezone, req.page_title)
        items = [i for i in items if i.due_date >= today]  # nothing to act on in the past
        for item in items:
            item.source_url = req.source_url
        apply_reminders(items, today)
        sc.annotate(items)
        items.sort(key=lambda i: (i.due_date, i.due_time or time.min))
        return ExtractResponse(items=items, engine=engine)

    @app.post("/items", response_model=list[Item])
    def save(req: SaveRequest):
        return st.save(req.items)

    @app.get("/items/upcoming", response_model=list[Item])
    def upcoming(days: int = 14, today: Optional[date] = None):
        return st.upcoming(today or date.today(), days)

    @app.get("/items/overdue", response_model=list[Item])
    def overdue(today: Optional[date] = None):
        return st.overdue(today or date.today())

    @app.get("/subscriptions")
    def subscriptions():
        subs = st.subscriptions()
        monthly = sum(s.amount or 0 for s in subs)
        return {"items": subs, "total_at_stake": round(monthly, 2)}

    @app.post("/items/{item_id}/done")
    def done(item_id: int):
        if not st.mark_done(item_id):
            raise HTTPException(404, "No such item")
        return {"ok": True}

    @app.post("/ics")
    def ics(req: IcsRequest):
        body = build_ics(req.items, req.timezone)
        return Response(
            content=body,
            media_type="text/calendar",
            headers={"Content-Disposition": 'attachment; filename="life-admin.ics"'},
        )

    return app


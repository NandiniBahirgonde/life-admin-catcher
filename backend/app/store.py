"""Tiny SQLite store for items the user chose to keep.

It powers the "Coming up" list and the subscriptions view in the popup.
"""
from __future__ import annotations

import os
import sqlite3
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

from .models import Item, Kind

DEFAULT_DB = Path(os.environ.get("LAC_DB", "~/.life-admin-catcher/items.db")).expanduser()


class Store:
    def __init__(self, path: Path | str = DEFAULT_DB):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY,
                kind TEXT NOT NULL,
                title TEXT NOT NULL,
                due_date TEXT NOT NULL,
                data TEXT NOT NULL,
                done INTEGER NOT NULL DEFAULT 0,
                UNIQUE(title, due_date)
            )"""
        )
        self.db.commit()

    def save(self, items: list[Item]) -> list[Item]:
        saved = []
        for item in items:
            data = item.model_copy(update={"id": None}).model_dump_json()
            cur = self.db.execute(
                """INSERT INTO items (kind, title, due_date, data) VALUES (?, ?, ?, ?)
                   ON CONFLICT(title, due_date) DO UPDATE SET data=excluded.data, kind=excluded.kind
                   RETURNING id""",
                (item.kind.value, item.title, item.due_date.isoformat(), data),
            )
            saved.append(item.model_copy(update={"id": cur.fetchone()[0]}))
        self.db.commit()
        return saved

    def _rows(self, where: str, args: tuple) -> list[Item]:
        rows = self.db.execute(
            f"SELECT id, data FROM items WHERE {where} ORDER BY due_date, title", args
        ).fetchall()
        return [Item.model_validate_json(data).model_copy(update={"id": id_}) for id_, data in rows]

    def upcoming(self, today: date, days: int = 14) -> list[Item]:
        end = today + timedelta(days=days)
        return self._rows("done = 0 AND due_date BETWEEN ? AND ?", (today.isoformat(), end.isoformat()))

    def overdue(self, today: date) -> list[Item]:
        return self._rows("done = 0 AND due_date < ?", (today.isoformat(),))

    def subscriptions(self) -> list[Item]:
        kinds = (Kind.trial.value, Kind.renewal.value)
        return self._rows("done = 0 AND kind IN (?, ?)", kinds)

    def mark_done(self, item_id: int) -> bool:
        cur = self.db.execute("UPDATE items SET done = 1 WHERE id = ?", (item_id,))
        self.db.commit()
        return cur.rowcount > 0

    def get(self, item_id: int) -> Optional[Item]:
        rows = self._rows("id = ?", (item_id,))
        return rows[0] if rows else None

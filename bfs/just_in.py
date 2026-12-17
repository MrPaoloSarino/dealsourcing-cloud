"""The "just in" file: new BusinessesForSale listings found between the big sweeps.

bfs/watch_new.py writes docs/data/just_in.json every time it finds something. It is small on purpose: the
big bfs.json is only rewritten by the sweeps, so the two never overwrite each other's work.

    {"meta":    {"checked_utc", "list_read_utc", "hot", "blocked_utc"},
     "fields":  [...],                   same columns as bfs.json
     "rows":    [[...], ...],            listings the last sweep hadn't saved yet, newest first
     "found":   {path: "2026-12-18T04:34+00:00"},   when we first saw it (last FOUND_DAYS days)
     "details": {path: {...}},           what the listing's own page says (format: text_store.py)
     "skip":    {path: "2026-12-18"}}    list entries that are no listing, so they aren't opened again
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

PATH = os.path.join("docs", "data", "just_in.json")
FOUND_DAYS = 3


def stamp(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).isoformat(timespec="minutes")


def recent_found(found: dict[str, str], now: datetime | None = None) -> dict[str, str]:
    """Only the last FOUND_DAYS days; after that the screen shows the date."""
    cut = stamp((now or datetime.now(timezone.utc)) - timedelta(days=FOUND_DAYS))
    return {p: t for p, t in (found or {}).items() if t >= cut}


def load(path: str = PATH) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            blob = json.load(f)
    except (OSError, ValueError):
        blob = {}
    for key in ("meta", "found", "details", "skip"):
        if not isinstance(blob.get(key), dict):
            blob[key] = {}
    blob["rows"] = [dict(zip(blob.get("fields") or [], r)) for r in blob.get("rows") or []]
    return blob


def save(blob: dict, fields: list[str], path: str = PATH) -> None:
    out = {"meta": blob["meta"], "fields": fields,
           "rows": [[r.get(k) for k in fields] for r in blob["rows"]],
           "found": blob["found"], "details": blob["details"], "skip": blob["skip"]}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, separators=(",", ":"), ensure_ascii=False)

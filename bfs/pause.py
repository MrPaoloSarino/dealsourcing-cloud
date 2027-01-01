"""When BusinessesForSale refuses a request, every BusinessesForSale job stays away for PAUSE_HOURS.

The 15-minute watcher notes a refusal in just_in.json (meta.blocked_utc), the sweeps in bfs.json (meta.refused),
and both read both. A server error (HTTP 500) or a missing page is not a refusal: nobody pauses for those. A refused or paused sweep ends quietly. Only when no sweep has got through for ALARM_HOURS does it
fail, which makes GitHub send an email. Nothing here tries to get past a refusal.
"""

from __future__ import annotations

import html as htmllib
import json
import os
import re
from datetime import datetime, timezone

PAUSE_HOURS = 2
ALARM_HOURS = 24
REFUSAL_CODES = (401, 403, 405, 429, 503)
KEEP_HEADERS = ("server", "retry-after", "cf-mitigated", "cf-ray", "x-cache", "content-type", "date")


def is_refusal(status: int, looks_blocked: bool) -> bool:
    return status in REFUSAL_CODES or (status == 200 and looks_blocked)


def note(now: datetime, where: str, status: int | None = None) -> dict:
    return {"utc": now.isoformat(timespec="minutes"), "where": where, **({"status": status} if status else {})}


def hours_since(iso: str | None, now: datetime) -> float:
    try:
        return (now - datetime.fromisoformat(iso)).total_seconds() / 3600
    except (TypeError, ValueError):
        return float("inf")


def paused_since(main_meta: dict, watch_meta: dict, now: datetime) -> str | None:
    """The time of the last refusal, while the pause is still running."""
    last = max(filter(None, ((main_meta.get("refused") or {}).get("utc"), watch_meta.get("blocked_utc"))), default=None)
    return last if hours_since(last, now) < PAUSE_HOURS else None


def quiet_exit(main_meta: dict, now: datetime) -> int:
    """Exit code for a refused or paused sweep: 0, or 1 when no sweep has got through for a day."""
    good = main_meta.get("last_good_utc") or main_meta.get("last_full_crawl_utc")
    if hours_since(good, now) < ALARM_HOURS:
        print(f"Last good sweep: {good}. The next timed run tries again.")
        return 0
    print(f"::error::BusinessesForSale has refused every sweep since {good or 'tracking began'}. New listings may be missing.")
    return 1


def describe(status: int, headers: dict, page: str) -> str:
    """One line for the log: what the refusal looked like."""
    title = re.search(r"<title[^>]*>(.*?)</title>", page or "", re.S | re.I)
    text = " ".join(htmllib.unescape(re.sub(r"<[^>]+>", " ", title.group(1) if title else "")).split())[:120]
    low = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    more = ", ".join(f"{k}: {' '.join(low[k].split())[:80]}" for k in KEEP_HEADERS if low.get(k))
    return f'HTTP {status}, page title "{text or "none"}"' + (f" ({more})" if more else "")


def save_page(out_dir: str, refused: dict) -> None:
    """Keep the page the site showed, so we can see why. It is uploaded with the run's files."""
    if not refused:
        return
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "refused_page.html"), "w", encoding="utf-8") as f:
        f.write(refused.get("page") or "")
    low = {str(k).lower(): str(v) for k, v in (refused.get("headers") or {}).items()}
    with open(os.path.join(out_dir, "refused_page.json"), "w", encoding="utf-8") as f:
        json.dump({"url": refused.get("url"), "status": refused.get("status"), "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   "headers": {k: low[k] for k in KEEP_HEADERS if k in low}}, f, indent=2)

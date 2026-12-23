"""How old a posting really is, in one place.

The dashboard read the date from the board listing and the screened report
read it from the job page. Rippling's listing has no date at all, so opendoor's
Applied Scientist, AI/ML was "date unknown" on one and 231 days old on the
other. The job page wins wherever it gives a date.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from .newgrad import MAX_LISTED_DAYS


def _days(when, now: datetime) -> Optional[float]:
    if isinstance(when, str):
        try:
            when = datetime.fromisoformat(when)
        except ValueError:
            return None
    return (now - when).total_seconds() / 86400 if when else None


def posted_days(row: dict, body, now: datetime) -> Optional[float]:
    """Days since the company's own date, or None when it gives none."""
    real = _days(getattr(body, "posted_at", None), now)
    return real if real is not None else _days(row.get("updated_at"), now)


def listed_days(row: dict, now: datetime) -> Optional[float]:
    return _days(row.get("first_listed"), now)


def too_old(row: dict, body, now: datetime, limit: Optional[float]) -> bool:
    """Past the limit. A role from a GitHub list is held to that list's 90
    days instead, from the day it was first listed."""
    listed = listed_days(row, now)
    if listed is not None:
        return listed > MAX_LISTED_DAYS
    days = posted_days(row, body, now)
    return bool(limit) and days is not None and days > limit

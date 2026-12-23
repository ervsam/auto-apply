"""Jobs he has to open himself, because nothing here can read the company.

Two sources: LinkedIn and Indeed alert mail, using only what the mail says,
and the GitHub new-grad lists. Neither LinkedIn nor Indeed is ever opened.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Iterable, List

from .normalize import norm_company, norm_title

# Alerts are about jobs posted that day, so they get the normal limit. A list
# entry keeps the lists' own 90 days.
ALERT_DAYS = 30
LIST_DAYS = 90


def _path(data_dir: Path) -> Path:
    return Path(data_dir) / "by-hand.json"


def _key(row: dict) -> tuple:
    return norm_company(row.get("company", "")), norm_title(row.get("title", ""))


def load(data_dir: Path) -> List[dict]:
    try:
        data = json.loads(_path(data_dir).read_text())
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else []


def current(rows: Iterable[dict], today: date, tracker_rows=()) -> List[dict]:
    """Newest first, without the old ones and the ones in his tracker."""
    applied = {(norm_company(r.company), norm_title(r.position))
               for r in tracker_rows}
    out = {}
    for row in rows:
        days = LIST_DAYS if row.get("listed") else ALERT_DAYS
        if (row.get("date") or "") < (today - timedelta(days=days)).isoformat():
            continue
        if _key(row) not in applied:
            out.setdefault(_key(row), row)      # the first date seen is kept
    return sorted(out.values(), key=lambda r: r["date"], reverse=True)


def add(data_dir: Path, rows: Iterable[dict], today: date,
        lists_read: Iterable[str] = ()) -> List[dict]:
    """Merge new rows in. A GitHub list that was read replaces its own rows,
    so a job that closed, or that can now be read, does not stay for 90 days."""
    read = set(lists_read)
    kept = current([r for r in load(data_dir)
                    if not (r.get("listed") and r.get("source") in read)]
                   + list(rows), today)
    _path(data_dir).write_text(json.dumps(kept, indent=1, ensure_ascii=False) + "\n")
    return kept


def from_leads(leads, boards, title_filter, location_filter, today: date) -> List[dict]:
    """The alert jobs at companies no registered board covers."""
    from .alerts import candidate_tokens
    from .queue import LEVEL_SENIOR, level_from_title
    readable = {b.token.lower() for b in boards if b.enabled}
    names = {norm_company(b.display_name) for b in boards
             if b.enabled and b.display_name}
    out = []
    for lead in leads:
        company = (lead.company or "").strip()
        # LinkedIn's "recommendations" mail slips a line, which puts a job
        # title or markup where the company goes: "Software Engineer | LLM
        # jobs" in the 15 Dec log.
        if not company or "<" in company or title_filter.keep(company):
            continue
        if (norm_company(company) in names
                or any(t in readable for t in candidate_tokens(company))):
            continue
        if (not title_filter.keep(lead.title)
                or level_from_title(lead.title) == LEVEL_SENIOR
                or not location_filter.keep(lead.location)):
            continue
        out.append({"company": company, "title": lead.title, "link": lead.url,
                    "location": lead.location,
                    "date": lead.date or today.isoformat(),
                    "source": f"{lead.source} alert"})
    return out

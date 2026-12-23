"""Which Workday companies to read today, and what happened when we tried.

Workday limits by IP across every company it hosts. In the 13 daily logs from
9 to 21 Dec 2026, between 8 and 16 of about 18 companies were refused on the
first pass, and the end-of-run retries won back few of them (0 of 14 on
15 Dec). Asking everyone every day, then asking again, is what a limit exists
to stop. So each run reads a few companies, and a refusal ends the asking. A
refused company gets one more try that afternoon, hours later. The order is
whoever has gone longest without being read. On 22 Dec the first five asked were refused and
the next three were not, so a refusal is about the moment, not the company.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List

# 24 companies are registered, so 8 a day reads each about every third day.
PER_RUN = 8

# Companies refused last time get at most this many of the slots. On 15 Dec
# 14 were refused at once: with every slot open to them, 14 permanently
# refused companies would keep the other ten from ever being read.
REFUSED_FIRST = 4

READ, CUT, REFUSED, WAITING, FAILED = (
    "read", "cut short", "refused", "waiting", "failed")


class State:
    """data/workday-state.json: token -> {last_read, refused_on, retried_on}."""

    def __init__(self, path: Path):
        self.path = Path(path)
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            data = {}
        self.data: Dict[str, dict] = data if isinstance(data, dict) else {}

    def plan(self, tokens: List[str], today: str, limit: int = PER_RUN,
             useful: Dict[str, int] | None = None) -> List[str]:
        """The companies to try today, in order.

        Longest since a successful read goes first, so a refused company
        rises on its own and no list of favourites has to be kept. Ties go to
        whichever has given him more roles (`useful`, from `roles_given`).
        """
        def got(t, k):
            return (self.data.get(t) or {}).get(k) or ""

        def order(t):
            return got(t, "last_read"), -(useful or {}).get(t, 0), t
        open_ = sorted((t for t in tokens if got(t, "refused_on") != today
                        and got(t, "last_read") != today), key=order)
        # refused_on is cleared by a read, so this is "refused last time".
        refused = [t for t in open_ if got(t, "refused_on")]
        capped = set(refused[REFUSED_FIRST:])
        plan = [t for t in open_ if t not in capped]
        return (plan + refused[REFUSED_FIRST:])[:limit]

    def to_retry(self, today: str) -> List[str]:
        """Refused today and not yet given their one afternoon try."""
        return sorted(t for t, row in self.data.items()
                      if row.get("refused_on") == today
                      and row.get("retried_on") != today)[:PER_RUN]

    def start_retry(self, tokens: List[str], today: str) -> None:
        for t in tokens:
            self.data[t].pop("refused_on", None)
            self.data[t]["retried_on"] = today

    def note(self, token: str, status: str, today: str) -> None:
        row = self.data.setdefault(token, {})
        if status == REFUSED:
            row["refused_on"] = today
        elif status in (READ, CUT):
            row["last_read"] = today
            row.pop("refused_on", None)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=1, sort_keys=True) + "\n")


def roles_given(data_dir: Path, out_dir: Path, today: str,
                days: int = 30) -> Dict[str, int]:
    """How many roles each Workday company has put on his dashboard lately."""
    from datetime import date, timedelta
    from .cli import role_slug
    since = (date.fromisoformat(today) - timedelta(days=days)).isoformat()
    seen = set()
    for path in Path(data_dir).glob("shortlist-*.json"):
        if path.stem[len("shortlist-"):] < since:
            continue
        try:
            rows = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        for r in rows:
            if r.get("source") == "workday" and (
                    Path(out_dir) / role_slug(r.get("company", ""),
                                              r.get("title", ""))).exists():
                seen.add((r["org"], r.get("url")))
    out: Dict[str, int] = {}
    for org, _ in seen:
        out[org] = out.get(org, 0) + 1
    return out


def report_lines(report: List[dict]) -> List[str]:
    """One line per outcome, for the log and the shortlist report."""
    out = []
    for status in (READ, CUT, REFUSED, FAILED, WAITING):
        rows = [r for r in report if r["status"] == status]
        if rows:
            out.append(f"{status} ({len(rows)}): " + ", ".join(
                r["token"] + (f" ({r['detail']})" if r.get("detail") else "")
                for r in rows))
    return out

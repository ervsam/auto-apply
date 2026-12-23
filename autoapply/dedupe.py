"""Dedupe fetched postings against the tracker.

Tiers, tightest first:

  url            same posting, tracking params aside        -> suppress
  id_in_url      board id appears in a tracked URL          -> suppress
  company_title  same company and title, applied recently   -> suppress
  company_title  same company and title, but applied long   -> review
                 ago (STALE_AFTER_DAYS)
  fuzzy_title    same company, near-identical title         -> review

Why the staleness split: the tracker held two roles that were re-opened months
later under new posting ids. A flat company+title rule would have hidden both.
An exact URL or id match is still suppressed at any age, because that is the
same posting.

Only the first three suppress. The looser tiers flag, because a false
suppression is unrecoverable: he never sees it, so he can never correct it.
This is the guard against screening a role that was already handled.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Dict, List, Optional, Tuple

from .models import Posting, Suppression, TrackerRow
from .normalize import norm_company, norm_title, norm_url, url_identifies_posting

FUZZY_THRESHOLD = 0.88
STALE_AFTER_DAYS = 60.0

SUPPRESSING_TIERS = ("url", "id_in_url", "company_title")


@dataclass
class DedupeResult:
    kept: List[Posting] = field(default_factory=list)
    suppressed: List[Suppression] = field(default_factory=list)
    review: List[Suppression] = field(default_factory=list)

    @property
    def counts(self) -> Dict[str, int]:
        by_tier: Dict[str, int] = {}
        for s in self.suppressed:
            by_tier[s.tier] = by_tier.get(s.tier, 0) + 1
        return by_tier


class TrackerIndex:
    def __init__(self, rows: List[TrackerRow], closed_only: bool = True):
        self.rows = [r for r in rows if r.is_closed] if closed_only else list(rows)
        self.by_url: Dict[str, TrackerRow] = {}
        self.by_company_title: Dict[Tuple[str, str], TrackerRow] = {}
        self.by_company: Dict[str, List[TrackerRow]] = {}
        for r in self.rows:
            u = norm_url(r.url)
            # Generic careers pages are not identifiers: his tracker has two
            # different Delta roles behind one 'deltacontrols.com/careers/' URL.
            if u and url_identifies_posting(r.url):
                self.by_url.setdefault(u, r)
            c, t = norm_company(r.company), norm_title(r.position)
            if c and t:
                # Keep the most recent row for a company+title pair, so the
                # staleness test asks about the latest application, not the first.
                prev = self.by_company_title.get((c, t))
                if prev is None or _newer(r, prev):
                    self.by_company_title[(c, t)] = r
            if c:
                self.by_company.setdefault(c, []).append(r)

    def match(self, p: Posting, now: datetime) -> Tuple[str, Optional[TrackerRow], str]:
        """Return (tier, row, detail). tier == '' means no match."""
        pu = norm_url(p.url) if url_identifies_posting(p.url) else ""
        if pu and pu in self.by_url:
            return "url", self.by_url[pu], pu

        # The tracker has no external-id column, but board ids live in its URLs.
        if p.external_id and len(p.external_id) >= 6:
            for u, row in self.by_url.items():
                if p.external_id in u:
                    return "id_in_url", row, f"id {p.external_id}"

        pc, pt = norm_company(p.company), norm_title(p.title)
        row = self.by_company_title.get((pc, pt)) if pc and pt else None
        if row is not None:
            age = row.days_since_applied(now)
            if age is not None and age > STALE_AFTER_DAYS:
                return ("company_title_stale", row,
                        f"last applied {int(age)} days ago — may be a re-posting")
            age_txt = f"{int(age)} days ago" if age is not None else "no date"
            return "company_title", row, f"{row.status.lower()}, {age_txt}"

        best_row, best_score = None, 0.0
        for cand in self.by_company.get(pc, []):
            score = SequenceMatcher(None, pt, norm_title(cand.position)).ratio()
            if score > best_score:
                best_row, best_score = cand, score
        if best_row is not None and best_score >= FUZZY_THRESHOLD:
            return "fuzzy_title", best_row, f"{best_score:.2f} vs '{best_row.position}'"

        return "", None, ""


def _newer(a: TrackerRow, b: TrackerRow) -> bool:
    da, db = a.applied_date, b.applied_date
    if da is None:
        return False
    if db is None:
        return True
    return da > db


def dedupe(postings: List[Posting], tracker_rows: List[TrackerRow],
           now: Optional[datetime] = None) -> DedupeResult:
    now = now or datetime.now(timezone.utc)
    index = TrackerIndex(tracker_rows)
    result = DedupeResult()
    seen_this_run: Dict[tuple, Posting] = {}

    for p in postings:
        # Within-run duplicates: the same role listed on two boards. The title
        # is part of the key so two roles sharing a generic careers URL survive.
        run_key = (norm_url(p.url), norm_company(p.company), norm_title(p.title))
        if run_key in seen_this_run:
            result.suppressed.append(
                Suppression(p, "duplicate_in_run", None,
                            f"also from {seen_this_run[run_key].org}")
            )
            continue

        tier, row, detail = index.match(p, now)
        if tier in SUPPRESSING_TIERS:
            result.suppressed.append(Suppression(p, tier, row, detail))
            continue
        if tier in ("company_title_stale", "fuzzy_title"):
            result.review.append(Suppression(p, tier, row, detail))

        seen_this_run[run_key] = p
        result.kept.append(p)

    return result

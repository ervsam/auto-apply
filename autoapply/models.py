"""The one shape every board gets normalised into."""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Optional


@dataclass
class Posting:
    """A single job posting, normalised across boards.

    `external_id` is the board's own id, unique only within a source+org.
    `updated_at` is the posting's own recency signal and the ranking input;
    None means the board did not give one.
    """

    source: str                      # "greenhouse" | "ashby" | "indeed"
    org: str                         # board token / org slug the posting came from
    company: str
    title: str
    url: str
    external_id: str
    location: str = ""
    updated_at: Optional[datetime] = None
    department: str = ""
    # True when updated_at is a floor, not the real date. Workday reports
    # "Posted 30+ Days Ago", so anything older than a month is indistinguishable.
    updated_at_is_floor: bool = False
    # Set for a role that came from a GitHub new-grad list rather than a board.
    # first_listed is when the list added it, which can be earlier than the
    # date on the company's own page, because employers repost.
    via: str = ""
    first_listed: Optional[datetime] = None
    raw: dict = field(default_factory=dict, repr=False)

    @property
    def key(self) -> str:
        return f"{self.source}:{self.org}:{self.external_id}"

    def age_days(self, now: Optional[datetime] = None) -> Optional[float]:
        if self.updated_at is None:
            return None
        now = now or datetime.now(timezone.utc)
        return (now - self.updated_at).total_seconds() / 86400.0

    DETAIL_KEYS = ("externalPath", "_host", "_site")

    def to_dict(self) -> dict:
        d = asdict(self)
        raw = d.pop("raw", None) or {}
        d["updated_at"] = self.updated_at.isoformat() if self.updated_at else None
        d["first_listed"] = (self.first_listed.isoformat()
                             if self.first_listed else None)
        # Everything else in `raw` is re-fetchable; these three are not, because
        # host and site come from the board config rather than the payload.
        detail = {k: raw[k] for k in self.DETAIL_KEYS if raw.get(k)}
        if detail:
            d["detail"] = detail
        return d


@dataclass
class TrackerRow:
    """One row of the `jobs` sheet — the system of record for what he has seen."""

    status: str
    company: str
    position: str
    url: str
    applied_on: str = ""
    location: str = ""
    notes: str = ""
    row_number: int = 0

    @property
    def applied_date(self) -> Optional[datetime]:
        """The sheet writes dates as '25-Mar-26'. Returns None if unparseable."""
        raw = (self.applied_on or "").strip()
        if not raw:
            return None
        for fmt in ("%d-%b-%y", "%d-%b-%Y", "%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y"):
            try:
                return datetime.strptime(raw, fmt).replace(tzinfo=timezone.utc)
            except ValueError:
                continue
        return None

    def days_since_applied(self, now: Optional[datetime] = None) -> Optional[float]:
        d = self.applied_date
        if d is None:
            return None
        return ((now or datetime.now(timezone.utc)) - d).total_seconds() / 86400.0

    @property
    def is_closed(self) -> bool:
        """Outcomes that mean 'do not show me this again'."""
        return self.status.strip().lower() in {
            "applied", "rejected", "interviewing", "interviewed",
            "offer", "accepted", "declined", "withdrawn", "ghosted",
        }


@dataclass
class Suppression:
    """Why a fetched posting was dropped. Kept so every drop is auditable."""

    posting: Posting
    tier: str                        # which match rule fired
    tracker_row: Optional[TrackerRow] = None
    detail: str = ""

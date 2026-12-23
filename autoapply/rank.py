"""Ranking.

Recency is the primary input, per the standing rule of 26 Nov 2026: a posting
updated today beats one from three weeks ago. Role proximity is the tiebreaker
within the same day — it is NOT a fit score, and it does not screen anything
out. Screening is phase 2.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional

from .models import Posting

# Earlier == closer to the roles he is actually targeting.
ROLE_TIERS: list[tuple[int, tuple[str, ...]]] = [
    (0, ("machine learning engineer", "ml engineer", "mle")),
    (1, ("applied scientist", "research engineer", "ai engineer", "deep learning")),
    (2, ("ml platform", "mlops", "machine learning", "llm", "genai", "generative ai")),
    (3, ("data scientist", "data science", "nlp", "computer vision")),
    (4, ("data engineer", "platform engineer", "backend engineer",
         "software engineer", "software developer", "backend developer",
         "full stack", "fullstack", "algorithms")),
]
UNTIERED = 9


def role_tier(title: str) -> int:
    t = (title or "").lower()
    for tier, needles in ROLE_TIERS:
        if any(n in t for n in needles):
            return tier
    return UNTIERED


def rank(postings: List[Posting],
         now: Optional[datetime] = None,
         max_age_days: Optional[float] = None) -> List[Posting]:
    now = now or datetime.now(timezone.utc)

    if max_age_days is not None:
        postings = [
            p for p in postings
            if p.age_days(now) is None or p.age_days(now) <= max_age_days
        ]

    def sort_key(p: Posting):
        age = p.age_days(now)
        # Undated postings sort after dated ones rather than to the top.
        undated = 1 if age is None else 0
        return (undated, round(age or 0.0, 0), role_tier(p.title), p.company.lower())

    return sorted(postings, key=sort_key)

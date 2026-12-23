"""What he says about a role after reading it, kept where the pipeline can see it.

The dashboard could already mark a role applied, but only in the browser's own
storage: invisible to every command here, and gone with the profile. And there
was nowhere at all to say *why* a role was a bad find — the judgment that
would actually improve the screener, written at the one moment he knows it,
with the posting in front of him.

So both live in `data/feedback.json`, keyed by the role's folder name:

    {
      "clio-senior-machine-learning-engineer": {
        "applied": true,
        "comment": "ML title, but the work is dashboards",
        "updated": "2026-12-05T18:03:11+00:00"
      }
    }

A comment is his own words about a posting, which makes it the only labelled
data in this repo that was not reconstructed after the fact. The gates were
calibrated against what he applied to; this records what he thought and why,
which is the thing the eval set never had.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional


@dataclass
class Note:
    applied: bool = False
    comment: str = ""
    updated: str = ""

    @property
    def empty(self) -> bool:
        return not self.applied and not self.comment.strip()


class Feedback:
    """The store. Reads tolerate anything; writes keep what they did not touch."""

    def __init__(self, path: Path):
        self.path = path
        self.notes: Dict[str, Note] = {}
        self.load()

    def load(self) -> "Feedback":
        self.notes = {}
        if not self.path.exists():
            return self
        try:
            raw = json.loads(self.path.read_text())
        except (OSError, ValueError):
            # A corrupt file is not a reason to lose the run. It is reported
            # by the caller and overwritten on the next successful save.
            return self
        if isinstance(raw, dict):
            for key, value in raw.items():
                if isinstance(value, dict):
                    self.notes[str(key)] = Note(
                        applied=bool(value.get("applied")),
                        comment=str(value.get("comment") or ""),
                        updated=str(value.get("updated") or ""))
        return self

    def get(self, key: str) -> Note:
        return self.notes.get(key, Note())

    def set(self, key: str, applied: Optional[bool] = None,
            comment: Optional[str] = None,
            now: Optional[datetime] = None) -> Note:
        """Update one role. Fields left as None keep their current value.

        Partial updates matter: the page sends a comment without resending
        the applied flag, and a checkbox without resending the comment.
        """
        note = Note(**asdict(self.get(key)))
        if applied is not None:
            note.applied = bool(applied)
        if comment is not None:
            note.comment = str(comment)[:4000]
        note.updated = (now or datetime.now(timezone.utc)).isoformat(
            timespec="seconds")
        self.notes[key] = note
        return note

    def save(self) -> Path:
        """Drop empty notes rather than writing a file of false and "" ."""
        keep = {k: asdict(v) for k, v in sorted(self.notes.items())
                if not v.empty}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(keep, indent=1) + "\n")
        return self.path

    def applied(self) -> list:
        return sorted(k for k, v in self.notes.items() if v.applied)

    def comments(self) -> list:
        """Every comment, newest first — what to read before changing a rule."""
        rows = [(v.updated, k, v.comment) for k, v in self.notes.items()
                if v.comment.strip()]
        return [(k, c, u) for u, k, c in sorted(rows, reverse=True)]

    def merge(self, updates: dict, now: Optional[datetime] = None) -> int:
        """Apply a batch from the page. Returns how many roles changed."""
        changed = 0
        for key, value in (updates or {}).items():
            if not isinstance(value, dict):
                continue
            before = asdict(self.get(key))
            self.set(key,
                     applied=value.get("applied"),
                     comment=value.get("comment"),
                     now=now)
            after = asdict(self.get(key))
            before.pop("updated"), after.pop("updated")
            changed += before != after
        return changed

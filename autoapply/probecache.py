"""Remembering which names have already been probed and found to be nothing.

The 2 Dec run probed 40 company names: up to three candidate tokens each,
five ATS shapes per token, so about 500 HTTP requests. Thirty of those names
resolved to no board at all. Run weekly with any overlap in the mail window
and the same thirty failures are paid for again every week, forever.

A miss is not permanent -- a company can move onto Greenhouse next month --
so it expires rather than being remembered for good.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, Iterable, Set

# Long enough that a weekly run never repeats itself, short enough that a
# company that switches ATS is picked up within the quarter.
MISS_TTL_DAYS = 60


def _path(data_dir: Path) -> Path:
    return Path(data_dir) / "probe-misses.json"


def load(data_dir: Path) -> Dict[str, str]:
    p = _path(data_dir)
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text())
    except (ValueError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def recent(data_dir: Path, ttl_days: int = MISS_TTL_DAYS,
           today: date | None = None) -> Set[str]:
    """Tokens probed within the TTL and found unreachable."""
    now = today or date.today()
    cutoff = now - timedelta(days=ttl_days)
    out = set()
    for token, when in load(data_dir).items():
        try:
            seen = datetime.fromisoformat(str(when)).date()
        except ValueError:
            continue
        if seen >= cutoff:
            out.add(token)
    return out


def record(data_dir: Path, tokens: Iterable[str],
           today: date | None = None) -> int:
    """Note these tokens as probed and empty. Returns how many were stored."""
    tokens = [t for t in tokens if t]
    if not tokens:
        return 0
    data = load(data_dir)
    stamp = (today or date.today()).isoformat()
    for token in tokens:
        data[token] = stamp
    # Drop entries old enough that they will be re-probed anyway, so the
    # file does not grow without limit.
    keep = recent(data_dir, MISS_TTL_DAYS * 2, today) | set(tokens)
    data = {k: v for k, v in data.items() if k in keep}
    p = _path(data_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    return len(tokens)

"""What a run cost, in tokens.

The pipeline makes model calls from four places -- the judge, the coverage
pass, the resume plan and the letter drafter -- and until now nothing recorded
any of them. "What did this week cost" was unanswerable, which also made every
decision about *where* to spend a guess: whether to judge every posting rather
than only the ones being tailored, whether to move the letter drafter to a
stronger model, whether a daily unattended run is affordable at all.

Every call already goes through one function, `judge.chat_json`, so one hook
covers the lot. Each call appends a line to `data/costs.jsonl`:

    {"at": "2026-12-08T19:04:11Z", "command": "tailor",
     "label": "affirm-software-engineer-i-backend",
     "model": "gpt-6.1-terra", "in": 8421, "out": 713}

**Tokens are measured; money is not.** Prices change and are not in the
response, so dollars are only reported when `config/boards.json` carries a
`model_prices` block:

    "model_prices": {"gpt-6-luna": {"input_per_m": 0.15, "output_per_m": 0.60}}

With no prices configured the report is in tokens, which is the honest unit --
a made-up rate would turn a measurement back into a guess.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional

LEDGER = Path(__file__).resolve().parent.parent / "data" / "costs.jsonl"

_command = ""
_label = ""


def set_command(name: str) -> None:
    """Which subcommand is running. Set once, by `main`."""
    global _command
    _command = (name or "").strip()


def set_label(label: str = "") -> None:
    """What the calls are for -- a role folder, usually. Cleared between roles."""
    global _label
    _label = (label or "").strip()


def _tokens(usage) -> tuple:
    """(input, output) from whatever the SDK handed back, or (0, 0).

    Field names differ between providers -- prompt_tokens/completion_tokens
    against input_tokens/output_tokens -- and a fake response in a test has
    neither. Nothing here may raise: a ledger is not worth a failed run.
    """
    if usage is None:
        return 0, 0
    get = (usage.get if isinstance(usage, dict)
           else lambda k, d=0: getattr(usage, k, d))
    try:
        got_in = int(get("prompt_tokens", 0) or get("input_tokens", 0) or 0)
        got_out = int(get("completion_tokens", 0) or get("output_tokens", 0) or 0)
    except (TypeError, ValueError):
        return 0, 0
    return got_in, got_out


def record(model: str, usage, path: Optional[Path] = None,
           now: Optional[datetime] = None) -> bool:
    """Append one call. Returns whether anything was written."""
    got_in, got_out = _tokens(usage)
    if not got_in and not got_out:
        return False                      # nothing measured, nothing to say
    line = {
        "at": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
        "command": _command, "label": _label, "model": model,
        "in": got_in, "out": got_out,
    }
    target = Path(path or LEDGER)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a") as f:
            f.write(json.dumps(line) + "\n")
    except OSError:
        return False
    return True


def load(path: Optional[Path] = None, since: str = "") -> List[dict]:
    """Every recorded call, oldest first. A broken line is skipped, not fatal."""
    target = Path(path or LEDGER)
    if not target.exists():
        return []
    out = []
    for raw in target.read_text().splitlines():
        raw = raw.strip()
        if not raw:
            continue
        try:
            row = json.loads(raw)
        except ValueError:
            continue
        if isinstance(row, dict) and str(row.get("at", "")) >= since:
            out.append(row)
    return out


def prices(path: Optional[Path] = None) -> Dict[str, dict]:
    from .boards import CONFIG_PATH

    try:
        data = json.loads(Path(path or CONFIG_PATH).read_text())
    except (OSError, ValueError):
        return {}
    got = data.get("model_prices")
    return got if isinstance(got, dict) else {}


def dollars(row: dict, table: Dict[str, dict]) -> Optional[float]:
    """What one call cost, or None when that model has no price configured."""
    rate = table.get(row.get("model", ""))
    if not isinstance(rate, dict):
        return None
    try:
        return (int(row.get("in", 0)) * float(rate.get("input_per_m", 0))
                + int(row.get("out", 0)) * float(rate.get("output_per_m", 0))
                ) / 1_000_000
    except (TypeError, ValueError):
        return None


def by(rows: Iterable[dict], key: str) -> Dict[str, dict]:
    """Totals grouped by one field: calls, input, output."""
    out: Dict[str, dict] = defaultdict(
        lambda: {"calls": 0, "in": 0, "out": 0})
    for row in rows:
        at = out[str(row.get(key) or "?")]
        at["calls"] += 1
        at["in"] += int(row.get("in", 0) or 0)
        at["out"] += int(row.get("out", 0) or 0)
    return dict(out)


def total(rows: Iterable[dict], table: Optional[Dict[str, dict]] = None
          ) -> dict:
    """Calls, tokens, and dollars where every model involved has a price."""
    rows = list(rows)
    table = table if table is not None else prices()
    priced = [dollars(r, table) for r in rows]
    return {
        "calls": len(rows),
        "in": sum(int(r.get("in", 0) or 0) for r in rows),
        "out": sum(int(r.get("out", 0) or 0) for r in rows),
        "usd": sum(p for p in priced if p is not None) if rows else 0.0,
        "unpriced": sum(1 for p in priced if p is None),
    }

def per_role(path: Optional[Path] = None) -> tuple:
    """Median tokens one tailored role has actually cost: (in, out, roles).

    Measured rather than guessed: every tailor call is logged with the role's
    slug as its label, so the history already says what a role costs. On
    2026-12-21, over 24 roles with 145 calls between them, the median role was
    18,871 in and 4,410 out across 4 or 5 calls. Returns (0, 0, 0) when there
    is nothing logged yet, and the caller says so rather than printing a zero.
    """
    import statistics
    rows = [r for r in load(path) if r.get("command") == "tailor"
            and r.get("label")]
    if not rows:
        return (0, 0, 0)
    by: Dict[str, List[int]] = {}
    for r in rows:
        cell = by.setdefault(r["label"], [0, 0])
        cell[0] += int(r.get("in") or 0)
        cell[1] += int(r.get("out") or 0)
    return (int(statistics.median(v[0] for v in by.values())),
            int(statistics.median(v[1] for v in by.values())),
            len(by))

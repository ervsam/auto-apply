"""Which rules blocked Canadian, non-senior roles, and what a change would do.

    python -m autoapply check blocked            the last 14 days
    python -m autoapply check blocked --since 2026-12-01
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import List

from . import gates


def _text_that_fired(gate: str, evidence: str, body: str) -> str:
    """The line of the posting a block came from, as the gate saw it."""
    low = body.lower()
    if gate == "never_claim":
        return gates._clause_containing(gates.required_section(low), evidence).strip()
    at = low.find(evidence.lower())
    if at < 0:
        return evidence
    start = low.rfind("\n", 0, at) + 1
    end = low.find("\n", at)
    return low[start:end if end != -1 else len(low)].strip()


def blocked(data_dir: Path, since: str) -> List[dict]:
    """Every blocked role, once, with the rule, the text and each proposal."""
    from .boards import load_config
    from .cli import posting_from_row
    from .describe import Cache
    from .queue import LEVEL_SENIOR, level_from_title
    from .boards import load_do_not_check
    from .normalize import norm_company
    places, skip = load_config()[2], load_do_not_check()
    cache = Cache(data_dir / "descriptions")
    rows = {}
    for path in sorted(data_dir.glob("shortlist-*.json")):
        if path.stem[len("shortlist-"):] >= since:
            for row in json.loads(path.read_text()):
                rows[row["url"]] = row
    out, live = [], set(gates.APPROVED)
    try:
        for row in rows.values():
            posting = posting_from_row(row)
            if (level_from_title(posting.title) == LEVEL_SENIOR
                    or re.search(r"\b(director|manager|vp|head of)\b", posting.title, re.I)
                    or not places.is_canada(posting.location)):
                continue
            body = cache.get(posting)
            if body is None or not body.ok:
                continue
            if norm_company(posting.company) in skip:
                continue
            gates.APPROVED = live
            result = gates.screen(posting, body.text)
            if result.decision != "block":
                continue
            entry = {"company": posting.company, "title": posting.title,
                     "url": posting.url, "location": posting.location,
                     "rules": [(g.gate, g.evidence,
                                _text_that_fired(g.gate, g.evidence, body.text)[:300])
                               for g in result.blocks], "opened_by": []}
            for name in gates.RULE_PROPOSALS:
                gates.APPROVED = live | {name}
                if gates.screen(posting, body.text).decision != "block":
                    entry["opened_by"].append(name)
            gates.APPROVED = live | set(gates.RULE_PROPOSALS)
            entry["opens"] = gates.screen(posting, body.text).decision != "block"
            out.append(entry)
    finally:
        gates.APPROVED = live
    return out


def render(found: List[dict], since: str) -> str:
    out = [f"# Blocked roles since {since}", "",
           f"{len(found)} non-senior Canadian roles. {sum(e['opens'] for e in found)} "
           f"would open with every proposal on.", ""]
    for e in sorted(found, key=lambda e: (not e["opens"], e["rules"][0][0],
                                        e["company"].lower())):
        out.append(f"### {e['company']} — [{e['title']}]({e['url']})")
        for gate, evidence, text in e["rules"]:
            out.append(f"- `{gate}` on \"{evidence}\": {text}")
        if e["opens"]:
            out.append(f"- **would open** with: {', '.join(e['opened_by']) or 'several together'}")
        out.append("")
    return "\n".join(out)

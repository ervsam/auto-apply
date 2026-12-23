"""Output.

Markdown for reading, JSON for the next phase, CSV of suppressions for audit.
Every named role carries its apply link — standing rule of 26 Nov 2026.
"""

from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Tuple

from .dedupe import DedupeResult
from .models import Posting
from .rank import role_tier


def _age_label(p: Posting, now: datetime) -> str:
    age = p.age_days(now)
    if age is None:
        return "undated"
    if age < 1:
        return "today"
    if age < 2:
        return "1 day"
    return f"{int(age)}+ days" if p.updated_at_is_floor else f"{int(age)} days"


def write_markdown(path: Path, ranked: List[Posting], result: DedupeResult,
                   errors: List[Tuple[str, str]], now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    lines = [
        f"# Shortlist — {now.date().isoformat()}",
        "",
        f"{len(ranked)} new postings · {len(result.suppressed)} suppressed "
        f"· {len(result.review)} to review",
        "",
    ]

    lines.append("## New")
    lines.append("")
    if not ranked:
        lines.append("_Nothing new._")
    for p in ranked:
        loc = f" · {p.location}" if p.location else ""
        lines.append(f"- **{p.company}** — [{p.title}]({p.url})")
        lines.append(f"  {_age_label(p, now)}{loc} · tier {role_tier(p.title)} · {p.source}")
    lines.append("")

    if result.review:
        lines += ["## Near-matches to check", "",
                  "_Same company, similar title to something already in the tracker. "
                  "Kept, not suppressed — confirm these are genuinely different roles._", ""]
        for s in result.review:
            lines.append(f"- **{s.posting.company}** — [{s.posting.title}]({s.posting.url})")
            lines.append(f"  tracker row {s.tracker_row.row_number}: "
                         f"\"{s.tracker_row.position}\" ({s.tracker_row.status}) · {s.detail}")
        lines.append("")

    if result.counts:
        lines += ["## Suppressed", ""]
        for tier, n in sorted(result.counts.items(), key=lambda kv: -kv[1]):
            lines.append(f"- {tier}: {n}")
        lines += ["", "_Full list in `suppressed.csv`._", ""]

    if errors:
        lines += ["## Board errors", ""]
        for token, msg in errors:
            lines.append(f"- `{token}` — {msg}")
        lines.append("")

    path.write_text("\n".join(lines))


def write_json(path: Path, ranked: List[Posting]) -> None:
    path.write_text(json.dumps([p.to_dict() for p in ranked], indent=2))


def write_suppressed_csv(path: Path, result: DedupeResult) -> None:
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["tier", "company", "title", "url", "source",
                    "tracker_row", "tracker_position", "tracker_status", "detail"])
        for s in result.suppressed + result.review:
            row = s.tracker_row
            w.writerow([
                s.tier, s.posting.company, s.posting.title, s.posting.url, s.posting.source,
                row.row_number if row else "", row.position if row else "",
                row.status if row else "", s.detail,
            ])


def write_judged(path: Path, screened, judgments: dict, no_body) -> None:
    """The screening report once the model has read the survivors.

    Ordered by the model's verdict, then by his role tiers, then by recency.
    Every entry carries the model's reasoning so a verdict can be argued with.
    """
    from .rank import role_tier

    now = datetime.now(timezone.utc)
    judged = [r for r in screened if judgments.get(r.posting.key)]
    blocked = [r for r in screened if r.decision == "block"]

    def bucket(name):
        rows = [r for r in judged if judgments[r.posting.key].verdict == name]
        return sorted(rows, key=lambda x: (role_tier(x.posting.title),
                                           x.posting.age_days(now) or 999))

    apply_ = bucket("apply")
    longshot, skip = bucket("long_shot"), bucket("skip")
    lines = [f"# Screened and judged — {now.date().isoformat()}", "",
             f"{len(apply_)} apply · {len(longshot)} long shot · {len(skip)} "
             f"skip · {len(blocked)} blocked by a rule before the model saw "
             f"them", ""]

    def render(rows, heading, blurb):
        lines.extend([f"## {heading}", ""])
        if blurb:
            lines.extend([f"_{blurb}_", ""])
        if not rows:
            lines.append("_None._")
            lines.append("")
            return
        for r in rows:
            p, j = r.posting, judgments[r.posting.key]
            loc = f" · {p.location}" if p.location else ""
            lines.append(f"### {p.company} — [{p.title}]({p.url})")
            lines.append(f"{_age_label(p, now)}{loc} · {p.source} · "
                         f"direction: {j.direction} · chance: {j.real_chance}")
            lines.append("")
            lines.append(f"Does first: {j.first_responsibility}")
            lines.append("")
            lines.append(j.reasoning)
            if j.gaps:
                lines.append("")
                lines.append("Gaps: " + "; ".join(j.gaps))
            notes = []
            if j.platform_trap:
                notes.append("flagged as an ML title doing platform work")
            if j.location_risk:
                notes.append("never names Canada — verify eligibility first")
            if not j.paper_match:
                notes.append("something in the posting formally disqualifies him")
            if r.strikes:
                notes.append("rule strikes: " + ", ".join(
                    f"{g.gate}({g.evidence})" for g in r.strikes))
            if notes:
                lines.append("")
                for nn in notes:
                    lines.append(f"- {nn}")
            lines.append("")

    render(apply_, "Apply", "The model's read is that these are worth the hour.")
    render(longshot, "Long shot",
           "Nothing formally disqualifies him, but the odds are poor. Worth it "
           "on a thin day, not instead of a better fit.")
    render(skip, "Skip", "Judged not worth the hour. Scan the reasoning; a wrong "
                         "skip here is cheap to catch and expensive to miss.")

    errs = {k: v for k, v in judgments.items() if not v.ok}
    if errs:
        lines.extend(["## Judgment failed", ""])
        for k, v in errs.items():
            lines.append(f"- `{k}` — {v.error}")
        lines.append("")
    if blocked:
        lines.extend([f"## Blocked by a rule ({len(blocked)})", "",
                      "_Full detail in the plain screened report._", ""])
        for r in blocked[:40]:
            lines.append(f"- {r.posting.company} — {r.posting.title} — {r.why}")
        lines.append("")
    if no_body:
        lines.extend(["## No body retrieved", ""])
        for p, err in no_body:
            lines.append(f"- {p.company} — {p.title} (`{p.source}`: {err})")
        lines.append("")
    path.write_text("\n".join(lines))


def write_screened(path: Path, screened, no_body) -> None:
    """The screening report: what the gates blocked, flagged and let through.

    Every decision names the gate and the text it fired on, so a verdict can be
    argued with. A gate that cannot be audited cannot be corrected.
    """
    from .rank import role_tier

    blocked = [r for r in screened if r.decision == "block"]
    review = [r for r in screened if r.decision == "review"]
    passed = [r for r in screened if r.decision == "pass"]
    now = datetime.now(timezone.utc)

    lines = [f"# Screened — {now.date().isoformat()}", "",
             f"{len(passed)} through · {len(review)} to review · {len(blocked)} blocked",
             ""]

    lines += ["## Through", ""]
    if not passed:
        lines.append("_Nothing._")
    for r in sorted(passed, key=lambda x: (role_tier(x.posting.title),
                                           -(x.posting.age_days(now) is None),
                                           x.posting.age_days(now) or 0)):
        p = r.posting
        loc = f" · {p.location}" if p.location else ""
        lines.append(f"- **{p.company}** — [{p.title}]({p.url})")
        extra = f" · {r.why}" if r.fired else ""
        lines.append(f"  {_age_label(p, now)}{loc} · {p.source}{extra}")
    lines.append("")

    if review:
        lines += ["## Review — two or more heuristics fired", "",
                  "_Not blocked. Each of these is a judgment call the rules cannot make._",
                  ""]
        for r in review:
            p = r.posting
            lines.append(f"- **{p.company}** — [{p.title}]({p.url})")
            for g in r.strikes:
                lines.append(f"  - `{g.gate}` on \"{g.evidence}\" — {g.rule}")
        lines.append("")

    if blocked:
        lines += ["## Blocked", "",
                  "_A hard blocker from the written rules. Check these: a wrong block "
                  "is the error you never find out about._", ""]
        for r in blocked:
            p = r.posting
            lines.append(f"- **{p.company}** — [{p.title}]({p.url})")
            for g in r.blocks:
                lines.append(f"  - `{g.gate}` on \"{g.evidence}\" — {g.rule}")
        lines.append("")

    if no_body:
        lines += ["## No body retrieved", "",
                  "_Screened on title alone, so the text gates could not run._", ""]
        for p, err in no_body:
            lines.append(f"- {p.company} — {p.title} (`{p.source}`: {err})")
        lines.append("")

    path.write_text("\n".join(lines))

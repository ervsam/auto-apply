"""resume-changes.md as something to glance at instead of read.

The file is a record: every bullet before and after, every skills line twice.
On the page the question is narrower. What is on this resume that he has to
stand behind in an interview, what went missing, and which words moved. So the
differences are marked and whatever did not change is not shown.
"""

from __future__ import annotations

import html
import re
from difflib import SequenceMatcher
from typing import Dict, List, Optional, Tuple

# Below this the marked-up sentence is more marks than sentence, and before
# and after read better one above the other.
INLINE_FLOOR = 0.6

# coverage.py's buckets, said as places on the page.
PLACE = {
    "missing": "nowhere on your resume",
    "available": "not on your resume",
    "buried": "only in your skills list or last section",
    "prominent": "in a bullet near the top",
}


def _tidy(text: str) -> str:
    """strip_latex leaves a space where a macro closed: "3.2 of 5 , the"."""
    return re.sub(r"\s+([,.;:])", r"\1", text).strip()


def _esc(text: str) -> str:
    return html.escape(_tidy(text), quote=False)


def _sections(markdown: str) -> Tuple[List[str], Dict[str, List[str]]]:
    head: List[str] = []
    out: Dict[str, List[str]] = {}
    into = head
    for line in markdown.splitlines():
        line = line.rstrip()
        if line.startswith("## "):
            into = out.setdefault(line[3:].strip(), [])
        elif line and not line.startswith("# "):
            into.append(line)
    return head, out


def _bullets(lines: List[str]) -> List[Tuple[str, str]]:
    """`- **Section** [`id`] — text` rows, as (section, text)."""
    out = []
    for line in lines:
        m = re.match(r"- \*\*(.+?)\*\*(?: \[`.+?`\])? — (.+)", line)
        if m:
            out.append((m.group(1), m.group(2)))
    return out


def _rewordings(lines: List[str]) -> List[Tuple[str, str, str]]:
    out, section, was = [], "", ""
    for line in lines:
        if line.startswith("### "):
            section = re.sub(r"^\d+\. ", "", line[4:])
        elif line.startswith("- **was** "):
            was = line[10:]
        elif line.startswith("- **now** "):
            out.append((section, was, line[10:]))
    return out


def _pairs(lines: List[str]) -> List[Tuple[str, str, str]]:
    """Skills lines, as (label, was, now)."""
    out, label, was = [], "", ""
    for line in lines:
        s = line.strip()
        if s.startswith("- **"):
            label = s[4:].rstrip("*")
        elif s.startswith("- was: "):
            was = s[7:]
        elif s.startswith("- now: "):
            out.append((label, was, s[7:]))
    return out


def _word_diff(was: str, now: str) -> Tuple[str, str, str, float]:
    """(one marked sentence, before with cuts marked, after with adds, ratio)"""
    a, b = _tidy(was).split(), _tidy(now).split()
    match = SequenceMatcher(None, a, b, autojunk=False)
    both, before, after = [], [], []
    for op, i, j, k, l in match.get_opcodes():
        old = html.escape(" ".join(a[i:j]), quote=False)
        new = html.escape(" ".join(b[k:l]), quote=False)
        if op == "equal":
            for side in (both, before, after):
                side.append(new)
            continue
        if old:
            both.append(f"<del>{old}</del>")
            before.append(f"<del>{old}</del>")
        if new:
            both.append(f"<ins>{new}</ins>")
            after.append(f"<ins>{new}</ins>")
    return " ".join(both), " ".join(before), " ".join(after), match.ratio()


def _split_skills(text: str) -> List[str]:
    if text == "(absent)":
        return []
    return [s.strip() for s in text.split(",") if s.strip()]


def moved(was: List[str], now: List[str]) -> Optional[Tuple[str, bool]]:
    """The one item whose move explains the new order, and whether it rose.

    None when it takes more than one move, where naming one would mislead.
    A swap of neighbours has two answers; the one that rose is the reason.
    """
    found = []
    for item in was:
        if item in now and ([x for x in was if x != item]
                            == [x for x in now if x != item]):
            found.append((item, now.index(item) < was.index(item)))
    return next((f for f in found if f[1]), found[0] if found else None)


def _count(n: int, one: str) -> str:
    return f"{n} {one}{'' if n == 1 else 's'}"


def _block(title: str, note: str, body: str, kind: str = "") -> str:
    return (f'<div class="chg {kind}"><h2>{title}</h2>'
            + (f"<p class=hint>{note}</p>" if note else "") + body + "</div>")


def _rows(rows: List[Tuple[str, str]]) -> str:
    return "".join(f"<div class=row><span class=where>{_esc(sec)}</span>"
                   f"<p>{_esc(text)}</p></div>" for sec, text in rows)


def _skills(rows) -> Tuple[str, str, int, int]:
    """(what came or went, what only moved, skills added, skills removed)"""
    changed, order, plus, minus = [], [], 0, 0
    for label, was, now in rows:
        a, b = _split_skills(was), _split_skills(now)
        new = [s for s in b if s not in a]
        gone = [s for s in a if s not in b]
        plus, minus = plus + len(new), minus + len(gone)
        if new or gone:
            changed.append(
                f"<div class=row><span class=where>{_esc(label)}</span><p class=pills>"
                + "".join(f"<ins>+ {_esc(s)}</ins>" for s in new)
                + "".join(f"<del>{_esc(s)}</del>" for s in gone) + "</p></div>")
        elif a != b:
            order.append(f"<div class=row><span class=where>{_esc(label)}</span>"
                         f"<p>Now starts with <strong>{_esc(', '.join(b[:3]))}"
                         "</strong></p></div>")
    return (_block("Skills added or removed", "", "".join(changed))
            if changed else "", "".join(order), plus, minus)


def _effect(lines: List[str]) -> str:
    rows: Dict[bool, List[str]] = {True: [], False: []}
    rank = list(PLACE)
    for line in lines:
        m = re.match(r"- (\w+) -> (\w+): (.+)", line)
        if m and m.group(1) in PLACE and m.group(2) in PLACE:
            was, now, asks = m.groups()
            rows[rank.index(now) > rank.index(was)].append(
                f"<div class=row><span class=where>The posting asks for</span>"
                f"<p>{_esc(asks)}</p><p class=hint>Before: {PLACE[was]}. "
                f"Now: {PLACE[now]}.</p></div>")
    out = ""
    if rows[True]:
        out += _block("Your resume now shows this better", "",
                      "".join(rows[True]), "good")
    if rows[False]:
        out += _block("Your resume now shows this less", "",
                      "".join(rows[False]), "check")
    return out


def changes_html(markdown: str) -> str:
    if not markdown.strip():
        return ('<p class=empty>No resume-changes.md yet. Run '
                'this role again with <code>tailor --overwrite</code>.</p>')
    _, sec = _sections(markdown)
    unknown = _bullets(sec.get("Not in the base resume or the inventory", []))
    added = _bullets(sec.get("Added from the evidence inventory", []))
    dropped = _bullets(sec.get("Dropped", []))
    reworded = _rewordings(sec.get("Reworded", []))
    skills, shuffled, plus, minus = _skills(_pairs(sec.get("Skills lines", [])))

    # The answer first: most mornings this line is all that needs reading.
    said = []
    if unknown or added:
        said.append(_count(len(unknown) + len(added), "bullet") + " added")
    if dropped:
        said.append(_count(len(dropped), "bullet") + " removed")
    if reworded:
        said.append(_count(len(reworded), "bullet") + " reworded")
    if plus:
        said.append(_count(plus, "skill") + " added")
    if minus:
        said.append(_count(minus, "skill") + " removed")
    if said:
        lead = ", ".join(said)
    elif shuffled or "Section order" in sec:
        lead = "Same content, different order"
    else:
        lead = "Your base resume, unchanged"
    out = [f"<p class=lead>{lead}</p>"]

    if unknown:
        out.append(_block("Check these first", "Not in your base resume or your "
                          "evidence file.", _rows(unknown), "check"))
    if added:
        out.append(_block("Added", "Word for word from your evidence file.",
                          _rows(added), "good"))
    if reworded:
        rows = []
        for section, was, now in reworded:
            both, before, after, ratio = _word_diff(was, now)
            body = (f"<p>{both}</p>" if ratio >= INLINE_FLOOR else
                    f"<p class=was><b>Before</b>{before}</p>"
                    f"<p><b>After</b>{after}</p>")
            rows.append(f"<div class=row><span class=where>{_esc(section)}</span>"
                        f"{body}</div>")
        out.append(_block("Reworded", "<ins>New words</ins> <del>Old words</del>",
                          "".join(rows)))
    if dropped:
        out.append(_block("Removed", "", _rows(dropped), "gone"))
    out.append(skills)

    out.append(_effect(sec.get("What it moved", [])))

    skip = [s.strip() for s in ", ".join(
        sec.get("Do not add for this role", [])).split(",") if s.strip()]
    if skip:
        out.append(_block("Left off on purpose", "The posting mentions these, but "
                          "you can't claim them.", "<p class=pills>"
                          + "".join(f"<span>{_esc(s)}</span>" for s in skip)
                          + "</p>", "quiet"))
    order = {k: v.split(" → ") for k, v in
             re.findall(r"^- (was|now): (.+)$",
                        "\n".join(sec.get("Section order", [])), re.M)}
    if len(order) == 2:
        one = moved(order["was"], order["now"])
        note = (f"{_esc(one[0])} moved {'up' if one[1] else 'down'}." if one else "")
        rows = (f"<div class=row><span class=where>Sections</span>"
                f"<p><strong>{note}</strong> Now {_esc(', '.join(order['now']))}."
                "</p></div>")
        shuffled = rows + shuffled
    if shuffled:
        # Nothing to check here, so it stays folded unless it is all there is.
        out.append(f"<details class=chg{'' if said else ' open'}><summary>Order "
                   f"changes</summary>{shuffled}</details>")
    return "\n".join(x for x in out if x)

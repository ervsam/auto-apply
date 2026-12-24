"""An answer for every question on a form, or a plain "this one is yours".

Three kinds of question, sorted in code before any model is called:

  known   a name, a link, a work permit: from his own details, exactly
  open    "why this company", "describe a project": a full draft
  yours   everything else, left empty and said so

The model only sees the open ones. It gets the same verified facts as the
letter, and its answers go through the letter's checks on invented or barred
claims, because a form answer is read by the same person.

What he writes is never overwritten by a later run.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from . import details as D
from .forms import VERSION, Form
from .prompts import text

FILE = "form.json"
WORDS = 140                     # what a draft aims for when the form is silent
WORD_CAP = 200
MAX_ATTEMPTS = 3

SYSTEM = text("form-answers.md", """You draft answers to the questions on a job \
application form, in the first person, for one candidate. He edits them before \
they are sent.

- Use only the background and the resume you are given. Never invent a number, \
a date, a person, a tool, a feeling or an event.
- Answer the question that was asked, in the first sentence. If it has several \
parts, answer each.
- One concrete thing he did beats a list. Say what he did, what went wrong and \
what he decided.
- For "why us", build on one specific thing in the posting and connect it to \
work he has done. Do not praise the company or repeat its slogans. Never say \
he has used the product, followed the company or always cared about something \
unless the background says so.
- Plain words and short sentences. No em dashes, no slogans, no lists.
- If a question asks for something the background does not contain, such as a \
conflict with a colleague, return an empty answer and say in "confirm" what he \
would need to supply. Do not stretch another story to fit.
- Do not copy sentences from the cover letter; the reader has it too.""")

USER = """## The posting
Company: {company}
Title: {title}

{body}

## His verified background
{profile}

## The resume he is attaching
{resume}

## The cover letter he is attaching
{letter}

## The questions
{questions}
{notes}
## Your task
Return a JSON object with one key, "answers": an array with one object for \
each question above:
- "n": the question's number
- "answer": the full answer, ready to paste, within its limit. "" if the \
background cannot answer it
- "confirm": one short sentence naming anything he must check or supply, or \
"" """

# A one-line field can still hold an open question: Ashby asks "Why do you
# want to work here?" in one.
_OPEN = re.compile(
    r"^\W*(?:why|describe|tell us|tell me|share|explain|briefly|walk us|"
    r"what (?:excites|interests|motivates|draws|makes|is the most|are you most|"
    r"was the)|how (?:have|would|do) you|give (?:us )?an example|"
    r"in \w+ (?:words|sentences))\b", re.I)
# A box that wants a name, a link or an extra, not an essay.
_NOT_OPEN = re.compile(
    r"\brefer(?:red|ral|rer)\b|\bother links?\b|\badditional (?:information|"
    r"links?|comments?)\b|\banything else\b|\bif you (?:selected|answered|"
    r"checked)\b|\bif (?:yes|no|other|so)\b|\burls?\b|\blinks? to\b", re.I)
_NO_AI = re.compile(
    r"\b(?:do not|don['\u2019]t|not|without|refrain from|avoid|prohibit\w*|"
    r"no)\b[^.\n]{0,70}\b(?:AI|A\.I\.|artificial intelligence|ChatGPT|LLMs?|"
    r"AI-generated)\b")
_YEARS = re.compile(
    r"\d+\s*\+?\s*(?:or more )?years|\bhow many years\b|\byears of\b", re.I)
_PAY = re.compile(r"\b(?:salary|compensation|pay|wage|rate)\b", re.I)
_HISTORY = re.compile(
    r"\bI(?:'ve|\u2019ve| have)? (?:long|always|often) (?:admired|followed|"
    r"wanted|loved|been|believed|cared)\b|\bI(?:'ve|\u2019ve| have)? been "
    r"(?:following|using|a (?:fan|user|customer))\b|\bas a (?:longtime |daily )?"
    r"(?:user|customer|fan)\b|\bsince I was\b", re.I)
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")

# The letter's rules that are true of any sentence he sends. The rest are
# about a letter's shape.
_SHARED_RULES = {"em_dash", "in_progress_skill", "meta_honesty",
                 "cut_phrasing", "cliche", "cliche_opening", "overclaim",
                 "unverified_scale", "false_claim", "never_claim",
                 "stacked_antithesis"}


def bans_ai(form: Form | dict) -> bool:
    """Does the form ask for answers written without AI?"""
    questions = form["questions"] if isinstance(form, dict) else \
        [asdict(q) for q in form.questions]
    return any(_NO_AI.search(q["label"] + "\n" + q.get("help", ""))
               for q in questions)


def _is_letter(q: dict) -> bool:
    """A box to paste the cover letter into."""
    return q["kind"] == "long" and D.norm(q["label"]) == "cover letter"


def is_open(q: dict) -> bool:
    if q["kind"] not in ("short", "long") or D.is_personal(q) or \
            _is_letter(q):
        return False
    label = q["label"]
    if _NOT_OPEN.search(label) or D.key_for(q, True):
        return False
    if _OPEN.search(label):
        return True
    return q["kind"] == "long" and bool(q["required"]) and not D.is_legal(q)


def limit_of(q: dict) -> tuple:
    """(words, characters); 0 for a limit the form does not state."""
    said = q["label"] + " " + q.get("help", "")
    words = re.search(r"(\d{2,4})(?:\s*-\s*(\d{2,4}))?\s*words", said, re.I)
    chars = re.search(r"(\d{2,5})\s*char", said, re.I)
    cap = int(chars.group(1)) if chars else 0
    if q.get("max_chars"):
        cap = min(cap or q["max_chars"], q["max_chars"])
    return (int(words.group(2) or words.group(1)) if words else 0, cap)


def check(answer: str, q: dict, facts: str) -> List[dict]:
    """What is wrong with a drafted answer: [{rule, why, quote}]."""
    from .letter import Letter, check as letter_check
    out = [{"rule": i.rule, "why": i.detail, "quote": i.quote}
           for i in letter_check(Letter(body=answer, specific_to_company="x"))
           if i.rule in _SHARED_RULES and i.blocking]
    known = {n.replace(",", "") for n in _NUMBER.findall(facts)}
    for n in _NUMBER.findall(answer):
        if n.replace(",", "") not in known:
            out.append({"rule": "new_number", "quote": n,
                        "why": f"{n} is not in your background, resume or "
                               f"the posting"})
    m = _HISTORY.search(answer)
    if m:
        out.append({"rule": "unverified_feeling", "quote": m.group(0),
                    "why": "says something about you that is not on record"})
    words, chars = limit_of(q)
    count = len(answer.split())
    if count > (words or WORD_CAP):
        out.append({"rule": "too_long", "quote": "",
                    "why": f"{count} words; the limit is {words or WORD_CAP}"})
    if chars and len(answer) > chars:
        out.append({"rule": "too_long", "quote": "",
                    "why": f"{len(answer)} characters; the box takes {chars}"})
    return out


def _ask(n: int, q: dict) -> str:
    words, chars = limit_of(q)
    limit = (f"at most {chars} characters" if chars else
             f"at most {words} words" if words else f"about {WORDS} words")
    extra = f"\n   {q['help']}" if q.get("help") else ""
    return f"{n}. {q['label']} ({limit}){extra}"


def draft(form: dict, company: str, title: str, body: str, profile: str,
          resume: str, letter: str, client, notes: str = "",
          only: Optional[List[str]] = None) -> Dict[str, dict]:
    """{question id: {text, issues, confirm}} for the open questions."""
    from .judge import WRITE_MODEL, chat_json
    todo = [q for q in form["questions"] if is_open(q)
            and (only is None or q["id"] in only)]
    out: Dict[str, dict] = {}
    # One form asks the same thing twice, once per country. One draft does both.
    twins: Dict[str, List[str]] = {}
    unique = []
    for q in todo:
        ids = twins.setdefault(D.norm(q["label"]), [])
        if not ids:
            unique.append(q)
        ids.append(q["id"])
    left = unique
    for _attempt in range(MAX_ATTEMPTS):
        if not left:
            break
        broken = "\n".join(
            f"- question {i}: {', '.join(p['why'] for p in out[q['id']]['issues'])}"
            f"\n  previous answer: {out[q['id']]['text']}"
            for i, q in enumerate(left, 1) if q["id"] in out)
        prompt = USER.format(
            company=company, title=title, body=body[:9000], profile=profile,
            resume=resume, letter=letter or "none",
            questions="\n".join(_ask(i, q) for i, q in enumerate(left, 1)),
            notes=(notes + ("\n## Fix these\n" + broken + "\n" if broken else "")))
        data = chat_json(client, WRITE_MODEL, SYSTEM, prompt, temperature=0.4)
        rows = {}
        for r in data.get("answers") or []:
            try:
                rows[int(r.get("n"))] = r
            except (TypeError, ValueError, AttributeError):
                continue
        again = []
        for i, q in enumerate(left, 1):
            row = rows.get(i)
            if row is None:
                again.append(q)
                continue
            answer = str(row.get("answer") or "").strip()
            facts = "\n".join([profile, resume, body, q["label"],
                               q.get("help", "")])
            got = {"text": answer, "confirm": str(row.get("confirm") or "")[:300],
                   "issues": check(answer, q, facts) if answer else []}
            old = out.get(q["id"])
            if old is None or not old["text"] or \
                    (answer and len(got["issues"]) <= len(old["issues"])):
                out[q["id"]] = got
            if out[q["id"]]["issues"]:
                again.append(q)
        left = again
    for ids in twins.values():
        for other in ids[1:]:
            if ids[0] in out:
                out[other] = dict(out[ids[0]])
    return out


# --------------------------------------------------------------------------- #
# On disk, beside the resume and the letter
# --------------------------------------------------------------------------- #

def load(folder: Path) -> Optional[dict]:
    try:
        data = json.loads((folder / FILE).read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and "questions" in data else None


def save(folder: Path, data: dict) -> None:
    D.write_private(folder / FILE, data)


def store(folder: Path, form: Form, company: str, title: str,
          location: str) -> dict:
    """Write a freshly read form, keeping what he wrote and what was drafted."""
    before = load(folder) or {}
    data = form.to_dict()
    ids = {q["id"] for q in data["questions"]}
    if not form.ok and before.get("questions"):
        # A failed read is no reason to lose the questions already on file.
        data = dict(before, closed=form.closed, error=form.error)
        ids = {q["id"] for q in data["questions"]}
    if form.ok:
        data["version"] = VERSION
    data.update(
        company=company, title=title, location=location,
        read_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        no_ai=bans_ai(data),
        drafts={k: v for k, v in (before.get("drafts") or {}).items() if k in ids},
        mine={k: v for k, v in (before.get("mine") or {}).items() if k in ids})
    save(folder, data)
    return data


def _saved_key(company: str, q: dict) -> str:
    return f"{company} {q['label']}"


def can_remember(q: dict) -> bool:
    """A short answer that holds for this company's other jobs too."""
    label = q["label"]
    return (q["kind"] in ("short", "select", "multi", "yesno")
            and not is_open(q) and not D.is_personal(q) and not D.is_legal(q)
            and not D._SPONSOR.search(label) and not D._PERMIT.search(label)
            and not _PAY.search(label))


def write_mine(folder: Path, qid: str, answer: str,
               path: Path | None = None) -> dict:
    """Save what he typed for one question, and for its twins on this form."""
    data = load(folder)
    if data is None:
        raise KeyError("no form on file for this role")
    q = next((q for q in data["questions"] if q["id"] == qid), None)
    if q is None:
        raise KeyError("no such question")
    mine = data.setdefault("mine", {})
    answer = str(answer)[:10000]
    mine[qid] = answer
    for other in data["questions"]:
        if (other["id"] != qid and not mine.get(other["id"])
                and D.norm(other["label"]) == D.norm(q["label"])
                and other["options"] == q["options"]):
            mine[other["id"]] = answer
    save(folder, data)
    if can_remember(q):
        D.remember(_saved_key(data.get("company", ""), q), answer, path)
    return data


def _as_date(said: str) -> str:
    """mm/dd/yyyy, the way the one form with a date box takes it, or ""."""
    m = re.fullmatch(r"\s*(20\d\d)-(\d{1,2})-(\d{1,2})\s*", said or "")
    return f"{int(m[2]):02d}/{int(m[3]):02d}/{m[1]}" if m else ""


def resolve(data: dict, details: Dict[str, str], in_canada: bool) -> List[dict]:
    """Every question with its answer as of now.

    Worked out on reading, not stored, so filling in a detail once answers
    that question on every form already on file. `from` is where it came from:
    "you", "details", "saved", "draft", "file" or "" for one he has to do.
    """
    out = []
    saved = details.get("saved") or {}
    still_there = bool(D.value_of("job_current", details))
    for q in data["questions"]:
        if still_there and re.fullmatch(r"end-date-(?:month|year)-0", q["id"]):
            continue                 # the page drops these for a current job
        if q["id"].endswith("--1") and not details.get("school_2"):
            continue                 # no second school to add
        row = dict(q, answer="", note="", issues=[], open=False)
        row["from"] = ""
        out.append(row)
        qid, label = q["id"], q["label"]
        row["years"] = bool(_YEARS.search(label))
        mine = (data.get("mine") or {}).get(qid)
        if q["kind"] == "file":
            if "resume" in qid.lower() or re.search(r"\b(?:resume|cv)\b", label, re.I):
                row.update({"from": "file", "answer": "resume"})
            elif "cover" in (qid + label).lower():
                row.update({"from": "file", "answer": "cover letter"})
            continue
        if _is_letter(q) and not mine:
            row.update({"from": "file", "answer": "cover letter text"})
            continue
        if mine is not None and mine != "":
            if q["kind"] == "date":
                mine = _as_date(mine) or mine
            row.update({"from": "you", "answer": mine})
        row["open"] = is_open(q)
        draft_ = (data.get("drafts") or {}).get(qid)
        if row["open"]:
            if draft_:
                if not row["answer"]:
                    row["note"] = draft_.get("confirm") or ""
                    row.update({"answer": draft_["text"],
                                "from": "draft" if draft_["text"] else "",
                                "issues": draft_.get("issues") or []})
            elif data.get("no_ai"):
                row["note"] = "The form asks for answers written without AI."
            continue
        if row["answer"]:
            continue
        key = D.key_for(q, in_canada)
        value = D.value_of(key, details) if key else ""
        if key == "city" and value and q["kind"] == "place":
            value = ", ".join(v for v in (value, details.get("province")) if v)
        if key == "address_any" and "city" in q.get("help", "").lower():
            # Workable's one box asks for city, region and country.
            value = ", ".join(str(details[k]) for k in ("city", "province", "country")
                              if details.get(k)) if details.get("city") else ""
        if q["kind"] == "date":
            value = _as_date(value)
        if value and q.get("number"):
            found = _NUMBER.findall(value)
            if len(found) != 1:
                row["note"] = f"Takes one number, and your details say \u201c{value}\u201d."
                continue
            value = found[0].replace(",", "")
        came = "details"
        if not value and can_remember(q):
            value = str(saved.get(D.norm(_saved_key(data.get("company", ""), q)))
                        or "")
            came = "saved"
        if value and q["options"]:
            wanted = value.split("\n") if q["kind"] == "multi" else [value]
            hits = [D.pick(q["options"], w) for w in wanted]
            if not all(hits):
                row["note"] = f"None of the choices is exactly \u201c{value}\u201d."
                continue
            value = "\n".join(hits)
        elif value and q["kind"] == "yesno" and D.norm(value) not in ("yes", "no"):
            continue
        if value:
            row.update({"from": came, "answer": value})
        elif key and key not in ("full_name", "job_current"):
            asks = {"address_any": "address", "free_to_work": "authorized_canada",
                    "start_month": "job_start", "start_year": "job_start",
                    "end_month": "job_end", "end_year": "job_end"}.get(key, key)
            name = next(n for k, n, _ in D.FIELDS if k == asks)
            row["note"] = f"Add \u201c{name}\u201d under Your details and this fills itself."
    return out


def counts(rows: List[dict]) -> dict:
    need = [r for r in rows if r["required"]]
    return {"questions": len(rows), "drafts": sum(r["from"] == "draft" for r in rows),
            "yours": sum(1 for r in need if not r["from"]),
            "issues": sum(1 for r in rows if r["issues"])}

"""Which of his stories a letter should open with.

Offered the stories, the drafter kept picking the same one whatever the job
was. So code picks, from what the job does first, and the letter is checked
against the pick.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Tuple

from .prompts import lookup


@dataclass(frozen=True)
class Story:
    id: str
    text: str            # what the drafter is given
    about: str           # said back to him in the reason
    anchor: str          # how to recognise it in the opening paragraph
    signs: Tuple[Tuple[str, float], ...]     # what in a duty points here


def _told(story_id: str, default: str) -> str:
    return lookup("stories.json", story_id, default)


STORIES: Dict[str, Story] = {s.id: s for s in (
    Story(
        "time_budget",
        _told("time_budget",
              "His thesis model ran inside an existing C++ planner that had a "
              "time limit per planning window, through a binding he wrote."),
        "inference, performance, systems or C++ work",
        r"c\+\+|time budget|planning window|had to be fast|binding|"
        r"(?:amount of|limit(?:ed)?) time|inference",
        ((r"inference|latency|real[- ]time|throughput", 3),
         (r"\b(?:serve|serving) (?:\w+ ){0,3}models?|model serving", 3),
         (r"c\+\+|\brust\b|concurren|profil(?:e|ing)|\bgpus?\b|kernel|firmware|embedded", 3),
         (r"high[- ]performance|low[- ]latency|performance[- ]critical", 3),
         (r"perception|robot|motion planning|simulation|sensor|camera", 2),
         (r"\bspeed\b|\bperforman(?:ce|t)\b|efficien|optimi[sz]", 1),
         (r"distributed|infrastructure|runtime|low[- ]level", 1))),
    Story(
        "fallback",
        _told("fallback",
              "When a prediction left his thesis planner without a solution, "
              "it relaxed the least confident constraints and fell back to a "
              "separate solver."),
        "reliability, safety or being right when a part fails",
        r"fallback|feasible|unsure|uncertain|low[- ]confidence|wrong prediction|"
        r"prediction (?:was|is) wrong|model (?:was|is) wrong",
        ((r"reliab|resilien|fault|failure|incident|on[- ]call|recover", 3),
         (r"safety|\bsafe\b|guardrail|fraud|\bsecur|identity|complian", 3),
         (r"payment|money|financial system|reconcil|disput", 2),
         (r"\bvalidat|verif|correctness|robust|edge case", 2),
         (r"decision|planning|autonom", 1))),
    Story(
        "imbalance",
        _told("imbalance",
              "His thesis dataset was about 99% one class, so he rebuilt it "
              "as 900,000 balanced examples."),
        "data analysis, statistics or training models on data",
        r"did not hold up|99|imbalance|one class|balanced",
        ((r"statistic|experiment(?:s|al|ation)?\b|a/b test|hypothes|causal", 3),
         (r"forecast|predictive|regression|classif|credit|pricing|\brisk (?:\w+ ){0,3}model", 3),
         (r"(?:train|develop|build|design)\w* (?:\w+ ){0,4}(?:machine learning|ml|deep learning|statistical|predictive|ranking) ", 3),
         (r"data ?sets?|data quality|label|feature engineering", 2),
         (r"analy[sz]|insight|metric|dashboard|\bkpis?\b|quantitative", 2),
         (r"scientist|data science", 2),
         (r"research|recommend|ranking|algorithm|machine learning|\bml\b", 1))),
    Story(
        "evaluation",
        _told("evaluation",
              "The evaluation layer on his LLM application scored relevance, "
              "faithfulness and actionability, and decided what to change "
              "next."),
        "building or testing LLM and agent applications",
        r"job match|faithful|evaluation layer",
        ((r"\bllms?\b|large language|language models?|generative|gen ?ai|\bgpt", 3),
         (r"\bagents?\b|agentic|\brag\b|retrieval|prompt|chatbot|copilot|conversational", 3),
         (r"\bevals?\b|evaluat", 2),
         (r"\bai\b|automation|automat(?:e|ing) ", 1))),
    Story(
        "live_change",
        _told("live_change",
              "He extended the schema and endpoints of BAKPAO, a reading-plan "
              "app, while people were using it."),
        "backend, full-stack or product work",
        r"bakpao|reading plan",
        ((r"back[- ]?end|\bapis?\b|endpoint|microservice|database|schema|\bsql\b|migrat", 3),
         (r"full[- ]?stack|front[- ]?end|web app|user interface|\bui\b|react|typescript", 3),
         (r"product features?|customer[- ]facing|user[- ]facing|user experience|end[- ]to[- ]end", 2),
         (r"features?\b|services?\b|applications?\b|integrations?\b|\bship", 1),
         (r"maintain|software", 1))),
)}

# Headings that introduce the duties, strongest first. "About the role" is only
# believed when nothing better exists: some postings put blog links or reasons
# to apply under it.
_DUTY_HEADS = tuple(re.compile(r"^\W*(?:" + h + r")\W*$", re.I) for h in (
    r"(?:.{0,30}\b)?(?:responsibilities|duties|accountabilities)(?: include| and .{0,30}| of .{0,20})?|"
    r"(?:(?:in this role|as an? .{0,40}),? )?(?:here's )?what (?:you|you'll|you will|you'd)(?: be| get to)? "
    r"(?:do|doing|build|building|own|work(?:ing)? on|be responsible for)(?: .{0,25})?|"
    r"(?:in this role,? )?you(?:'ll| will)|how you(?:'ll| will)(?: make an impact| contribute| spend .{0,20})?|"
    r"(?:the impact you|a day in the life).{0,25}|your (?:impact|mission)|what(?:'s| is) the job",
    r"(?:about )?the (?:role|job|opportunity|position|work)|"
    r"(?:position|role|job) (?:overview|summary|description)|in this role.{0,40}|your role",
))
_OTHER_HEAD = re.compile(
    r"^\W*(?:.{0,30}\b(?:qualifications?|requirements?|must[- ]haves?|nice[- ]to[- ]haves?|"
    r"benefits|perks|compensation|skills|experience|about (?:us|you|the (?:company|team))|"
    r"who you are|(?:need|bring|have)|you are|you should apply.{0,10}|initiatives|"
    r"look(?:ing)? for|ideal candidate|assets|bonus|you might)\b.{0,30})\W*$", re.I)
_BULLET = re.compile(r"^\s*[-\u2022*\u00b7\u2013]\s*")
_STARTS_DUTY = re.compile(r"\byou(?:'ll| will)\b", re.I)
_NOT_A_DUTY = re.compile(
    r"\b(?:need|bring|receive|enjoy|love|opportunit\w+|benefit|recruit|interview|"
    r"apply|visa|salary|reasonable accommodation)\b", re.I)


def _lines(text: str) -> List[str]:
    """Non-empty lines, with a bullet alone on its line joined to its text."""
    out: List[str] = []
    for raw in (text or "").replace("\u2019", "'").split("\n"):
        line = raw.strip()
        if not line:
            continue
        if out and out[-1] in ("-", "\u2022", "*", "\u00b7"):
            out[-1] = "- " + line
        else:
            out.append(line)
    return out


def _is_heading(line: str) -> bool:
    return (len(line) <= 70 and not _BULLET.match(line)
            and not line.endswith((".", ";", ",")))


def _bullets_under(lines: List[str], at: int) -> List[str]:
    got: List[str] = []
    for line in lines[at + 1:]:
        if _BULLET.match(line):
            text = _BULLET.sub("", line)
            if len(text) >= 20:
                got.append(text)
        elif _is_heading(line) and (got or _OTHER_HEAD.match(line)):
            break
    return got


def duties(posting_text: str) -> List[str]:
    """What the job does, in the posting's own order.

    The list under a responsibilities heading; failing that, the sentences
    that say "you will".
    """
    lines = _lines(posting_text)
    for heads in _DUTY_HEADS:
        for i, line in enumerate(lines):
            if _is_heading(line) and heads.match(line) \
                    and not _OTHER_HEAD.match(line):
                got = _bullets_under(lines, i)
                if got:
                    return got
    return [s.strip() for line in lines
            for s in re.split(r"(?<=[.!?])\s+", line)
            if _STARTS_DUTY.search(s) and 30 <= len(s.strip()) <= 400
            and not _NOT_A_DUTY.search(s)]


@dataclass(frozen=True)
class Choice:
    story: Story
    reason: str
    duties: Tuple[str, ...]
    scores: Tuple[Tuple[str, float], ...] = ()


# The first duty counts for more than the second: what a role spends its first
# bullet on is what the role is. The title only settles what they leave open.
WEIGHTS = (1.5, 1.0)
TITLE_WEIGHT = 0.5


def _score(story: Story, text: str) -> Tuple[float, List[str]]:
    total, words = 0.0, []
    for pattern, worth in story.signs:
        m = re.search(pattern, text, re.I)
        if m:
            total += worth
            words.append(m.group(0).strip().lower())
    return total, words


def choose(title: str, posting_text: str, first_duty: str = "") -> Choice:
    """The story closest to the first two duties, and why."""
    found = duties(posting_text)[:2] or ([first_duty] if first_duty else [])
    parts = list(zip(found, WEIGHTS)) + [(title, TITLE_WEIGHT)]
    scores, why = {}, {}
    for sid, story in STORIES.items():
        total, words = 0.0, []
        for text, weight in parts:
            got, seen = _score(story, text)
            total += got * weight
            words += [w for w in seen if w not in words]
        scores[sid], why[sid] = total, words
    order = list(STORIES)
    best = max(order, key=lambda s: (scores[s], -order.index(s)))
    if scores[best] == 0:
        best = "live_change"
        reason = ("nothing in the first duties pointed anywhere, so this is "
                  "the general software story")
    else:
        reason = (f"the first duties are {STORIES[best].about} "
                  f"({', '.join(why[best][:5])})")
    return Choice(STORIES[best], reason, tuple(found),
                  tuple(sorted(scores.items(), key=lambda kv: -kv[1])))


def opens_with(body: str, story: Story) -> bool:
    first = (body or "").strip().split("\n\n")[0]
    return bool(re.search(story.anchor, first, re.I))


def opening_block(choice: Choice) -> str:
    """The instruction the drafter gets."""
    others = "\n".join(f"- {s.text}" for s in STORIES.values()
                       if s.id != choice.story.id)
    asked = "\n".join(f"{i}. {d[:300]}" for i, d in enumerate(choice.duties, 1))
    return f"""
## The story to open with

What this job does first:
{asked or '(not listed in the posting)'}

Open with this story. It was chosen because {choice.reason}. The first \
paragraph must be about it.

{choice.story.text}

You may use one other story later, only if it answers something else this \
posting asks for:
{others}
"""

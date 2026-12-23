"""Does a letter give away the main job?

One letter said "I have not served language models in production or done
model post-training", which were two of that job's main duties. The older check,
letter.conceded_requirements, reads only the qualifications and needs four
shared words, so it said nothing.

Switched on by name, in "letter_rules" in config/boards.json.
"""

from __future__ import annotations

import json
import re
from typing import List, Set, Tuple

RULES = {
    "main_duty": "a gap sentence that denies one of the job's first two duties",
    "two_gaps": "a gap sentence that names more than one thing",
}


def approved() -> Set[str]:
    from .boards import CONFIG_PATH
    try:
        return set(json.loads(CONFIG_PATH.read_text()).get("letter_rules") or [])
    except (OSError, ValueError):
        return set()


# Different verbs for the same claim: "I have not shipped an agent" against
# "Build the agent".
_SAME = {w: "make" for w in
         "build built ship develop create deliver design implement write "
         "make made launch".split()}
_SAME.update({"serving": "serve", "deploy": "serve", "llm": "model"})
_FILLER = set(
    "a an and any are as at be been by can did do does done for from had has "
    "have in into is it its my no not never of on or other our own people "
    "real that the their them they this to up use used using was we with work "
    "worked working would you your yet before professionally production large "
    "scale high customer end new across help including through ensure".split())
_NEGATION = re.compile(
    r"\b(?:have not|haven't|have never|do not have|don't have|did not|"
    r"no experience (?:with|in)?|not)\b", re.I)


def _root(word: str) -> str:
    for tail in ("ing", "ed", "es", "s"):
        if word.endswith(tail) and len(word) - len(tail) >= 3 \
                and not word.endswith("ss"):
            word = word[: -len(tail)]
            break
    if len(word) > 3 and word[-1] == word[-2] and word[-1] not in "sl":
        word = word[:-1]
    return word[:-1] if word.endswith("e") and len(word) > 4 else word


_SAME = {_root(k): _root(v) for k, v in _SAME.items()}


def _words(text: str) -> Set[str]:
    out = set()
    for w in re.findall(r"[a-z0-9+#]+", (text or "").lower().replace("\u2019", "'")):
        if w in _FILLER or len(w) < 3:
            continue
        root = _root(w)
        out.add(_SAME.get(root, root))
    return out


def _denied(sentence: str) -> List[str]:
    """What the sentence says he has not done, one entry for each thing."""
    s = (sentence or "").replace("\u2019", "'")
    m = _NEGATION.search(s)
    if not m:
        return []
    rest = re.split(r"[.;]|,? but |,? though ", s[m.end():])[0]
    out: List[str] = []
    held = ""
    for part in re.split(r",\s*(?:or|and|nor)\s+|\s+(?:or|nor)\s+|,\s+", rest):
        part = (held + " " + part).strip()
        # "built or published an SDK" is two verbs for one gap.
        if len(part.split()) == 1 and part.endswith(("ed", "t", "n")):
            held = part
            continue
        held = ""
        if _words(part):
            out.append(part)
    return out


# At least this much of what he denies has to be the duty itself. A denial with
# a word of its own is narrower than the duty: "voice agents" where the duty
# is "agents" shares two of three.
SHARE = 0.7


def _is_duty(thing: str, duty: str) -> bool:
    said, asked = _words(thing), _words(duty)
    shared = said & asked
    return len(shared) >= 2 and len(shared) / len(said) >= SHARE


def findings(gap_sentences: List[str], posting_text: str
             ) -> List[Tuple[str, str, str]]:
    """(rule, what is wrong, the sentence) for each problem."""
    from .stories import duties
    first = duties(posting_text)[:2]
    out: List[Tuple[str, str, str]] = []
    for sentence in gap_sentences:
        things = _denied(sentence)
        for duty in first:
            if any(_is_duty(t, duty) for t in things):
                out.append((
                    "main_duty",
                    f"this gives away one of the first things the job does -- "
                    f"\"{duty[:110]}\". Name something narrower", sentence))
                break
        if len(things) > 1:
            out.append(("two_gaps",
                        f"this names {len(things)} gaps; name one, as "
                        f"narrowly as is true", sentence))
    return out

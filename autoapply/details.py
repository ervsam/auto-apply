"""What he types into every form, kept once.

`config/answers.json` is his and is not in git. A blank entry is never guessed:
the question is left for him. Work permits, pay and anything about his identity
come from here or from him, never from the model.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

PATH = Path(__file__).resolve().parent.parent / "config" / "answers.json"

# key, what the dashboard calls it, a hint
FIELDS: List[Tuple[str, str, str]] = [
    ("first_name", "First name", ""),
    ("last_name", "Last name", ""),
    ("preferred_name", "Preferred name", ""),
    ("email", "Email", ""),
    ("phone", "Phone", "with the country code, like +1 604 555 0100"),
    ("address", "Street address", ""),
    ("city", "City", ""),
    ("province", "Province", ""),
    ("country", "Country", ""),
    ("postal_code", "Postal code", ""),
    ("linkedin", "LinkedIn", ""),
    ("github", "GitHub", ""),
    ("website", "Website or portfolio", ""),
    ("authorized_canada", "Allowed to work in Canada?", "Yes or No"),
    ("sponsorship_canada", "Need sponsorship to work in Canada, now or later?",
     "Yes or No"),
    ("school", "School", "your highest degree"),
    ("degree", "Degree", "like Master's Degree"),
    ("discipline", "Field of study", ""),
    ("school_2", "Second school", "optional"),
    ("degree_2", "Second degree", "optional"),
    ("discipline_2", "Second field of study", "optional"),
    ("current_company", "Current or most recent employer", ""),
    ("job_title", "Your title there", ""),
    ("job_start", "Started there", "month and year, like May 2023"),
    ("job_end", "Left there", "month and year, or Present"),
    ("start_date", "When you can start", "like 2 weeks"),
    ("start_day", "Start date", "for forms that want a date, like 2027-01-11"),
    ("salary", "Salary expectation", ""),
    ("how_heard", "How you hear about jobs", "like Company website"),
    ("pronouns", "Pronouns", ""),
    ("gender", "Gender", "optional"),
    ("ethnicity", "Ethnicity", "optional"),
    ("hispanic", "Hispanic or Latino?", "optional"),
    ("veteran", "Veteran status", "optional"),
    ("disability", "Disability", "optional"),
]
KEYS = [k for k, _, _ in FIELDS]


def load(path: Path | None = None) -> Dict[str, str]:
    try:
        data = json.loads((path or PATH).read_text())
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if k in KEYS or k == "saved"} \
        if isinstance(data, dict) else {}


def write_private(path: Path, data) -> None:
    """Whole or not at all, and readable by him only."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def update(changes: Dict[str, str], path: Path | None = None) -> Dict[str, str]:
    data = load(path)
    for key, value in changes.items():
        if key in KEYS:
            data[key] = str(value or "").strip()[:500]
    write_private(path or PATH, data)
    return data


def norm(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (label or "").lower()).strip()


def remember(label: str, answer: str, path: Path | None = None) -> None:
    """Keep his answer to a short question, for the next form that asks it
    in the same words."""
    data = load(path)
    saved = dict(data.get("saved") or {})
    if answer.strip():
        saved[norm(label)] = answer.strip()
    else:
        saved.pop(norm(label), None)
    data["saved"] = saved
    write_private(path or PATH, data)


# --------------------------------------------------------------------------- #
# Which detail a question asks for
# --------------------------------------------------------------------------- #

# Whole-label patterns, so "Name of your last manager" is not a name.
_EXACT: List[Tuple[str, str]] = [
    (r"(?:legal |given )?first name(?: legal)?", "first_name"),
    (r"(?:legal )?(?:last name|surname|family name)(?: legal)?", "last_name"),
    (r"preferred first name", "preferred_name"),
    (r"preferred last name", "last_name"),
    (r"(?:preferred|chosen) name|what s the name you d prefer.*", "preferred_name"),
    (r"(?:preferred |legal )?full name|(?:legal |your )?name", "full_name"),
    (r"(?:your |confirm your )?e ?mail(?: address)?", "email"),
    (r"(?:street |home |mailing )address|address line 1", "address"),
    (r"address", "address_any"),
    (r"(?:mobile |cell )?phone(?: number)?|mobile(?: number)?", "phone"),
    (r"(?:your )?linkedin(?: (?:profile|url|link|profile url|profile link))*", "linkedin"),
    (r"(?:your )?github(?: (?:profile|url|link|username|account))*", "github"),
    (r"(?:your )?(?:personal )?(?:website|portfolio|web site)"
     r"(?: (?:blog )?(?:or )?(?:url|link|website|portfolio))*", "website"),
    (r"location(?: city)?|(?:current )?city|current location"
     r"|where are you (?:currently )?(?:based|located)", "city"),
    (r"(?:current )?country(?: of residence)?"
     r"|what is your current country of residence", "country"),
    (r"(?:which|what)\b.*\b(?:state|province)\b.*\breside(?: in)?"
     r"|(?:state or )?province(?: of residence)?|state", "province"),
    (r"(?:what is the )?(?:zip|postal)(?: or postal)? code"
     r"(?: of your primary residence)?|zip", "postal_code"),
    (r"date available|available (?:start )?date", "start_day"),
    (r"(?:(?:my|your|preferred) )?pronouns", "pronouns"),
    (r"(?:current|most recent|current or most recent) (?:company|employer)"
     r"|company name", "current_company"),
    (r"(?:current |most recent )?job title", "job_title"),
    (r"(?:name of (?:your )?)?(?:school|university|college)(?: name)?", "school"),
    (r"(?:highest )?degree(?: (?:earned|obtained|type))?", "degree"),
    (r"discipline|field of study|major", "discipline"),
    (r"second school", "school_2"), (r"second degree", "degree_2"),
    (r"second discipline", "discipline_2"),
    (r"is this your current role", "job_current"),
    (r"start date month", "start_month"), (r"start date year", "start_year"),
    (r"end date month", "end_month"), (r"end date year", "end_year"),
    (r"(?:what is your )?(?:availability|desired start date|earliest start date"
     r"|availability or desired start date)"
     r"|(?:if offered.*)?(?:how soon|when) (?:would|could|can) you"
     r"(?: be available)?(?: to)? start.*", "start_date"),
    (r"(?:what (?:is|are) your )?(?:desired )?(?:annual )?"
     r"(?:salary|compensation|pay)(?: (?:expectations?|requirements?))?", "salary"),
    (r"(?:how|where) did you (?:first )?(?:hear|learn|find out) about .*",
     "how_heard"),
    # The survey questions.
    (r"(?:what is your |how do you identify )?gender(?: identity)?"
     r"|i identify my gender as", "gender"),
    (r"(?:what is your |how do you identify )?(?:race|ethnicity|race ethnicity"
     r"|racial ethnic background)", "ethnicity"),
    (r"are you hispanic(?: or)? latino|hispanic ethnicity", "hispanic"),
    (r"(?:.*)?veteran ?status", "veteran"),
    (r"disability ?status|do you (?:have|identify as having) a disability",
     "disability"),
]

# Anything about who he is. Answered only from his own details.
_PERSONAL = re.compile(
    r"\b(?:gender|sex|race|racial|ethnic\w*|hispanic|latino|latinx|veteran|"
    r"military|disabilit\w*|disabled|impairment|orientation|lgbt\w*|"
    r"transgender|religio\w*|age (?:group|range)|how old|date of birth|"
    r"pronouns?|marital|pregnan\w*|indigenous|visible minority|"
    r"communities you belong|accommodations?|adjustments)\b", re.I)

# A signature, a promise or a legal statement is his to give.
_LEGAL = re.compile(
    r"\b(?:i (?:agree|consent|certify|confirm|acknowledge|understand|accept)|"
    r"consent|acknowledg\w*|privacy|personal data|terms|policy|"
    r"non-?compete|agreement between|background check|criminal|convict\w*|"
    r"export control|citizen\w*|nationalit\w*|signature|"
    r"please note that you will not|are you (?:a )?human|"
    r"non-?solicit\w*|affiliation)\b", re.I)

_PERMIT = re.compile(
    r"\b(?:authori[sz]ed to work|work authori[sz]ation|eligible to work|"
    r"legally (?:eligible|entitled|authori[sz]ed)|right to work|"
    r"entitled to work|permitted to work)\b", re.I)
# "Eligible to work in Canada without sponsorship?" is yes for someone who may
# work here and needs no sponsor: the opposite of a question about needing one.
_WITHOUT = re.compile(r"\bwithout\b[^.?]{0,60}\b(?:sponsor\w*|visa|permit)\b", re.I)
_SPONSOR = re.compile(r"\bsponsor(?:ship|ed)?\b|\bwork (?:visa|permit)\b|"
                      r"\bvisa\b", re.I)
_CANADA = re.compile(r"\bcanad(?:a|ian)\b", re.I)
_ELSEWHERE = re.compile(
    r"\bU\.?S\.?(?:A\.?)?\b|\bUnited (?:States|Kingdom)\b|\bAmerica\b|"
    r"\bUK\b|\bEU\b|\bEurope\w*\b")


def is_personal(q: dict) -> bool:
    return bool(q.get("survey")) or bool(_PERSONAL.search(q.get("label") or ""))


def is_legal(q: dict) -> bool:
    text = " ".join([q.get("label") or ""] + (q.get("options") or [])[:3])
    return bool(_LEGAL.search(text))


def key_for(q: dict, in_canada: bool) -> str:
    """Which of his details answers this question, or ""."""
    label = q.get("label") or ""
    if _SPONSOR.search(label) or _PERMIT.search(label):
        # His answer is about Canada, so it only answers a question about
        # Canada. The question naming no country means the job's own.
        if _ELSEWHERE.search(label) and not _CANADA.search(label):
            return ""
        if not (_CANADA.search(label) or in_canada):
            return ""
        if _WITHOUT.search(label):
            return "free_to_work"
        return ("sponsorship_canada" if _SPONSOR.search(label)
                else "authorized_canada")
    plain = norm(re.sub(r"\((?:optional|required)\)", "", label, flags=re.I))
    for pattern, key in _EXACT:
        if re.fullmatch(pattern, plain):
            return key
    return ""


def value_of(key: str, details: Dict[str, str]) -> str:
    if key == "address_any":         # settled by the form, in answers.resolve
        return str(details.get("address") or "")
    if key == "full_name":
        parts = [details.get("first_name", ""), details.get("last_name", "")]
        return " ".join(p for p in parts if p) if all(parts) else ""
    if key == "free_to_work":
        may, needs = (norm(details.get(k, ""))
                      for k in ("authorized_canada", "sponsorship_canada"))
        if "no" == may or "yes" == needs:
            return "No"
        return "Yes" if (may, needs) == ("yes", "no") else ""
    if key == "job_current":
        return ("Current role" if norm(details.get("job_end", "")) == "present"
                else "")
    part = re.fullmatch(r"(start|end)_(month|year)", key)
    if part:
        from .forms import MONTHS
        said = str(details.get(f"job_{part.group(1)}") or "")
        if part.group(2) == "year":
            m = re.search(r"\b(?:19|20)\d\d\b", said)
            return m.group(0) if m else ""
        word = re.match(r"\s*([A-Za-z]{3})", said)
        return next((m for m in MONTHS if word
                     and m[:3].lower() == word.group(1).lower()), "")
    return str(details.get(key) or "")


# Two ways of writing one thing, on lists that offer only one of them.
_SAME = [{"british columbia", "bc", "british columbia canada", "bc canada"},
         {"canada", "canada 1"},
         {"he him his", "he him"}, {"she her hers", "she her"},
         {"they them theirs", "they them"},
         {"male", "man"}, {"female", "woman"}]


def pick(options: List[str], answer: str) -> Optional[str]:
    """The option that says exactly this, or None. Never the nearest one."""
    want = norm(answer)
    if not want:
        return None
    by = {}
    for o in options:
        by.setdefault(norm(o), o)
    if want in by:
        return by[want]
    for group in _SAME:
        if want in group:
            for name in group:
                if name in by:
                    return by[name]
    if want in ("yes", "no"):
        # "No, I do not need sponsorship" is a no, but only when it is the
        # one option that is. One form offers six different yeses.
        hits = [o for o in options if norm(o).split(" ")[:1] == [want]]
        if len(hits) == 1:
            return hits[0]
    return None

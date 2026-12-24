"""Form readers for BambooHR, Workable, Lever, JazzHR, Rippling and
SmartRecruiters. `forms.py` has Greenhouse, Ashby and the shared parts.

Shapes checked in a browser on 2026-12-24. BambooHR, Workable and Rippling
return the form as JSON, Lever and JazzHR write it into the page, and
SmartRecruiters shows the same first page to everyone and its own questions
after that.

Workday has no reader. It wants an account and a password before it shows a
form, and those are his to make and type.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import Dict, List, Optional

from .forms import Form, Question, _text
from .models import Posting

BAMBOO = "https://{org}.bamboohr.com/careers/{job_id}"
WORKABLE_API = "https://apply.workable.com/api/v1/jobs/{job_id}/form"
WORKABLE = "https://apply.workable.com/{org}/j/{job_id}/apply/"
LEVER = "https://jobs.lever.co/{org}/{job_id}/apply"
RIPPLING_API = ("https://api.rippling.com/platform/api/ats/v1/board/"
                "{org}/jobs/{job_id}")
RIPPLING = "https://ats.rippling.com/{org}/jobs/{job_id}/apply"
SMART_API = "https://api.smartrecruiters.com/v1/companies/{org}/postings/{job_id}"
SMART = ("https://jobs.smartrecruiters.com/oneclick-ui/company/{org}/"
         "publication/{uuid}")


def _get(session, url: str, **kw):
    from .fetch import _request
    return _request(session, "GET", url, **kw)


# --------------------------------------------------------------------------- #
# BambooHR
# --------------------------------------------------------------------------- #

# The data says "BC" where the page's own list says "British Columbia".
PROVINCES = {"AB": "Alberta", "BC": "British Columbia", "MB": "Manitoba",
             "NB": "New Brunswick", "NL": "Newfoundland and Labrador",
             "NS": "Nova Scotia", "NT": "Northwest Territories",
             "NU": "Nunavut", "ON": "Ontario", "PE": "Prince Edward Island",
             "QC": "Quebec", "SK": "Saskatchewan", "YT": "Yukon"}
# field in the data -> what the page calls it
_BAMBOO_NAMES = {"streetAddress": "streetAddress.value", "city": "city.value",
                 "state": "state.value", "zip": "zip.value",
                 "countryId": "countryId.value"}
_BAMBOO_KINDS = {"yes_no": "yesno", "multi": "select", "checkbox": "multi",
                 "long": "long", "short": "short", "file": "file"}


def parse_bamboo(fields: dict) -> List[Question]:
    out: List[Question] = []
    for key, f in fields.items():
        if key == "customQuestions":
            for q in f or []:
                kind = str(q.get("type") or "")
                out.append(Question(
                    id=f"customQuestionAnswers.{kind}_{q.get('id')}",
                    label=_text(q.get("question")),
                    kind=_BAMBOO_KINDS.get(kind, "short"),
                    required=bool(q.get("isRequired")),
                    options=[_text(str(o.get("option") or ""))
                             for o in q.get("options") or []]))
            continue
        if not isinstance(f, dict) or not f.get("label"):
            continue
        options = [str(o.get("text") or "") for o in f.get("options") or []]
        if key == "state":
            options = [PROVINCES.get(o, o) for o in options]
        kind = ("file" if key.endswith("FileId") else
                "date" if key == "dateAvailable" else
                "select" if options else "short")
        out.append(Question(
            id=_BAMBOO_NAMES.get(key, key), label=_text(f["label"]), kind=kind,
            required=bool(f.get("isRequired")), options=options,
            survey=key in ("genderId", "ethnicityId", "veteranStatusId",
                           "disabilityId")))
    return out


def bamboo(posting: Posting, session) -> Form:
    url = BAMBOO.format(org=posting.org, job_id=posting.external_id)
    data = _get(session, url + "/detail").json()
    fields = (data.get("result") or {}).get("formFields") or {}
    return Form(source="bamboohr", url=url, questions=parse_bamboo(fields))


# --------------------------------------------------------------------------- #
# Workable
# --------------------------------------------------------------------------- #

_WORKABLE_KINDS = {"text": "short", "email": "short", "phone": "short",
                   "number": "short", "url": "short", "date": "date",
                   "paragraph": "long", "file": "file", "boolean": "yesno",
                   "dropdown": "select", "multiple": "multi"}


def parse_workable(sections: list) -> List[Question]:
    out: List[Question] = []
    for section in sections:
        for f in section.get("fields") or []:
            kind = _WORKABLE_KINDS.get(f.get("type"))
            if f.get("type") == "group":
                # Education and work history open their own little form.
                if not f.get("required"):
                    continue
                kind = "group"
            choices = f.get("choices") or f.get("options") or []
            if kind is None:
                kind = "select" if choices else "short"
            if kind == "select" and f.get("multiple"):
                kind = "multi"
            out.append(Question(
                id=str(f.get("id") or ""), label=_text(f.get("label")),
                kind=kind, required=bool(f.get("required")),
                options=[_text(str((c.get("body") or c.get("label") or c.get("name")
                                    or "") if isinstance(c, dict) else c))
                         for c in choices],
                help=_text(f.get("helper") or "")[:600],
                max_chars=int(f.get("maxLength") or 0)
                if kind == "short" else 0, number=f.get("type") == "number"))
    return out


def workable(posting: Posting, session) -> Form:
    data = _get(session, WORKABLE_API.format(job_id=posting.external_id)).json()
    return Form(source="workable", url=WORKABLE.format(
        org=posting.org, job_id=posting.external_id),
        questions=parse_workable(data if isinstance(data, list) else []))


# --------------------------------------------------------------------------- #
# Rippling
# --------------------------------------------------------------------------- #

_RIPPLING_BASIC = {"SHORT_ANSWER": "short", "PHONE_NUMBER": "short",
                   "PRONOUN": "select", "FILE": "file", "LONG_ANSWER": "long"}


def parse_rippling(application: dict) -> List[Question]:
    out: List[Question] = []
    for f in application.get("basicQuestions") or []:
        name = str(f.get("oid") or "")
        out.append(Question(
            id=name, label=_text(f.get("title")),
            kind="place" if name == "location" else
            _RIPPLING_BASIC.get(f.get("fieldType"), "short"),
            required=bool(f.get("required"))))
    for block in application.get("additionalQuestions") or []:
        for q in (block.get("form") or {}).get("questions") or []:
            options = [_text(str(c)) for c in q.get("strChoices") or []]
            kind = str(q.get("questionType") or "")
            out.append(Question(
                id=f"customQuestions.{block.get('id')}.{q.get('uniqueKey')}",
                label=_text(q.get("title")),
                kind=("multi" if "MULTI" in kind else "select") if options else
                "long" if re.search(r"LONG|PARAGRAPH", kind) else
                "file" if "FILE" in kind else "short",
                required=bool(q.get("isRequired")), options=options,
                help=_text(q.get("description") or "")[:600]))
    return out


def rippling(posting: Posting, session) -> Form:
    data = _get(session, RIPPLING_API.format(
        org=posting.org, job_id=posting.external_id)).json() or {}
    return Form(source="rippling", url=RIPPLING.format(
        org=posting.org, job_id=posting.external_id),
        questions=parse_rippling(data.get("activeJobApplication") or {}))


# --------------------------------------------------------------------------- #
# Lever and JazzHR write the form into the page
# --------------------------------------------------------------------------- #

class Node:
    def __init__(self, tag: str = "", attrs: Optional[dict] = None):
        self.tag, self.attrs, self.kids = tag, attrs or {}, []

    def all(self, test) -> List["Node"]:
        out = []
        for k in self.kids:
            if isinstance(k, Node):
                if test(k):
                    out.append(k)
                out += k.all(test)
        return out

    def has(self, name: str) -> bool:
        return name in (self.attrs.get("class") or "").split()

    @property
    def text(self) -> str:
        return re.sub(r"\s+", " ", "".join(
            k.text if isinstance(k, Node) else k for k in self.kids)).strip()


class _Tree(HTMLParser):
    VOID = {"br", "img", "hr", "input", "meta", "link", "source", "wbr"}

    def __init__(self):
        super().__init__()
        self.root = Node()
        self.open = [self.root]

    def handle_starttag(self, tag, attrs):
        node = Node(tag, {k: v or "" for k, v in attrs})
        self.open[-1].kids.append(node)
        if tag not in self.VOID:
            self.open.append(node)

    def handle_endtag(self, tag):
        # A stray or missing end tag must not swallow the rest of the page.
        for i in range(len(self.open) - 1, 0, -1):
            if self.open[i].tag == tag:
                del self.open[i:]
                return

    def handle_data(self, data):
        self.open[-1].kids.append(data)


def tree(page: str) -> Node:
    t = _Tree()
    t.feed(page)
    return t.root


_FIELDS = ("input", "select", "textarea")


def _choices(select: Node) -> List[str]:
    options = select.all(lambda n: n.tag == "option")
    return [o.text for o in options
            if o.text and (o.attrs.get("value", o.text) or "") != ""
            and not re.match(r"^\W*(?:select|choose|no answer)\b", o.text, re.I)]


def _kind_of(node: Node) -> str:
    if node.tag != "input":
        return "long" if node.tag == "textarea" else "select"
    return {"file": "file", "radio": "select", "checkbox": "multi",
            "date": "date"}.get(node.attrs.get("type", "text"), "short")


def parse_lever(page: str) -> List[Question]:
    out: List[Question] = []
    for block in tree(page).all(lambda n: n.has("application-question")):
        fields = [n for n in block.all(lambda n: n.tag in _FIELDS)
                  if n.attrs.get("type") != "hidden" and n.attrs.get("name")]
        labels = block.all(lambda n: n.has("application-label"))
        if not fields or not labels:
            continue
        first, name = fields[0], fields[0].attrs["name"]
        texts = labels[0].all(lambda n: n.has("text")) or labels
        said = texts[0].text
        kind = "place" if name == "location" else _kind_of(first)
        notes = [n.text for n in block.all(lambda n: n.has("description"))]
        out.append(Question(
            id=name, label=said.replace("\u2731", "").strip(), kind=kind,
            required="\u2731" in labels[0].text or "required" in first.attrs,
            options=_choices(first) if first.tag == "select" else
            [f.attrs.get("value", "") for f in fields]
            if kind in ("select", "multi") else [],
            help=" ".join(notes)[:600],
            survey=name.startswith(("eeo[", "surveysResponses["))))
    return out


def lever(posting: Posting, session) -> Form:
    url = LEVER.format(org=posting.org, job_id=posting.external_id)
    page = _get(session, url, headers={"Accept": "text/html"}).text
    return Form(source="lever", url=url, questions=parse_lever(page))


# One label covers four boxes: "Address".
_JAZZ_ADDRESS = {"resumator-address-value": "Street address",
                 "resumator-city-value": "City",
                 "resumator-state-value": "Province",
                 "resumator-postal-value": "Postal code"}
_JAZZ_SKIP = ("resumator-resumetext-value", "resumator-xml-value",
              "g-recaptcha-response")


def parse_jazz(page: str) -> List[Question]:
    root = tree(page)
    forms = root.all(lambda n: n.attrs.get("id") == "resumator-application-form")
    if not forms:
        return []
    labels = {n.attrs.get("for"): n.text
              for n in forms[0].all(lambda n: n.tag == "label")}
    out: Dict[str, Question] = {}
    for n in forms[0].all(lambda n: n.tag in _FIELDS):
        name = n.attrs.get("name") or ""
        if (not name or name in _JAZZ_SKIP
                or n.attrs.get("type") in ("hidden", "submit")):
            continue
        if name in out:                          # one more choice of a group
            out[name].options.append(n.attrs.get("value", ""))
            continue
        said = labels.get(n.attrs.get("id"), "")
        kind = _kind_of(n)
        out[name] = Question(
            id=name, label=(_JAZZ_ADDRESS.get(name) or said.rstrip("* ")
                            or name),
            kind=kind, required=said.endswith("*"),
            options=_choices(n) if n.tag == "select" else
            [n.attrs.get("value", "")] if kind in ("select", "multi") else [])
    return list(out.values())


def jazz(posting: Posting, session) -> Form:
    page = _get(session, posting.url, headers={"Accept": "text/html"}).text
    return Form(source="jazzhr", url=posting.url, questions=parse_jazz(page))


# --------------------------------------------------------------------------- #
# SmartRecruiters
# --------------------------------------------------------------------------- #

def smart(posting: Posting, session) -> Form:
    """The first page only. "Next" leads to the company's own questions, which
    are not published anywhere, so those stay his."""
    data = _get(session, SMART_API.format(
        org=posting.org, job_id=posting.external_id)).json()
    company = str((data.get("company") or {}).get("identifier") or posting.org)
    rows = [("first-name-input", "First name", "short", True),
            ("last-name-input", "Last name", "short", True),
            ("email-input", "Email", "short", True),
            ("confirm-email-input", "Confirm your email", "short", True),
            ("City", "City", "place", True),
            ("Phone number", "Phone number", "short", False),
            ("linkedin-input", "LinkedIn", "short", False),
            ("website-input", "Website", "short", False),
            ("resume", "Resume", "file", True)]
    return Form(source="smartrecruiters",
                url=SMART.format(org=company, uuid=data["uuid"]),
                questions=[Question(i, label, k, r) for i, label, k, r in rows],
                note="Only the first page can be filled in. Press Next and "
                     "answer the rest yourself.")


READERS = {"bamboohr": bamboo, "workable": workable, "lever": lever,
           "jazzhr": jazz, "rippling": rippling, "smartrecruiters": smart}

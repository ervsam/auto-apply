"""Read a posting's application form without opening a browser.

Greenhouse returns the questions with the posting when asked. Ashby's public
job API leaves them out, but its own application page loads them with one
request that needs no sign-in, so that request is what is used here. Checked on
2026-12-24 against 8 Greenhouse and 4 Ashby forms. The other systems are in
`formsites.py`.

Reading only. Filling is `fill.py`, and neither ever submits.
"""

from __future__ import annotations

import html
import re
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional

import requests

from .models import Posting

GREENHOUSE_JOB = ("https://boards-api.greenhouse.io/v1/boards/{org}/jobs/"
                  "{job_id}?questions=true")
# Works for every company, including those whose posting link goes to their own
# careers site.
GREENHOUSE_FORM = "https://job-boards.greenhouse.io/embed/job_app?for={org}&token={job_id}"
ASHBY_API = "https://jobs.ashbyhq.com/api/non-user-graphql?op=ApiJobPosting"
ASHBY_FORM = "https://jobs.ashbyhq.com/{org}/{job_id}/application"
ASHBY_QUERY = """query ApiJobPosting($organizationHostedJobsPageName: String!, $jobPostingId: String!) {
  jobPosting(organizationHostedJobsPageName: $organizationHostedJobsPageName, jobPostingId: $jobPostingId) {
    id title
    applicationForm { id sections { title fieldEntries { id field descriptionHtml isRequired } } }
    surveyForms { id sections { title fieldEntries { id field descriptionHtml isRequired } } }
  }
}"""

SUPPORTED = ("greenhouse", "ashby", "bamboohr", "workable", "lever", "jazzhr",
             "rippling", "smartrecruiters")

# What a question takes. "short" is one line, "long" a box, "yesno" two
# buttons, "place" a box that looks the place up as you type.
# "date" takes only a real date.
KINDS = ("short", "long", "select", "multi", "yesno", "place", "file", "date",
         "group")


@dataclass
class Question:
    id: str                          # how the page names the field
    label: str
    kind: str
    required: bool = False
    options: List[str] = field(default_factory=list)
    help: str = ""
    max_chars: int = 0               # 0 when the form sets no limit
    survey: bool = False             # the voluntary questions about yourself
    maybe: bool = False              # the page may not show it
    number: bool = False             # takes digits and nothing else


@dataclass
class Form:
    source: str = ""
    url: str = ""
    questions: List[Question] = field(default_factory=list)
    closed: bool = False
    error: str = ""
    note: str = ""                   # something he should know about this form

    @property
    def ok(self) -> bool:
        return bool(self.questions) and not self.error

    def to_dict(self) -> dict:
        return asdict(self)


def _text(raw: str) -> str:
    text = re.sub(r"</(?:p|li|div)>|<br ?/?>", "\n", raw or "")
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    return re.sub(r"\s*\n\s*", "\n", re.sub(r"[ \t\xa0]+", " ", text)).strip()


# --------------------------------------------------------------------------- #
# Greenhouse
# --------------------------------------------------------------------------- #

_GH_KINDS = {"input_text": "short", "textarea": "long", "input_file": "file",
             "multi_value_single_select": "select",
             "multi_value_multi_select": "multi"}

# The page cuts a one-line answer at this many characters without saying so.
GREENHOUSE_LINE = 255


# Raise this when a reader learns to see more, and every form on file is read
# again. Reading is free, and drafts and his own answers are kept.
VERSION = 3

# The same ten on all four boards checked on 2026-12-24.
DEGREES = ["High School", "Associate's Degree", "Bachelor's Degree",
           "Master's Degree", "Master of Business Administration (M.B.A.)",
           "Juris Doctor (J.D.)", "Doctor of Medicine (M.D.)",
           "Doctor of Philosophy (Ph.D.)", "Engineer's Degree", "Other"]
MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]


def history_questions(payload: dict) -> List[Question]:
    """Education and work history, which Greenhouse keeps out of "questions".

    The posting only carries a word, "education_required" or "_optional", and
    the page draws fixed fields for it. The first version read "questions"
    alone and missed the section on 6 of 25 forms.
    """
    out: List[Question] = []
    education = str(payload.get("education") or "")
    if education.startswith("education_") and "hidden" not in education:
        must = education == "education_required"
        out += [Question("school--0", "School", "select", must),
                Question("degree--0", "Degree", "select", must, list(DEGREES)),
                Question("discipline--0", "Discipline", "select", maybe=True),
                # Drawn only after "Add another" is pressed.
                Question("school--1", "Second school", "select"),
                Question("degree--1", "Second degree", "select",
                         options=list(DEGREES)),
                Question("discipline--1", "Second discipline", "select",
                         maybe=True)]
    work = str(payload.get("employment") or "")
    if work.startswith("employment_") and "hidden" not in work:
        must = work == "employment_required"
        out += [Question("company-name-0", "Company name", "short", must),
                Question("title-0", "Job title", "short", must),
                Question("current-role-0", "Is this your current role?", "multi",
                         options=["Current role"], maybe=True)]
        for end in ("start", "end"):
            out += [Question(f"{end}-date-month-0", f"{end.title()} date month",
                             "select", must, list(MONTHS)),
                    Question(f"{end}-date-year-0", f"{end.title()} date year",
                             "short", must)]
    return out


def parse_greenhouse(payload: dict) -> List[Question]:
    out: List[Question] = []

    def add(q: dict, survey: bool = False) -> None:
        for f in q.get("fields") or []:
            kind = _GH_KINDS.get(f.get("type"))
            if kind is None:                     # a hidden latitude, say
                continue
            name = f.get("name") or ""
            if kind == "long" and name in ("resume_text", "cover_letter_text"):
                continue                         # the file is attached instead
            if name == "location":
                kind, name = "place", "candidate-location"
            out.append(Question(
                id=name, label=_text(q.get("label")), kind=kind,
                required=bool(q.get("required")),
                options=[_text(str(v.get("label") or ""))
                         for v in f.get("values") or []],
                help=_text(q.get("description") or "")[:600],
                max_chars=GREENHOUSE_LINE if kind == "short" else 0,
                survey=survey))

    for q in payload.get("questions") or []:
        add(q)
    for q in payload.get("location_questions") or []:
        add(q)
    for block in payload.get("compliance") or []:
        for q in block.get("questions") or []:
            add(q, survey=True)
    demo = payload.get("demographic_questions") or {}
    for q in demo.get("questions") or []:
        multi = "multi_select" in str(q.get("type")) or \
            "multi_value_multi" in str(q.get("type"))
        out.append(Question(
            id=str(q.get("id")), label=_text(q.get("label")),
            kind="multi" if multi else "select",
            required=bool(q.get("required")),
            options=[_text(str(a.get("label") or ""))
                     for a in q.get("answer_options") or []], survey=True))
    return out + history_questions(payload)


def _greenhouse(posting: Posting, session) -> Form:
    from .fetch import _request
    form = Form(source="greenhouse", url=GREENHOUSE_FORM.format(
        org=posting.org, job_id=posting.external_id))
    payload = _request(session, "GET", GREENHOUSE_JOB.format(
        org=posting.org, job_id=posting.external_id)).json()
    form.questions = parse_greenhouse(payload)
    return form


# --------------------------------------------------------------------------- #
# Ashby
# --------------------------------------------------------------------------- #

_ASHBY_KINDS = {"String": "short", "Email": "short", "Phone": "short",
                "Url": "short", "SocialLink": "short", "Number": "short",
                "Score": "short", "Date": "short", "LongText": "long",
                "File": "file", "Boolean": "yesno", "ValueSelect": "select",
                "MultiValueSelect": "multi", "Location": "place"}


def parse_ashby(job: dict) -> List[Question]:
    out: List[Question] = []
    blocks = [(job.get("applicationForm") or {}, False)]
    blocks += [(f, True) for f in job.get("surveyForms") or []]
    for block, survey in blocks:
        for section in block.get("sections") or []:
            for entry in section.get("fieldEntries") or []:
                f = entry.get("field") or {}
                if f.get("isDeactivated"):
                    continue
                kind = _ASHBY_KINDS.get(f.get("type"), "short")
                out.append(Question(
                    id=f.get("path") or "", label=_text(f.get("title")),
                    kind=kind, required=bool(entry.get("isRequired")),
                    options=[_text(str(v.get("label") or ""))
                             for v in f.get("selectableValues") or []],
                    help=_text(entry.get("descriptionHtml") or "")[:600],
                    survey=survey))
    return out


def _ashby(posting: Posting, session) -> Form:
    from .fetch import _request
    form = Form(source="ashby", url=ASHBY_FORM.format(
        org=posting.org, job_id=posting.external_id))
    data = _request(session, "POST", ASHBY_API, json={
        "operationName": "ApiJobPosting", "query": ASHBY_QUERY,
        "variables": {"organizationHostedJobsPageName": posting.org,
                      "jobPostingId": posting.external_id}}).json()
    if data.get("errors"):
        form.error = "Ashby changed how its form is read"
        return form
    job = (data.get("data") or {}).get("jobPosting")
    if not job:                                  # a taken-down job answers null
        form.closed, form.error = True, "the posting is no longer on the site"
        return form
    form.questions = parse_ashby(job)
    return form


READERS: Dict[str, object] = {"greenhouse": _greenhouse, "ashby": _ashby}


def read(posting: Posting, session=None) -> Form:
    """One posting's form. Never raises: a failure is in `error`."""
    from .formsites import READERS as more
    reader = READERS.get(posting.source) or more.get(posting.source)
    if reader is None:
        return Form(source=posting.source, url=posting.url,
                    error=f"no form reader for {posting.source} yet")
    if session is None:
        from .fetch import _session
        session = _session()
    try:
        form = reader(posting, session)
    except requests.HTTPError as exc:
        code = exc.response.status_code if exc.response is not None else 0
        gone = code in (404, 410)
        return Form(source=posting.source, url=posting.url, closed=gone,
                    error="the posting is no longer on the site" if gone
                    else f"HTTP {code}")
    except (requests.RequestException, ValueError, KeyError, TypeError,
            AttributeError) as exc:
        return Form(source=posting.source, url=posting.url,
                    error=f"could not read the form ({type(exc).__name__})")
    if not form.questions and not form.error:
        form.error = "the form came back empty"
    return form

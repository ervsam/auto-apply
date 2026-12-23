"""Posting bodies.

The gates need the posting text, which the board index endpoints mostly do not
carry. Every shape here was verified against a live response on 2026-11-27.

  ashby       descriptionPlain is already in the board payload   free
  lever       descriptionPlain is already in the board payload   free
  greenhouse  GET /v1/boards/<org>/jobs/<id> -> content          one request
  workday     GET <cxs path><externalPath> -> jobDescription     one request
  bamboohr    GET /careers/<id>/detail -> description            one request
  smartrecruiters GET /v1/companies/<id>/postings/<id> -> jobAd   one request
  rippling    GET <board>/jobs/<uuid> -> description.{company,role}  one request
  workable    description is already in the board payload         free
  jazzhr      GET the job page -> #job-description               one request
  breezy      no JSON detail endpoint found                      unsupported

Several of those requests pay for themselves beyond the text. Workday's detail
carries `startDate`, a real date in place of "Posted 30+ Days Ago", and a
country descriptor. BambooHR's carries `datePosted` and `minimumExperience`,
where the index had no date at all. Rippling's is the same story -- its board
index has no date field whatsoever and the detail has `createdOn` -- and it
also returns the application form's own questions, which is where a years
filter often hides.

SmartRecruiters and Rippling were added on 2026-12-08, after their fetchers
had been shipping postings that the gates could not read: a source missing
from FETCHERS here produces a Description with no text, and a posting with no
text is skipped before the model ever sees it. Adding a board fetcher without
adding its body fetcher sources roles into a dead end.

Bodies are cached on disk by posting key. Re-running the gates while tuning a
rule then costs nothing, which is the difference between a rule you measure and
a rule you guess at.
"""

from __future__ import annotations

import html
import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Optional

import requests

from .models import Posting

log = logging.getLogger(__name__)

GREENHOUSE_JOB = "https://boards-api.greenhouse.io/v1/boards/{org}/jobs/{job_id}"
BAMBOOHR_DETAIL = "https://{org}.bamboohr.com/careers/{job_id}/detail"
SMARTRECRUITERS_POSTING = ("https://api.smartrecruiters.com/v1/companies/"
                           "{org}/postings/{job_id}")
RIPPLING_JOB = ("https://api.rippling.com/platform/api/ats/v1/board/"
                "{org}/jobs/{job_id}")

FREE_SOURCES = ("ashby", "lever", "workable")
FETCHED_SOURCES = ("greenhouse", "workday", "bamboohr", "smartrecruiters",
                   "rippling", "jazzhr")
UNSUPPORTED_SOURCES = ("breezy",)

PAUSE = {"workday": 2.5, "greenhouse": 0.2, "bamboohr": 0.5,
         "smartrecruiters": 0.3, "rippling": 0.3}

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"[ \t]+")
_BLANKS = re.compile(r"\n{3,}")


def html_to_text(raw: str) -> str:
    """Strip markup to readable text, keeping line structure.

    Greenhouse double-escapes its content, so entities are unescaped twice.
    Line breaks are preserved because `required_section` splits on headings.
    """
    if not raw:
        return ""
    s = html.unescape(html.unescape(raw))
    s = re.sub(r"<(?:br|/p|/div|/li|/h[1-6])\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"<li[^>]*>", "\n- ", s, flags=re.I)
    s = _TAG.sub(" ", s)
    s = _WS.sub(" ", s)
    s = "\n".join(line.strip() for line in s.splitlines())
    return _BLANKS.sub("\n\n", s).strip()


@dataclass
class Description:
    text: str = ""
    posted_at: Optional[datetime] = None   # a real date, where the detail gives one
    country: str = ""
    min_experience: str = ""
    source: str = ""                       # "payload" | "fetched" | "cache" | ""
    error: str = ""

    @property
    def ok(self) -> bool:
        return bool(self.text)


def _parse_date(value) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value)).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _parse_offset_date(value) -> Optional[datetime]:
    """Like `_parse_date`, but keeps an offset the string already carries.

    Rippling sends "2026-12-02T11:25:30.016000-08:00". Forcing UTC on that
    would move the posting eight hours later than it was published.
    """
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# --------------------------------------------------------------------------- #
# Per source
# --------------------------------------------------------------------------- #

def _from_payload(posting: Posting) -> Description:
    """Ashby and Lever both ship the body in the board response."""
    raw = posting.raw or {}
    text = raw.get("descriptionPlain") or ""
    if not text:
        text = html_to_text(raw.get("descriptionHtml") or "")
    if not text and posting.source == "workable":
        text = html_to_text(raw.get("description") or "")
    if not text and posting.source == "lever":
        # Lever splits the body: the opening paragraph, the bulleted lists and
        # the closing notes are three separate fields.
        parts = [raw.get("descriptionBodyPlain") or raw.get("descriptionPlain") or ""]
        for block in raw.get("lists") or []:
            parts.append(html_to_text(block.get("text") or ""))
            parts.append(html_to_text(block.get("content") or ""))
        parts.append(raw.get("additionalPlain") or "")
        text = "\n\n".join(p for p in parts if p)
    return Description(text=text.strip(), source="payload" if text else "")


def _greenhouse(posting: Posting, session) -> Description:
    from .fetch import _request
    payload = _request(session, "GET",
                       GREENHOUSE_JOB.format(org=posting.org, job_id=posting.external_id)).json()
    return Description(text=html_to_text(payload.get("content") or ""),
                       posted_at=None, source="fetched")


def _workday(posting: Posting, session) -> Description:
    """The detail endpoint is the board path plus the posting's externalPath."""
    from .fetch import _request
    path = (posting.raw or {}).get("externalPath") or ""
    host, site = posting.raw.get("_host"), posting.raw.get("_site")
    if not (path and host and site):
        return Description(error="missing externalPath/host/site")
    # One refusal ends the day for this company here too.
    refused = vars(session).setdefault("_workday_refused", set())
    if posting.org in refused:
        return Description(error="workday refused earlier in this run")
    url = f"https://{host}/wday/cxs/{posting.org}/{site}{path}"
    try:
        answer = _request(session, "GET", url, retries=0)
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code == 429:
            refused.add(posting.org)
        raise
    info = (answer.json() or {}).get("jobPostingInfo") or {}
    return Description(
        text=html_to_text(info.get("jobDescription") or ""),
        posted_at=_parse_date(info.get("startDate")),
        country=((info.get("country") or {}).get("descriptor") or ""),
        source="fetched",
    )


def _bamboohr(posting: Posting, session) -> Description:
    from .fetch import _request
    payload = _request(session, "GET", BAMBOOHR_DETAIL.format(
        org=posting.org, job_id=posting.external_id)).json()
    opening = ((payload or {}).get("result") or {}).get("jobOpening") or {}
    return Description(
        text=html_to_text(opening.get("description") or ""),
        posted_at=_parse_date(opening.get("datePosted")),
        country=((opening.get("atsLocation") or {}).get("country") or ""),
        min_experience=str(opening.get("minimumExperience") or ""),
        source="fetched",
    )


def _smartrecruiters(posting: Posting, session) -> Description:
    """The posting's job ad, which arrives as four titled HTML sections.

    The sections are kept in their published order with their own headings,
    because `required_section` splits the text on headings to find the
    qualifications -- flattening them would hide which list is which.
    """
    from .fetch import _request
    payload = _request(session, "GET", SMARTRECRUITERS_POSTING.format(
        org=posting.org, job_id=posting.external_id)).json() or {}
    sections = ((payload.get("jobAd") or {}).get("sections") or {})
    parts = []
    for key in ("companyDescription", "jobDescription", "qualifications",
                "additionalInformation"):
        block = sections.get(key) or {}
        body = html_to_text(block.get("text") or "")
        if body:
            parts.append(f"{block.get('title') or key}\n{body}")
    return Description(
        text="\n\n".join(parts).strip(),
        posted_at=_parse_date((payload.get("releasedDate") or "").replace("Z", "")),
        country=((payload.get("location") or {}).get("country") or "").upper(),
        min_experience=str((payload.get("experienceLevel") or {}).get("label") or ""),
        source="fetched",
    )


def _rippling(posting: Posting, session) -> Description:
    """`description.company` is the boilerplate, `description.role` the job.

    Both are HTML. The role half comes first here: the gates read the top of
    the text for the qualifications, and leading with three paragraphs about
    the company pushes them down.
    """
    from .fetch import _request
    payload = _request(session, "GET", RIPPLING_JOB.format(
        org=posting.org, job_id=posting.external_id)).json() or {}
    body = payload.get("description") or {}
    parts = [html_to_text(body.get("role") or ""),
             html_to_text(body.get("company") or "")]
    created = str(payload.get("createdOn") or "")
    return Description(
        text="\n\n".join(p for p in parts if p).strip(),
        # "2026-12-02T11:25:30.016000-08:00" -- a real offset, which
        # fromisoformat handles, so the tzinfo override must not clobber it.
        posted_at=_parse_offset_date(created),
        source="fetched",
    )


class _Element(HTMLParser):
    """The inner HTML of the element with one id."""

    VOID = {"br", "img", "hr", "input", "meta", "link"}

    def __init__(self, wanted: str):
        super().__init__(convert_charrefs=False)
        self.wanted, self.depth, self.parts = wanted, 0, []

    def handle_starttag(self, tag, attrs):
        if self.depth:
            self.parts.append(f"<{tag}>")
            self.depth += tag not in self.VOID
        elif dict(attrs).get("id") == self.wanted:
            self.depth = 1

    def handle_endtag(self, tag):
        if self.depth and tag not in self.VOID:
            self.depth -= 1
            if self.depth:
                self.parts.append(f"</{tag}>")

    def handle_data(self, data):
        if self.depth:
            self.parts.append(data)

    def handle_entityref(self, name):
        self.handle_data(f"&{name};")

    def handle_charref(self, name):
        self.handle_data(f"&#{name};")


def _jazzhr(posting: Posting, session) -> Description:
    from .fetch import _request
    page = _request(session, "GET", posting.url,
                    headers={"Accept": "text/html"}).text
    body = _Element("job-description")
    body.feed(page)
    posted = re.search(r'"datePosted"\s*:\s*"([\d-]+)"', page)
    return Description(text=html_to_text("".join(body.parts)),
                       posted_at=_parse_date(posted.group(1)) if posted else None,
                       source="fetched")


def _from_board(posting: Posting, session) -> Description:
    """A role from a GitHub list whose system ships text only with the board."""
    from .boards import Board
    from .fetch import FETCHERS as BOARDS
    held = vars(session).setdefault("_boards_read", {})
    key = (posting.source, posting.org)
    if key not in held:
        held[key] = BOARDS[posting.source](
            Board(token=posting.org, source=posting.source), session)
    for p in held[key]:
        if p.external_id.lower() == posting.external_id.lower():
            d = _from_payload(p)
            d.posted_at = p.updated_at
            return d
    return Description(error="no longer on the company's board")


FETCHERS = {"greenhouse": _greenhouse, "workday": _workday,
            "bamboohr": _bamboohr, "smartrecruiters": _smartrecruiters,
            "rippling": _rippling, "jazzhr": _jazzhr, "ashby": _from_board,
            "lever": _from_board, "workable": _from_board}


# --------------------------------------------------------------------------- #
# Cache + orchestration
# --------------------------------------------------------------------------- #

class Cache:
    """One JSON file per posting, keyed by source:org:id."""

    def __init__(self, directory: Path):
        self.dir = directory
        self.dir.mkdir(parents=True, exist_ok=True)
        self.hits = 0
        self.writes = 0

    def _path(self, posting: Posting) -> Path:
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", posting.key)[:180]
        return self.dir / f"{safe}.json"

    def get(self, posting: Posting) -> Optional[Description]:
        p = self._path(posting)
        if not p.exists():
            return None
        try:
            d = json.loads(p.read_text())
        except (ValueError, OSError):
            return None
        self.hits += 1
        return Description(text=d.get("text", ""), posted_at=_parse_date(d.get("posted_at")),
                           country=d.get("country", ""),
                           min_experience=d.get("min_experience", ""), source="cache")

    def put(self, posting: Posting, d: Description) -> None:
        if not d.ok:
            return
        self._path(posting).write_text(json.dumps({
            "text": d.text,
            "posted_at": d.posted_at.isoformat() if d.posted_at else None,
            "country": d.country, "min_experience": d.min_experience,
            "title": posting.title, "company": posting.company, "url": posting.url,
        }, indent=1))
        self.writes += 1


def describe(posting: Posting, session=None, cache: Optional[Cache] = None) -> Description:
    """One posting's body. Free sources never touch the network."""
    if posting.source in FREE_SOURCES:
        d = _from_payload(posting)
        if d.ok:
            return d
    if posting.source in UNSUPPORTED_SOURCES:
        return Description(error=f"{posting.source} has no JSON detail endpoint")
    if cache is not None:
        hit = cache.get(posting)
        if hit is not None:
            return hit
    fetcher = FETCHERS.get(posting.source)
    if fetcher is None:
        return Description(error=f"no description fetcher for '{posting.source}'")
    if session is None:
        from .fetch import _session
        session = _session()
    try:
        d = fetcher(posting, session)
    except requests.HTTPError as exc:
        code = exc.response.status_code if exc.response is not None else "?"
        return Description(error=f"HTTP {code}")
    except requests.RequestException as exc:
        return Description(error=f"{type(exc).__name__}")
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        return Description(error=f"bad payload: {type(exc).__name__}")
    if cache is not None:
        cache.put(posting, d)
    time.sleep(PAUSE.get(posting.source, 0.2))
    return d

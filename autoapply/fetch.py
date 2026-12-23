"""Board fetchers.

Every endpoint and field name here was verified against a live response on
2026-11-27 — Greenhouse and Ashby by hand earlier in the week, Lever,
BambooHR and Breezy through the browser, because the sandbox cannot reach
these hosts. Field access stays defensive anyway: a board that changes shape
should cost one company, not the whole run.

Date coverage differs by board, and ranking depends on it:
  greenhouse  updated_at     real recency
  ashby       updatedAt / publishedAt
  lever       createdAt      creation only, epoch millis — no update time
  breezy      published_date
  bamboohr    (none)         always undated, so always sorts last
  workday     postedOn       a human string ("Posted 8 Days Ago"), parsed back
                             to a date; "30+ Days Ago" is a floor, not a date
  smartrecruiters releasedDate   real recency, ISO-8601 with Z
  rippling    (none)         the board index carries no date; the detail
                             endpoint has createdOn, which `describe` reads
  workable    published_on   a date, no time
  jazzhr      (none)         the job page has datePosted, which `describe` reads
"""

from __future__ import annotations

import html
import logging
import re
import random
import time
from datetime import datetime, timedelta, timezone
from typing import Callable, Iterable, List, Optional, Tuple

import requests

from .boards import Board, LocationFilter, TitleFilter
from .models import Posting

log = logging.getLogger(__name__)

GREENHOUSE_BOARD = "https://boards-api.greenhouse.io/v1/boards/{org}/jobs"
GREENHOUSE_JOB = "https://boards-api.greenhouse.io/v1/boards/{org}/jobs/{job_id}"
ASHBY_BOARD = "https://api.ashbyhq.com/posting-api/job-board/{org}"
LEVER_BOARD = "https://api.lever.co/v0/postings/{org}?mode=json"
BREEZY_BOARD = "https://{org}.breezy.hr/json"
BAMBOOHR_BOARD = "https://{org}.bamboohr.com/careers/list"
WORKDAY_BOARD = "https://{host}/wday/cxs/{tenant}/{site}/jobs"
SMARTRECRUITERS_BOARD = ("https://api.smartrecruiters.com/v1/companies/{org}"
                         "/postings?limit={limit}&offset={offset}")
SMARTRECRUITERS_PROBE = "https://api.smartrecruiters.com/v1/companies/{org}/postings?limit=1"
RIPPLING_BOARD = "https://api.rippling.com/platform/api/ats/v1/board/{org}/jobs"

WORKABLE_BOARD = ("https://apply.workable.com/api/v1/widget/accounts/{org}"
                  "?details=true")
JAZZHR_BOARD = "https://{org}.applytojob.com/apply"

SMARTRECRUITERS_PAGE = 100       # the documented maximum, and it is honoured
SMARTRECRUITERS_MAX_PAGES = 10   # 1,000 postings from one company is plenty

WORKDAY_PAGE = 20        # the API rejects any larger limit with HTTP 400
# What to ask a company for. Its search is full text and ranks by relevance,
# so two pages of each is the useful end of the list.
WORKDAY_SEARCHES = ("machine learning", "AI engineer", "data scientist",
                    "software engineer", "software developer")
WORKDAY_SEARCH_PAGES = 2
# At or under this many Canadian jobs, reading them all costs three requests
# where searching costs five or more. Motorola had 26 on 2026-12-21; TD had
# 939 of its 1,810.
WORKDAY_READ_ALL = 60

# Every Workday tenant sits behind shared infrastructure, so the rate limit is
# effectively per-IP across all of them, not per-company. A first run at 0.25s
# between pages and no gap between tenants got 10 of 17 rate-limited.
WORKDAY_PAGE_PAUSE = 3.0    # between pages of one tenant; 1.0 until 22 Dec
# Workday rate-limits per IP across every tenant, not per tenant. On
# 2026-12-02, 11 of 17 tenants returned 429 on their first request and
# exhausted all three retries — 28s of backoff each, five minutes lost, and
# the boards still unfetched. The pause between tenants is what prevents
# that; the retries only pay for it afterwards.
WORKDAY_BOARD_PAUSE = 7.0   # between tenants
WORKDAY_JITTER = 2.0        # so repeated runs do not fall into the same rhythm
WORKDAY_PRIME_PAUSE = 0.8   # after the page load, before the first API call
WORKDAY_HOT_PAUSE = 12.0    # when the careers page itself returns 429
RETRY_STATUSES = (429, 500, 502, 503, 504)
MAX_RETRIES = 3
BACKOFF_BASE = 4.0          # seconds: 4, 8, 16
RATE_LIMITED_SOURCES = ("workday",)

TIMEOUT = 20
USER_AGENT = "auto-apply/0.2 (personal job search tool)"


def _session() -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
    return s


def _clear_cookies(session) -> None:
    """Empty the cookie jar, keeping the session itself.

    Replacing the session would work too, but the session is injected so the
    fetchers can be tested without a network, and swapping it out silently
    bypasses the fake.
    """
    jar = getattr(session, "cookies", None)
    if jar is not None and hasattr(jar, "clear"):
        jar.clear()


def _parse_dt(value) -> Optional[datetime]:
    """Accept ISO-8601 with Z, with offset, or epoch millis. Never raise."""
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value / 1000.0, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    s = str(value).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _request(session: requests.Session, method: str, url: str,
             retries: int | None = None, **kwargs):
    """One request with backoff on rate limiting and transient server errors.

    Honours Retry-After when the server sends it, since a server that tells you
    how long to wait should be believed over our own guess.
    """
    last = None
    retries = MAX_RETRIES if retries is None else retries
    for attempt in range(retries + 1):
        resp = session.request(method, url, timeout=TIMEOUT, **kwargs)
        if resp.status_code not in RETRY_STATUSES:
            resp.raise_for_status()
            return resp
        last = resp
        if attempt == retries:
            break
        wait = BACKOFF_BASE * (2 ** attempt)
        header = resp.headers.get("Retry-After")
        if header:
            try:
                wait = max(wait, float(header))
            except ValueError:
                pass
        log.info("  %s on %s — waiting %.0fs (attempt %d/%d)",
                 resp.status_code, url.split("/")[2], wait, attempt + 1, MAX_RETRIES)
        time.sleep(wait)
    last.raise_for_status()


def _get(session: requests.Session, url: str):
    return _request(session, "GET", url).json()


# --------------------------------------------------------------------------- #
# Fetchers
# --------------------------------------------------------------------------- #

def fetch_greenhouse(board: Board, session: requests.Session) -> List[Posting]:
    payload = _get(session, GREENHOUSE_BOARD.format(org=board.token))
    out = []
    for job in payload.get("jobs") or []:
        offices = job.get("offices") or []
        location = (job.get("location") or {}).get("name") or ""
        if not location and offices:
            location = offices[0].get("name") or ""
        departments = job.get("departments") or []
        out.append(Posting(
            source="greenhouse", org=board.token,
            company=board.display_name or job.get("company_name") or board.token,
            title=job.get("title") or "",
            url=job.get("absolute_url") or "",
            external_id=str(job.get("id") or ""),
            location=location,
            updated_at=_parse_dt(job.get("updated_at") or job.get("first_published")),
            department=(departments[0].get("name") if departments else "") or "",
            raw=job,
        ))
    return out


def fetch_ashby(board: Board, session: requests.Session) -> List[Posting]:
    payload = _get(session, ASHBY_BOARD.format(org=board.token))
    company = board.display_name or payload.get("organizationName") or board.token
    out = []
    for job in payload.get("jobs") or []:
        if job.get("isListed") is False:
            continue
        out.append(Posting(
            source="ashby", org=board.token, company=company,
            title=job.get("title") or "",
            url=job.get("jobUrl") or job.get("applyUrl") or "",
            external_id=str(job.get("id") or ""),
            location=job.get("location") or "",
            updated_at=_parse_dt(job.get("updatedAt") or job.get("publishedAt")),
            department=job.get("department") or job.get("team") or "",
            raw=job,
        ))
    return out


def fetch_lever(board: Board, session: requests.Session) -> List[Posting]:
    """Lever returns a bare array. Title is `text`; there is no update time."""
    payload = _get(session, LEVER_BOARD.format(org=board.token))
    out = []
    for job in payload or []:
        cats = job.get("categories") or {}
        out.append(Posting(
            source="lever", org=board.token,
            company=board.display_name or board.token,
            title=job.get("text") or "",
            url=job.get("hostedUrl") or job.get("applyUrl") or "",
            external_id=str(job.get("id") or ""),
            location=cats.get("location") or "",
            updated_at=_parse_dt(job.get("createdAt")),
            department=cats.get("team") or "",
            raw=job,
        ))
    return out


def fetch_breezy(board: Board, session: requests.Session) -> List[Posting]:
    payload = _get(session, BREEZY_BOARD.format(org=board.token))
    out = []
    for job in payload or []:
        loc = job.get("location") or {}
        company = (job.get("company") or {}).get("name")
        out.append(Posting(
            source="breezy", org=board.token,
            company=board.display_name or company or board.token,
            title=job.get("name") or "",
            url=job.get("url") or "",
            external_id=str(job.get("id") or ""),
            location=loc.get("name") or loc.get("city") or "",
            updated_at=_parse_dt(job.get("published_date")),
            department=job.get("department") or "",
            raw=job,
        ))
    return out


def fetch_bamboohr(board: Board, session: requests.Session) -> List[Posting]:
    """BambooHR gives no dates, so everything here ranks as undated."""
    payload = _get(session, BAMBOOHR_BOARD.format(org=board.token))
    out = []
    for job in payload.get("result") or []:
        loc = job.get("location") or {}
        ats = job.get("atsLocation") or {}
        parts = [loc.get("city") or ats.get("city"),
                 loc.get("state") or ats.get("state") or ats.get("province"),
                 ats.get("country")]
        job_id = str(job.get("id") or "")
        out.append(Posting(
            source="bamboohr", org=board.token,
            company=board.display_name or board.token,
            title=job.get("jobOpeningName") or "",
            url=f"https://{board.token}.bamboohr.com/careers/{job_id}" if job_id else "",
            external_id=job_id,
            location=", ".join(p for p in parts if p),
            updated_at=None,
            department=job.get("departmentLabel") or "",
            raw=job,
        ))
    return out


def fetch_rippling(board: Board, session: requests.Session) -> List[Posting]:
    """Rippling's public job-board API. A bare array, no auth, no paging.

    Verified against darkvision on 2026-12-08 through the browser.

      - **One row per location, not per job.** A role open in two places
        appears twice with the same uuid: DarkVision's 24 rows are 19 jobs,
        with "3D Graphic Artist" listed for North Vancouver and Vancouver and
        "Sales Engineer - Downhole Imaging (Oklahoma City)" for Houston and
        Oklahoma City. Rows are grouped by uuid and their locations joined,
        which also keeps the location filter honest: it checks for Canada
        first, so a role open in Vancouver and Houston survives on the
        Vancouver half rather than depending on which row arrived first.
      - No date field at all, so these rank as undated. The per-job detail
        endpoint does carry `createdOn`, and `describe` reads it there.
      - An unknown slug returns an error body rather than an empty list, so
        unlike SmartRecruiters this board can be resolved by probing.
    """
    payload = _get(session, RIPPLING_BOARD.format(org=board.token))
    by_uuid: dict = {}
    order: List[str] = []
    for job in payload or []:
        uuid = str(job.get("uuid") or "")
        where = ((job.get("workLocation") or {}).get("label") or "").strip()
        if uuid in by_uuid:
            if where and where not in by_uuid[uuid][1]:
                by_uuid[uuid][1].append(where)
            continue
        by_uuid[uuid] = (job, [where] if where else [])
        order.append(uuid)

    out: List[Posting] = []
    for uuid in order:
        job, places = by_uuid[uuid]
        out.append(Posting(
            source="rippling", org=board.token,
            company=board.display_name or board.token,
            title=(job.get("name") or "").strip(),
            url=job.get("url") or "",
            external_id=uuid,
            location="; ".join(places),
            updated_at=None,
            department=(job.get("department") or {}).get("label") or "",
            raw=job,
        ))
    return out


def _smartrecruiters_location(loc: dict) -> str:
    """Prefer the assembled `fullLocation`; it is what the filter reads.

    "Ottawa, ON, Canada" matches the location filter's Canada markers, while
    the parts on their own do not -- `country` is the two-letter "ca", which
    matches nothing in that list. So a posting whose fullLocation is missing
    is assembled with the country spelled out rather than left as a code.
    """
    full = (loc.get("fullLocation") or "").strip()
    if full:
        return full
    parts = [loc.get("city"), loc.get("region")]
    country = (loc.get("country") or "").strip()
    if country:
        parts.append({"ca": "Canada", "us": "United States"}.get(
            country.lower(), country.upper()))
    joined = ", ".join(p for p in parts if p)
    if not joined and loc.get("remote"):
        return "Remote"
    return joined


def fetch_smartrecruiters(board: Board, session: requests.Session) -> List[Posting]:
    """SmartRecruiters' public Posting API. No auth, paginated, 100 at a time.

    Verified against GDMSI on 2026-12-07 through the browser, since neither
    the sandbox nor the device shell can reach this host:

      - the slug is case-insensitive (`gdmsi` and `GDMSI` both return the
        board), but `company.identifier` comes back canonical, so the posting
        URL is built from that rather than from the lowercased token -- the
        public URL is `jobs.smartrecruiters.com/<identifier>/<id>`, which
        resolves with no title slug attached.
      - `name` can carry a leading space (" Infrastructure and Cloud Services
        Manager"), so titles are stripped.
      - an unknown slug returns HTTP 200 with `totalFound: 0`, not a 404.
        That is why this board cannot be probed by asking: see _SHAPES.
    """
    out: List[Posting] = []
    offset = 0
    for _ in range(SMARTRECRUITERS_MAX_PAGES):
        payload = _get(session, SMARTRECRUITERS_BOARD.format(
            org=board.token, limit=SMARTRECRUITERS_PAGE, offset=offset))
        batch = payload.get("content") or []
        if not batch:
            break
        for job in batch:
            # Only PUBLIC postings are served here, but a private one would
            # be an application he cannot make.
            if job.get("visibility") not in (None, "", "PUBLIC"):
                continue
            company = job.get("company") or {}
            slug = company.get("identifier") or board.token
            job_id = str(job.get("id") or "")
            out.append(Posting(
                source="smartrecruiters", org=board.token,
                company=board.display_name or company.get("name") or board.token,
                title=(job.get("name") or "").strip(),
                url=(f"https://jobs.smartrecruiters.com/{slug}/{job_id}"
                     if job_id else ""),
                external_id=job_id,
                location=_smartrecruiters_location(job.get("location") or {}),
                updated_at=_parse_dt(job.get("releasedDate")),
                department=((job.get("department") or {}).get("label")
                            or (job.get("function") or {}).get("label") or ""),
                raw=job,
            ))
        offset += SMARTRECRUITERS_PAGE
        if offset >= int(payload.get("totalFound") or 0):
            break
    return out


_WORKDAY_REL = re.compile(
    r"posted\s+(?:(today)|(yesterday)|(\d+)(\+)?\s*(day|week|month|hour)s?\s*ago)",
    re.I)


def parse_workday_posted(text: str, now: Optional[datetime] = None
                         ) -> tuple[Optional[datetime], bool]:
    """'Posted 8 Days Ago' -> (now - 8 days, False).

    Workday publishes no timestamp, only this phrase. Returns (date, is_floor);
    is_floor is True for '30+ Days Ago', where the real date is unknown and all
    we know is that it is at least that old.
    """
    now = now or datetime.now(timezone.utc)
    m = _WORKDAY_REL.search(text or "")
    if not m:
        return None, False
    today, yesterday, num, plus, unit = m.groups()
    if today:
        return now, False
    if yesterday:
        return now - timedelta(days=1), False
    n = int(num)
    days = {"hour": n / 24.0, "day": float(n), "week": n * 7.0, "month": n * 30.0}[unit.lower()]
    return now - timedelta(days=days), bool(plus)


class RateLimited(requests.RequestException):
    """The tenant is turning this IP away right now."""


def _prime_workday(session: requests.Session, board: Board) -> None:
    """GET the careers page before POSTing to the CXS API.

    Every tenant returned 429 on its *first* request and succeeded on a
    retry, whether the tenants were clustered or spread out. That is not a
    burst-rate pattern -- spacing them 7s apart changed nothing. It is an
    unprimed session: Workday hands out cookies on the page load and treats
    a cold POST to the JSON API as a bot. One cheap GET first is worth more
    than any amount of backoff afterwards.

    Failure here is ignored: if the GET does not work, the POST is no worse
    off than it was before.
    """
    page = f"https://{board.host}/en-US/{board.site}"
    try:
        resp = session.get(page, timeout=TIMEOUT, headers={
            "Accept": "text/html,application/xhtml+xml",
        })
    except requests.RequestException as exc:
        log.info("  prime %-14s failed: %s", board.token, type(exc).__name__)
        return
    cookies = len(getattr(session, "cookies", ()) or ())
    log.info("  prime %-14s %s, %d cookie(s)", board.token,
             resp.status_code, cookies)
    if resp.status_code == 429:
        # Measured 2026-12-02: a 429 on the careers page predicts a 429 on
        # the API, every time. autodesk primed 200 and fetched; alsglobal,
        # bdo and bmo primed 429 with cookies present and were refused
        # anyway. So this is the IP being turned away, not a cold session,
        # and three POST retries at 4, 8 and 16 seconds buy nothing. Give up
        # on this tenant until tomorrow: see workday.py.
        raise RateLimited(board.token)
    time.sleep(WORKDAY_PRIME_PAUSE)


def _workday_id(job: dict) -> str:
    """The requisition number, which is not always the first bullet.

    Motorola puts the office first: bulletFields is ["Ontario Remote Work",
    "R66300"]. Taking the first gave every job in one office the same id, and
    with it the same cached description and the same judgment. The number is
    also in the job's path, so the bullet found there is the right one.
    """
    bullets = [str(b) for b in job.get("bulletFields") or [] if b]
    path = job.get("externalPath") or ""
    for bullet in bullets:
        if bullet in path:
            return bullet
    m = re.search(r"_([A-Za-z0-9\-]+)$", path)
    return m.group(1) if m else (bullets[0] if bullets else "")


def _canada_facet(facets, is_canada) -> tuple:
    """(filter to apply, Canadian job count or None, does it list places?).

    TD and Motorola both nest a locationCountry facet inside
    locationMainGroup, with the same id for Canada. Where a company has no
    country list, its Canadian offices are used instead.
    """
    country: tuple = ()
    offices: dict = {}
    places = False

    def walk(nodes, parent=""):
        nonlocal country, places
        for node in nodes or []:
            param = node.get("facetParameter") or parent
            if node.get("values") is not None:
                walk(node["values"], param)
                continue
            if not re.search(r"location|country", param, re.I):
                continue
            places = True
            name = str(node.get("descriptor") or "")
            if re.search("country", param, re.I):
                if name.strip().lower() == "canada":
                    country = (param, node.get("id"), node.get("count"))
            elif is_canada(name):
                offices.setdefault(param, []).append(node)

    walk(facets)
    if country:
        return {country[0]: [country[1]]}, country[2], True
    if offices:
        param, found = max(offices.items(), key=lambda kv: len(kv[1]))
        return ({param: [n.get("id") for n in found]},
                sum(int(n.get("count") or 0) for n in found), True)
    return {}, None, places


class WorkdayRead(list):
    """The postings, plus why the list may be incomplete ("" when it is not)."""
    cut = ""


def _workday_pages(ask, facets: dict, text: str, max_pages: int,
                   first: dict | None = None) -> tuple:
    """(jobs, total) for one query.

    Workday gives the real total on the first page only. TD on 2026-12-21:
    1810 at offset 0, then 0 at offsets 20 and 40, with 20 postings on each.
    Re-reading the total stopped every company at 40 postings.
    """
    jobs, total = [], 0
    for page in range(max_pages):
        payload = first if (page == 0 and first is not None) else ask(
            facets, text, page * WORKDAY_PAGE)
        batch = payload.get("jobPostings") or []
        if page == 0:
            total = int(payload.get("total") or 0)
        if not batch:
            break
        jobs.extend(batch)
        if (page + 1) * WORKDAY_PAGE >= total:
            break
    return jobs, max(total, len(jobs))


def fetch_workday(board: Board, session: requests.Session) -> List[Posting]:
    """Workday's CXS board API, asked only for Canadian jobs of his kind.

    `host` and `site` come from the config because nothing in the tenant name
    reveals them -- they were read off job URLs.
    """
    if not board.host or not board.site:
        raise ValueError(f"workday board '{board.token}' needs both host and site")
    url = WORKDAY_BOARD.format(host=board.host, tenant=board.token, site=board.site)
    # Every tenant lives on myworkdayjobs.com, so one shared session sends
    # every tenant's cookies to every other tenant. Across one run on
    # 2026-12-02 the jar grew to 73 cookies and the refusals came with it.
    # Each tenant gets a clean client, which is what a browser visiting one
    # careers site would look like.
    _clear_cookies(session)
    _prime_workday(session, board)
    asked = 0

    def ask(facets, text, offset):
        nonlocal asked
        if asked:
            time.sleep(WORKDAY_PAGE_PAUSE)
        asked += 1
        try:
            return _request(session, "POST", url, retries=0, json={
                "appliedFacets": facets, "limit": WORKDAY_PAGE,
                "offset": offset, "searchText": text}).json()
        except requests.HTTPError as exc:
            if exc.response is not None and exc.response.status_code == 429:
                raise RateLimited(board.token) from exc
            raise

    from .boards import load_config
    is_canada = load_config()[2].is_canada
    out = WorkdayRead()
    first = ask({}, "", 0)              # also carries the list of filters
    facets, count, places = _canada_facet(first.get("facets"), is_canada)
    if places and not facets:
        return out                      # it lists places and none is Canadian
    total = int(count if count is not None else first.get("total") or 0)
    pages = WORKDAY_READ_ALL // WORKDAY_PAGE
    jobs, short = {}, []
    queries = ([("", pages)] if total <= WORKDAY_READ_ALL
               else [(t, WORKDAY_SEARCH_PAGES) for t in WORKDAY_SEARCHES])
    for text, max_pages in queries:
        try:
            got, found = _workday_pages(
                ask, facets, text, max_pages,
                first=first if not facets and not text else None)
        except RateLimited:
            if not jobs:
                raise
            short.append("refused part way")
            break
        for job in got:
            jobs.setdefault(job.get("externalPath") or id(job), job)
        if found > len(got):
            short.append(f"{text or 'all'} {len(got)} of {found}")
    out.cut = "; ".join(short)

    now = datetime.now(timezone.utc)
    for job in jobs.values():
        path = job.get("externalPath") or ""
        job = dict(job, _host=board.host, _site=board.site)
        when, is_floor = parse_workday_posted(job.get("postedOn") or "", now)
        location = job.get("locationsText") or ""
        # "2 Locations" and "ONT39" say nothing to the location filter, but
        # the company's own filter has already said Canada.
        if facets and not is_canada(location):
            location = f"{location} (Canada)".strip()
        out.append(Posting(
            source="workday", org=board.token,
            company=board.display_name or board.token,
            title=job.get("title") or "",
            url=f"https://{board.host}/en-US/{board.site}{path}" if path else "",
            external_id=_workday_id(job), location=location,
            updated_at=when, updated_at_is_floor=is_floor, raw=job))
    return out


def fetch_workable(board: Board, session: requests.Session) -> List[Posting]:
    """Workable's public widget API. One request, descriptions included.

    Read against prolucid-technologies, financeit and valsoft-corp on
    2026-12-21. A job open in two cities appears once per city, so rows are
    joined on the shortcode.
    """
    payload = _get(session, WORKABLE_BOARD.format(org=board.token))
    found: dict = {}
    for i, job in enumerate(payload.get("jobs") or []):
        where = ", ".join(x for x in (job.get("city"), job.get("state"),
                                      job.get("country")) if x)
        if job.get("telecommuting"):
            where = f"Remote, {where}" if where else "Remote"
        code = str(job.get("shortcode") or "")
        entry = found.setdefault(code or i, (job, []))
        if where and where not in entry[1]:
            entry[1].append(where)
    out = []
    for job, places in found.values():
        code = str(job.get("shortcode") or "")
        out.append(Posting(
            source="workable", org=board.token,
            company=board.display_name or (payload.get("name") or "").strip()
            or board.token,
            title=(job.get("title") or "").strip(),
            url=(f"https://apply.workable.com/{board.token}/j/{code}"
                 if code else job.get("url") or ""),
            external_id=code, location="; ".join(places),
            updated_at=_parse_dt(job.get("published_on")),
            department=job.get("department") or "", raw=job))
    return out


_JAZZHR_JOB = re.compile(
    r'<a\s[^>]*href="([^"]*/apply/([A-Za-z0-9]{6,})/[^"]*)"[^>]*>(.*?)</a>(.*?)'
    r'(?=<a\s[^>]*href="[^"]*/apply/[A-Za-z0-9]{6,}/|$)', re.S | re.I)
_JAZZHR_PLACE = re.compile(r"fa-map-marker[^>]*>\s*</i>\s*([^<]*)", re.I)


def fetch_jazzhr(board: Board, session: requests.Session) -> List[Posting]:
    """JazzHR has no public API: the board is a page of links.

    Read against mogo (Orion Digital) on 2026-12-21. A page with neither a job
    link nor the word "apply" is not a board, and is an error rather than an
    empty company.
    """
    page = _request(session, "GET", JAZZHR_BOARD.format(org=board.token),
                    headers={"Accept": "text/html"}).text
    out, seen = [], set()
    for url, job_id, title, rest in _JAZZHR_JOB.findall(page or ""):
        if job_id in seen:
            continue
        seen.add(job_id)
        place = _JAZZHR_PLACE.search(rest)
        clean = html.unescape(re.sub(r"<[^>]+>", " ", title))
        out.append(Posting(
            source="jazzhr", org=board.token,
            company=board.display_name or board.token,
            title=" ".join(clean.split()),
            url=f"https://{board.token}.applytojob.com/apply/{job_id}/"
                + url.rstrip("/").rsplit("/", 1)[-1],
            external_id=job_id,
            location=html.unescape(place.group(1)).strip() if place else ""))
    if not out and "apply" not in (page or "").lower():
        raise ValueError("not a JazzHR board")
    return out


Fetcher = Callable[[Board, requests.Session], List[Posting]]

FETCHERS: dict[str, Fetcher] = {
    "greenhouse": fetch_greenhouse,
    "ashby": fetch_ashby,
    "lever": fetch_lever,
    "breezy": fetch_breezy,
    "bamboohr": fetch_bamboohr,
    "workday": fetch_workday,
    "smartrecruiters": fetch_smartrecruiters,
    "rippling": fetch_rippling,
    "workable": fetch_workable,
    "jazzhr": fetch_jazzhr,
}

# (source, url template, payload -> list of jobs or None if the shape is wrong)
_SHAPES: list[tuple[str, str, Callable[[object], Optional[list]]]] = [
    ("greenhouse", GREENHOUSE_BOARD,
     lambda p: p.get("jobs") if isinstance(p, dict) and isinstance(p.get("jobs"), list) else None),
    ("ashby", ASHBY_BOARD,
     lambda p: p.get("jobs") if isinstance(p, dict) and isinstance(p.get("jobs"), list) else None),
    ("lever", LEVER_BOARD, lambda p: p if isinstance(p, list) else None),
    ("breezy", BREEZY_BOARD, lambda p: p if isinstance(p, list) else None),
    ("bamboohr", BAMBOOHR_BOARD,
     lambda p: p.get("result") if isinstance(p, dict) and isinstance(p.get("result"), list) else None),
    # SmartRecruiters answers 200 with `totalFound: 0` for *any* slug,
    # including nonsense, so "it answered" proves nothing and an empty board
    # must read as a miss. Returning None there keeps probe from relabelling
    # every unreachable token as smartrecruiters. The cost is a real
    # SmartRecruiters company with no openings today, which stays unresolved
    # until it posts something -- a company with nothing to apply to.
    ("smartrecruiters", SMARTRECRUITERS_PROBE,
     lambda p: (p.get("content") or None) if isinstance(p, dict)
     and isinstance(p.get("content"), list) else None),
    # An unknown slug answers {"error_code": "RESOURCE_NOT_FOUND"}, so a list
    # is proof of a real board and an empty board still resolves.
    ("rippling", RIPPLING_BOARD, lambda p: p if isinstance(p, list) else None),
]


def fetch_greenhouse_content(org: str, job_id: str,
                             session: requests.Session | None = None) -> dict:
    """Full posting body. Phase 2 screening needs it; phase 1 does not."""
    session = session or _session()
    return _get(session, GREENHOUSE_JOB.format(org=org, job_id=job_id))


# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #

def spread_rate_limited(boards: List[Board]) -> List[Board]:
    """Interleave Workday tenants among the other boards.

    Workday limits per IP across tenants, and in config order the 17 tenants
    arrive in clusters of two and three. Each cluster is a burst against one
    shared limit, which is why 11 of 17 returned 429 on their first request
    on 2026-12-02 while six scattered ones succeeded. Spacing them out costs
    nothing and gives every tenant the whole gap between two other boards.
    """
    limited = [b for b in boards if b.source in RATE_LIMITED_SOURCES]
    rest = [b for b in boards if b.source not in RATE_LIMITED_SOURCES]
    if not limited or not rest:
        return list(boards)
    out: List[Board] = []
    every = max(1, len(rest) // len(limited))
    it = iter(limited)
    for i, board in enumerate(rest):
        out.append(board)
        if i % every == every - 1:
            nxt = next(it, None)
            if nxt is not None:
                out.append(nxt)
    out.extend(it)                     # any that did not fit
    return out


def fetch_all(boards: Iterable[Board],
              title_filter: TitleFilter | None = None,
              session: requests.Session | None = None,
              location_filter: LocationFilter | None = None,
              workday_state=None, today: str = "",
              report: List[dict] | None = None,
              workday_useful: dict | None = None,
              ) -> Tuple[List[Posting], List[Tuple[str, str]]]:
    """Fetch every enabled board. A board that errors is reported, never fatal.

    With `workday_state`, only the Workday companies planned for `today` are
    asked, and each one's outcome is appended to `report`. A company not asked
    is returned as an error too, because its roles must be carried forward
    exactly as if it had failed.
    """
    from . import workday
    boards = list(boards)
    planned = None
    if workday_state is not None:
        planned = workday_state.plan(
            [b.token for b in boards if b.enabled and b.source == "workday"],
            today, useful=workday_useful)
        # Asked in the planned order, not in the order they are registered.
        place = {t: i for i, t in enumerate(planned)}
        boards = ([b for b in boards if b.source != "workday"]
                  + sorted((b for b in boards if b.source == "workday"),
                           key=lambda b: place.get(b.token, len(place))))

    def note(board, status, detail=""):
        if board.source != "workday":
            return
        if report is not None:
            report.append({"token": board.token, "status": status,
                           "detail": detail})
        if workday_state is not None:
            workday_state.note(board.token, status, today)
    session = session or _session()
    postings: List[Posting] = []
    errors: List[Tuple[str, str]] = []
    for board in spread_rate_limited(boards):
        if not board.enabled:
            continue
        if (planned is not None and board.source == "workday"
                and board.token not in planned):
            note(board, workday.WAITING)
            errors.append((board.token, "waiting for another day"))
            continue
        fetcher = FETCHERS.get(board.source)
        if fetcher is None:
            errors.append((board.token, f"unresolved source '{board.source}' — run probe"))
            continue
        try:
            got = fetcher(board, session)
        except requests.HTTPError as exc:
            code = exc.response.status_code if exc.response is not None else "?"
            errors.append((board.token, f"HTTP {code}"))
            note(board, workday.FAILED, f"HTTP {code}")
            continue
        except RateLimited:
            log.info("%-16s %-11s refused — not asked again today",
                     board.token, board.source)
            errors.append((board.token, "HTTP 429"))
            note(board, workday.REFUSED)
            time.sleep(WORKDAY_BOARD_PAUSE + random.uniform(0, WORKDAY_JITTER))
            continue
        except requests.RequestException as exc:
            errors.append((board.token, f"{type(exc).__name__}: {exc}"))
            note(board, workday.FAILED, type(exc).__name__)
            continue
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            errors.append((board.token, f"bad payload: {type(exc).__name__}: {exc}"))
            continue
        kept = [p for p in got if not title_filter or title_filter.keep(p.title)]
        if location_filter:
            kept = [p for p in kept if location_filter.keep(p.location)]
        log.info("%-16s %-11s %3d fetched, %3d kept", board.token, board.source,
                 len(got), len(kept))
        postings.extend(kept)
        if board.source == "workday":
            cut = getattr(got, "cut", "")
            note(board, workday.CUT if cut else workday.READ,
                 cut or f"{len(got)} jobs")
            time.sleep(WORKDAY_BOARD_PAUSE + random.uniform(0, WORKDAY_JITTER))

    return postings, errors


def probe(tokens: Iterable[str], session: requests.Session | None = None) -> dict[str, str]:
    """Resolve which ATS a token belongs to by asking each in turn.

    A board that exists but currently has no openings returns a valid empty
    list, so a source with actual postings wins over one that merely answers —
    otherwise an empty board on one system masks a live board on another.
    """
    session = session or _session()
    resolved: dict[str, str] = {}
    for token in tokens:
        matches: list[tuple[str, int]] = []
        for name, template, extract in _SHAPES:
            try:
                r = session.get(template.format(org=token), timeout=TIMEOUT)
            # Not just RequestException: a token that is not a legal DNS
            # label raises urllib3's LocationParseError straight through
            # requests, and on 3 Dec 2026 one malformed token from an alert
            # aborted a whole discovery run after 32 names had been read.
            # Probing is a guess by nature, so a token that cannot even be
            # asked about is simply unreachable.
            except Exception as exc:                 # noqa: BLE001
                log.debug("probe %s on %s: %s", token, name, exc)
                continue
            if r.status_code != 200:
                continue
            try:
                jobs = extract(r.json())
            except (ValueError, AttributeError):
                continue
            if jobs is None:
                continue
            matches.append((name, len(jobs)))
            if len(jobs) > 0:
                break
        if not matches:
            resolved[token] = "unreachable"
        else:
            matches.sort(key=lambda m: -m[1])
            resolved[token] = matches[0][0]
            if len(matches) > 1:
                log.info("%s matched %s", token, matches)
    return resolved

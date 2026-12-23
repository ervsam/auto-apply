"""The two GitHub new-grad lists, read once a day.

Each is one JSON file on the repo's dev branch. On 2026-12-21 Simplify's held
17,747 rows and vanshb03's 2,556; after the filters below, 125 and 41 were
active Canadian jobs first listed in the last 90 days.

The limit is 90 days, not the 30 used elsewhere, because these dates are when
the list first saw the job. Prolucid's was listed on 25 Nov and Motorola's on
5 Oct, while Motorola's own page said "Posted Today" on 21 Dec.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable, List, Optional

from .addboard import detect, is_redirector, resolve_redirect
from .models import Posting
from .normalize import norm_company, norm_title
from .queue import LEVEL_SENIOR, level_from_title

LISTS = {
    "SimplifyJobs/New-Grad-Positions":
        "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/"
        "dev/.github/scripts/listings.json",
    "vanshb03/New-Grad-2027":
        "https://raw.githubusercontent.com/vanshb03/New-Grad-2027/"
        "dev/.github/scripts/listings.json",
}
MAX_LISTED_DAYS = 90

_STUDENT = re.compile(r"\b(interns?|internships?|co-?ops?|stages?|stagiaires?)\b", re.I)
# vanshb03 starts titles with "New Grad 2027: ", which would hide a duplicate.
_PREFIX = re.compile(r"^\s*new grad(?:uate)?(?:\s+\d{4})?\s*:\s*", re.I)

# Where the job's own id sits in each system's links.
_JOB_ID = {
    "greenhouse": r"/jobs/(\d+)",
    "ashby": r"ashbyhq\.com/[^/]+/([0-9a-f-]{36})",
    "lever": r"lever\.co/[^/]+/([0-9a-f-]{36})",
    "bamboohr": r"/careers/(\d+)",
    "smartrecruiters": r"smartrecruiters\.com/[^/]+/(\d+)",
    "rippling": r"/jobs/([0-9a-f-]{36})",
    "workable": r"/j/([A-Za-z0-9]+)",
    "jazzhr": r"/apply/([A-Za-z0-9]+)",
}


@dataclass
class Found:
    postings: List[Posting] = field(default_factory=list)   # we can read these
    by_hand: List[dict] = field(default_factory=list)       # we cannot
    companies: List[dict] = field(default_factory=list)     # not registered yet
    notes: List[str] = field(default_factory=list)          # for the log


def read_lists(session, lists: Optional[dict] = None) -> tuple:
    """([(list name, row)], notes). A list that fails is noted, never raised."""
    rows, notes = [], []
    for name, url in (lists or LISTS).items():
        try:
            resp = session.get(url, timeout=60)
            resp.raise_for_status()
            data = resp.json()
            if not isinstance(data, list):
                raise ValueError("not a list")
        except Exception as exc:                        # noqa: BLE001
            notes.append(f"{name}: could not be read ({type(exc).__name__}) — "
                         f"carrying on without it")
            continue
        rows.extend((name, r) for r in data if isinstance(r, dict))
        notes.append(f"{name}: {len(data)} rows")
    return rows, notes


def _posting(row: dict, name: str, url: str, listed: datetime) -> Optional[Posting]:
    d = detect(url)
    if isinstance(d, str):
        return None
    detail = {}
    if d.source == "workday":
        path = re.search(r"(/job/[^?#]+)", url)
        if not path:
            return None
        path = re.sub(r"/apply/?$", "", path.group(1).rstrip("/"))
        job_id = re.search(r"_([A-Za-z0-9\-]+)$", path)
        detail = {"externalPath": path, "_host": d.host, "_site": d.site}
        url = f"https://{d.host}/en-US/{d.site}{path}"
    else:
        job_id = re.search(_JOB_ID.get(d.source, r"(?!)"), url, re.I)
        url = re.sub(r"/(?:apply|application)/?$", "", url.split("?")[0].rstrip("/"))
    if not job_id:
        return None
    return Posting(
        source=d.source, org=d.token, company=row.get("company_name") or d.token,
        title=_PREFIX.sub("", row.get("title") or "").strip(), url=url,
        external_id=job_id.group(1),
        location="; ".join(str(x) for x in row.get("locations") or []),
        via=name, first_listed=listed, raw=detail)


def collect(rows: List[tuple], title_filter, location_filter, known: set,
            fetched: List[Posting], now: Optional[datetime] = None,
            readable: Callable[[str], bool] = lambda source: True,
            resolve: Callable[[str], str] = resolve_redirect) -> Found:
    """Sort the Canadian jobs into readable, by-hand and new companies.

    `known` is every registered board token, `fetched` what the boards
    returned this run: a job already there is a duplicate, not a second find,
    but it is marked with the list's date so it gets the list's 90 days.
    Prolucid's own date was 23 Nov, so without that the 30-day limit would
    have dropped it on 24 Dec.
    """
    now = now or datetime.now(timezone.utc)
    oldest = now - timedelta(days=MAX_LISTED_DAYS)
    out = Found()
    have_ids = {(p.source, p.org.lower(), p.external_id.lower()): p for p in fetched}
    have_titles = {(norm_company(p.company), norm_title(p.title)): p for p in fetched}

    def mark(p, name, listed):
        if p is not None and (p.first_listed is None or listed < p.first_listed):
            p.via, p.first_listed = name, listed
    companies: dict = {}
    kept = duplicates = 0
    for name, row in rows:
        if not row.get("active") or row.get("is_visible") is False:
            continue
        try:
            listed = datetime.fromtimestamp(float(row["date_posted"]), timezone.utc)
        except (KeyError, TypeError, ValueError, OSError, OverflowError):
            continue
        title = _PREFIX.sub("", row.get("title") or "").strip()
        if (listed < oldest or _STUDENT.search(row.get("title") or "")
                or not title_filter.keep(title)
                or not any(location_filter.is_canada(str(x))
                           for x in row.get("locations") or [])):
            continue
        kept += 1
        pair = (norm_company(row.get("company_name") or ""), norm_title(title))
        if pair in have_titles:
            mark(have_titles[pair], name, listed)
            duplicates += 1
            continue
        url = row.get("url") or ""
        if is_redirector(url):
            url = resolve(url)
        p = _posting(row, name, url, listed)
        if p is not None and readable(p.source):
            key = (p.source, p.org.lower(), p.external_id.lower())
            if key in have_ids:
                mark(have_ids[key], name, listed)
                duplicates += 1
                continue
            have_ids[key] = p
            out.postings.append(p)
            if p.org not in known:
                companies.setdefault(p.org, {
                    "token": p.org, "source": p.source, "company": p.company,
                    "host": p.raw.get("_host"), "site": p.raw.get("_site"),
                    "example": p.title, "url": p.url})
        elif level_from_title(title) != LEVEL_SENIOR:
            out.by_hand.append({
                "company": row.get("company_name") or "", "title": title,
                "link": url, "location": "; ".join(
                    str(x) for x in row.get("locations") or []),
                "date": listed.date().isoformat(), "source": name,
                "listed": True})
        have_titles[pair] = p
    out.companies = sorted(companies.values(), key=lambda c: c["token"])
    out.notes.append(
        f"{kept} active Canadian job(s) in {MAX_LISTED_DAYS} days: "
        f"{len(out.postings)} to screen, {len(out.by_hand)} to check by hand, "
        f"{duplicates} already found, {len(out.companies)} new companies")
    return out


def add_companies(companies: List[dict], path=None) -> tuple:
    """Register the new companies, returning (added, still to ask about).

    Automatic since 2026-12-22, his call. These come from a real job link, so
    the system and slug are known rather than guessed from a name. Two kinds
    are still shown to him: Workday companies, because only a few can be read
    a day and they often refuse, and anything in "ask_first" in boards.json.
    """
    import json
    from .addboard import Detected, add
    from .boards import CONFIG_PATH, save_sources
    data = json.loads((path or CONFIG_PATH).read_text())
    have = {b["token"].lower() for b in data["boards"]}
    ask_first = {t.lower() for t in
                 (data.get("ask_first") or {}).get("tokens") or []}
    ask, new = [], []
    for c in companies:
        if c["token"].lower() in have:
            continue
        held = c["source"] == "workday" or c["token"].lower() in ask_first
        (ask if held else new).append(c)
    if new:
        add([Detected(source=c["source"], token=c["token"]) for c in new],
            path=path, display_names={c["token"]: c["company"] for c in new})
        # add() waits for a probe before trusting a source; the link is proof.
        save_sources({c["token"]: c["source"] for c in new}, path=path)
    return new, ask

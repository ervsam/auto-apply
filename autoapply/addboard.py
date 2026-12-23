"""Add a company to the board registry from any job URL.

Answering the question the hard way means opening config/boards.json and
working out, by hand, which of six systems a company is on and what its slug
is. Every job URL already says both, so this reads them off instead.

  python -m autoapply add https://jobs.lever.co/waabi/abc-123
  python -m autoapply add --from-tracker     # everything new in the tracker
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from urllib.parse import unquote
from pathlib import Path
from typing import List, Optional

from .boards import CONFIG_PATH, URL_RESOLVED_SOURCES


@dataclass
class Detected:
    source: str
    token: str
    host: Optional[str] = None     # workday
    site: Optional[str] = None     # workday
    url: str = ""

    @property
    def needs_probe(self) -> bool:
        return self.source not in URL_RESOLVED_SOURCES


_PATTERNS = [
    # Workday carries three things that cannot be guessed, all in the path.
    ("workday", re.compile(
        r"https?://(?P<host>(?P<token>[a-z0-9\-]+)\.wd\d+\.myworkdayjobs\.com)"
        r"/(?:[a-z]{2}-[A-Z]{2}/)?(?P<site>[^/]+)/job/", re.I)),
    ("greenhouse", re.compile(
        r"https?://(?:job-boards|boards)\.greenhouse\.io/(?P<token>[a-z0-9_\-]+)", re.I)),
    ("ashby", re.compile(
        r"https?://jobs\.ashbyhq\.com/(?P<token>[^/?#]+)", re.I)),
    ("lever", re.compile(
        r"https?://jobs\.lever\.co/(?P<token>[a-z0-9.\-]+)", re.I)),
    ("breezy", re.compile(
        r"https?://(?P<token>[a-z0-9\-]+)\.breezy\.hr", re.I)),
    ("bamboohr", re.compile(
        r"https?://(?P<token>[a-z0-9\-]+)\.bamboohr\.com", re.I)),
    # The company slug is the first path segment. `oneclick-ui` is an apply
    # widget, not a company, and is excluded below rather than here so the
    # refusal can say what to do about it.
    ("smartrecruiters", re.compile(
        r"https?://(?:jobs|careers)\.smartrecruiters\.com/(?P<token>[^/?#]+)", re.I)),
    ("rippling", re.compile(
        r"https?://ats\.rippling\.com/(?P<token>[^/?#]+)", re.I)),
    # apply.workable.com/j/<code> is a real job link that names no company,
    # so it is left to the message below.
    ("workable", re.compile(
        r"https?://apply\.workable\.com/(?!(?:j|api)(?:/|$))(?P<token>[^/?#]+)", re.I)),
    ("jazzhr", re.compile(
        r"https?://(?!(?:www|app)\.)(?P<token>[a-z0-9\-]+)\.applytojob\.com", re.I)),
]

# First path segments on jobs.smartrecruiters.com that are not company slugs.
_SR_NOT_A_COMPANY = {"oneclick-ui", "publication", "search", "jobs", "app"}

# What to do when the URL is a company's own careers domain rather than an
# ATS. `add` reads the system and the slug straight off the URL, and a vanity
# domain carries neither -- but the Apply button almost always hands off to
# the real ATS, and that URL does. Printed once per run, not per URL.
VANITY_HINT = (
    "A careers page on the company's own domain does not say which ATS is "
    "behind it.\n"
    "  Open the posting, click Apply, and use the URL that lands in the "
    "address bar\n"
    "  (usually myworkdayjobs.com, greenhouse.io, lever.co or "
    "smartrecruiters.com).")

UNRECOGNISED = "unrecognised board host"

# Hosts that are not boards at all: they answer with a redirect to the real
# posting. Following one costs a request and turns a refusal into a board.
# Measured 2026-12-08: job.northern.dev/<slug> lands on the employer's own
# posting, which is sometimes an ATS this code reads and sometimes a vanity
# careers domain -- in which case the Apply-button hint below is the answer,
# and at least it is now the *right* answer.
_REDIRECTORS = ("job.northern.dev", "grnh.se", "boards.greenhouse.io/embed",
                "go.vansh.nyc")

REDIRECT_TIMEOUT = 15


def is_redirector(url: str) -> bool:
    return any(h in (url or "").lower() for h in _REDIRECTORS)


def resolve_redirect(url: str, session=None) -> str:
    """Where a redirector actually points, or the URL unchanged.

    Never raises: a link that will not resolve is a link that cannot be
    added, which is what the caller already knows how to say.
    """
    url = normalise_url(url)
    if not is_redirector(url) or not url.startswith("http"):
        return url
    try:
        import requests

        session = session or requests.Session()
        resp = session.get(url, timeout=REDIRECT_TIMEOUT, allow_redirects=True,
                           headers={"User-Agent": "auto-apply/0.2 "
                                                  "(personal job search tool)"})
        return getattr(resp, "url", "") or url
    except Exception:                                   # noqa: BLE001
        return url


# Hosts we recognise but cannot fetch, so saying so beats a silent miss.
_KNOWN_UNSUPPORTED = {
    "myworkdayjobs.com": "workday (needs the /job/ path to read host and site)",
    "icims.com": "iCIMS", "oraclecloud.com": "Oracle HCM",
    "avature.net": "Avature", "wellfound.com": "Wellfound",
    "workable.com": "Workable (this short link names no company; open it and "
                    "use the link with the company in it)",
    # Its board is a POST to /api/geo/<client>/jobposting/search behind a
    # CSRF token, and it answers 403 to a plain request made from its own
    # page. Replicating that means carrying its session and guessing an
    # undocumented body -- the Workday pattern, with a harder no.
    "dayforcehcm.com": "Dayforce (its board API refuses anything but its own "
                       "page; no public endpoint)",
    "jibeapply": "Jibe", "employmenthero": "Employment Hero",
    "linkedin.com": "LinkedIn (not a board)", "indeed.com": "Indeed (use the connector)",
    "grnh.se": "a Greenhouse short link — open it and use the resolved URL",
}


# A host with a dot and a TLD, optionally followed by a path. Enough to tell
# "job.northern.dev/veeva-systems-..." from "Indeed", which is the other thing
# that lands here.
_SCHEMELESS = re.compile(r"^[a-z0-9][a-z0-9.\-]*\.[a-z]{2,}(?:[/?#]|$)", re.I)


def normalise_url(url: str) -> str:
    """Fill in a missing scheme, or return the text unchanged.

    Copying a link out of Discord or a newsletter drops the scheme, and every
    step after this one -- pattern matching, `requests.get` -- needs it.
    """
    url = (url or "").strip()
    if url.startswith("http"):
        return url
    return "https://" + url if _SCHEMELESS.match(url) else url


def detect(url: str) -> Detected | str:
    """A Detected, or a string explaining why the URL cannot be used."""
    url = normalise_url(url)
    if not url.startswith("http"):
        return f"not a URL: {url!r}"
    for source, pattern in _PATTERNS:
        m = pattern.search(url)
        if m:
            g = m.groupdict()
            if (source == "smartrecruiters"
                    and g["token"].lower() in _SR_NOT_A_COMPANY):
                return ("a SmartRecruiters apply widget, not a company board "
                        "— open the posting itself and use that URL")
            # Ashby allows spaces in org slugs: "Blackpoint%20Cyber".
            return Detected(source=source, token=unquote(g["token"]).lower(),
                            host=g.get("host"), site=g.get("site"), url=url)
    for frag, name in _KNOWN_UNSUPPORTED.items():
        if frag in url.lower():
            return f"{name} is not supported"
    return UNRECOGNISED


def add(found: List[Detected], path: Path | None = None,
        display_names: dict[str, str] | None = None) -> tuple[int, int]:
    """Write new boards into the config. Returns (added, updated)."""
    path = path or CONFIG_PATH
    cfg = json.loads(path.read_text())
    by_token = {b["token"]: b for b in cfg["boards"]}
    added = updated = 0
    for d in found:
        entry = {"token": d.token,
                 # A probeable source is left for the probe to confirm: a URL
                 # pattern says where the posting was, not that the board is
                 # still answering.
                 "source": (d.source if d.source in URL_RESOLVED_SOURCES
                            else "unknown"),
                 "enabled": True}
        if d.host:
            entry["host"], entry["site"] = d.host, d.site
        name = (display_names or {}).get(d.token)
        if name:
            entry["display_name"] = name
        if d.token in by_token:
            before = dict(by_token[d.token])
            by_token[d.token].update(entry)
            if by_token[d.token] != before:
                updated += 1
        else:
            by_token[d.token] = entry
            added += 1
    cfg["boards"] = sorted(by_token.values(), key=lambda b: b["token"])
    path.write_text(json.dumps(cfg, indent=2) + "\n")
    return added, updated


def from_tracker(snapshot: Path) -> tuple[List[Detected], dict[str, str], List[str]]:
    """Every board in the tracker that the registry does not already have.

    The tracker is a record of where he has applied, so it is also a record of
    which boards matter to him -- the same trick that found the 17 Workday
    tenants.
    """
    values = json.loads(snapshot.read_text())
    header = [h.strip().lower() for h in values[0]]
    ic, iu = header.index("company"), header.index("url")
    found: dict[str, Detected] = {}
    names: dict[str, str] = {}
    skipped: dict[str, str] = {}
    for row in values[1:]:
        if len(row) <= iu:
            continue
        company, url = (row[ic] or "").strip(), (row[iu] or "").strip()
        if not url.startswith("http"):
            continue
        d = detect(url)
        if isinstance(d, str):
            skipped.setdefault(d, company)
            continue
        found.setdefault(d.token, d)
        if company:
            names.setdefault(d.token, company)
    reasons = [f"{why} (e.g. {co})" for why, co in sorted(skipped.items())]
    return list(found.values()), names, reasons


def forget(tokens: List[str], path: Path | None = None) -> tuple[List[str], List[str]]:
    """Remove boards by token. The undo for a wrong add.

    `discover --names` added greenhouse/canada and three others from alert
    lines that were not company names, and the only way back was editing
    JSON by hand.
    """
    path = Path(path or CONFIG_PATH)
    cfg = json.loads(path.read_text())
    wanted = {t.strip().lower() for t in tokens if t.strip()}
    keep, removed = [], []
    for board in cfg.get("boards") or []:
        if (board.get("token") or "").lower() in wanted:
            removed.append(board.get("token"))
        else:
            keep.append(board)
    cfg["boards"] = keep
    path.write_text(json.dumps(cfg, indent=2) + "\n")
    missing = sorted(wanted - {r.lower() for r in removed})
    return removed, missing

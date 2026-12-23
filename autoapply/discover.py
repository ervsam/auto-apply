"""Finding companies, rather than being told about them.

Sixty-five boards is a list he typed. The job alerts already sitting in his
inbox name companies every week, and every alert carries links. A link is
better than a company name: `addboard.detect` turns a URL into an ATS and a
token exactly, where a name would have to be guessed at and probed.

Gmail is read through its REST API with the refresh token Job Match already
holds, so this adds no dependency and no second consent screen. Read-only
scope, which is all it has.
"""

from __future__ import annotations

import base64
import pickle
import re
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set

import requests

GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"

# Where Job Match keeps the credentials it already uses.
DEFAULT_TOKEN = (Path.home() / "Desktop/claude/Projects/job-match-intelligence"
                 / "token.pickle")

# Mail that carries job links. Narrower than Job Match's query on purpose:
# this is looking for boards, not for postings to read.
QUERY = ('(from:(linkedin OR indeed OR glassdoor OR ziprecruiter OR greenhouse '
         'OR lever OR ashbyhq OR workday OR jobalerts OR careers) '
         'OR subject:("job alert" OR "jobs for you" OR "new jobs" OR hiring))')

_URL = re.compile(r'https?://[^\s<>"\'\)\]]+')

# Tracking wrappers put the real link in a query parameter.
_WRAPPED = re.compile(r'[?&](?:url|u|redirect|target|dest|link)=([^&]+)')


@dataclass
class Harvest:
    urls: Set[str] = field(default_factory=set)
    messages: int = 0
    errors: List[str] = field(default_factory=list)


def access_token(token_path: Optional[Path] = None) -> str:
    """Refresh Job Match's stored credential into a usable access token."""
    path = Path(token_path or DEFAULT_TOKEN)
    if not path.exists():
        raise FileNotFoundError(
            f"no Gmail credential at {path}. Job Match creates it; run that "
            f"once, or pass --token")
    with path.open("rb") as fh:
        creds = pickle.load(fh)
    if not getattr(creds, "valid", False):
        from google.auth.transport.requests import Request
        creds.refresh(Request())
        with path.open("wb") as fh:          # keep the refreshed token
            pickle.dump(creds, fh)
    return creds.token


def _get(token: str, path: str, **params) -> dict:
    resp = requests.get(f"{GMAIL}/{path}", params=params, timeout=30,
                        headers={"Authorization": f"Bearer {token}"})
    resp.raise_for_status()
    return resp.json()


def _walk_parts(payload: dict) -> Iterable[str]:
    """Every text part of a message, decoded."""
    data = (payload.get("body") or {}).get("data")
    if data:
        yield base64.urlsafe_b64decode(data + "===").decode("utf-8", "replace")
    for part in payload.get("parts") or []:
        yield from _walk_parts(part)


def unwrap(url: str) -> str:
    """The real destination inside a tracking link, if there is one."""
    from urllib.parse import unquote
    m = _WRAPPED.search(url)
    if not m:
        return url
    inner = unquote(m.group(1))
    return inner if inner.startswith("http") else url


def harvest(token: str, days: int = 30, max_messages: int = 120,
            query: str = QUERY) -> Harvest:
    """Job links from recent alert mail."""
    out = Harvest()
    try:
        listing = _get(token, "messages", q=f"{query} newer_than:{days}d",
                       maxResults=max_messages)
    except requests.RequestException as exc:
        out.errors.append(f"search failed: {exc}")
        return out
    for ref in listing.get("messages") or []:
        try:
            msg = _get(token, f"messages/{ref['id']}", format="full")
        except requests.RequestException as exc:
            out.errors.append(f"{ref['id']}: {exc}")
            continue
        out.messages += 1
        for text in _walk_parts(msg.get("payload") or {}):
            for raw in _URL.findall(text):
                out.urls.add(unwrap(raw.rstrip('.,;"\'')))
    return out


def unknown_hosts(urls: Iterable[str], limit: int = 25) -> List[tuple]:
    """Hosts that resolved to no board, by how often they appear.

    The useful half of a failed harvest. 2768 LinkedIn links say nothing;
    a host appearing forty times that happens to be an ATS nobody supports
    says exactly where the coverage gap is.
    """
    import collections
    from urllib.parse import urlparse
    from .addboard import detect
    counts: collections.Counter = collections.Counter()
    for url in urls:
        if not isinstance(detect(url), str):
            continue                      # resolved fine, not interesting
        host = (urlparse(url).netloc or "").lower()
        if host and "linkedin" not in host and "indeed" not in host:
            counts[host] += 1
    return counts.most_common(limit)


def sample(token: str, days: int = 30, sender: str = "linkedin",
           chars: int = 2500) -> str:
    """One alert message as plain text, to write a parser against.

    Guessing at the shape of his mail is how the link harvest ended up
    extracting 4231 URLs and nought boards.
    """
    try:
        listing = _get(token, "messages",
                       q=f"from:{sender} newer_than:{days}d", maxResults=4)
    except requests.RequestException as exc:
        return f"search failed: {exc}"
    for ref in listing.get("messages") or []:
        try:
            msg = _get(token, f"messages/{ref['id']}", format="full")
        except requests.RequestException:
            continue
        for text in _walk_parts(msg.get("payload") or {}):
            # The HTML half is mostly markup; the plain part is what a
            # parser would work on.
            if "<" not in text[:200] and len(text.strip()) > 200:
                return text[:chars]
    return "(no plain-text part found)"


def boards_from(urls: Iterable[str], known: Set[str]) -> tuple:
    """Resolve URLs into board entries, dropping ones already registered.

    Returns (found, skipped_reasons). A URL that resolves to a board he
    already has is not interesting; a URL on an unsupported ATS is, because
    it says which systems are costing him coverage.
    """
    from .addboard import detect
    found, seen, reasons = [], set(), {}
    for url in urls:
        d = detect(url)
        if isinstance(d, str):
            reasons[d] = reasons.get(d, 0) + 1
            continue
        if d.token in known or d.token in seen:
            continue
        seen.add(d.token)
        found.append(d)
    return found, reasons

# Senders whose alerts use a template `alerts` can read.
NAMED_SENDERS = ("linkedin", "indeed")


def _day(msg: dict) -> str:
    """Gmail's internalDate is epoch milliseconds."""
    try:
        return datetime.fromtimestamp(int(msg["internalDate"]) / 1000).date().isoformat()
    except (KeyError, TypeError, ValueError):
        return ""


def alert_texts(token: str, days: int = 30, max_messages: int = 120,
                senders: Iterable[str] = NAMED_SENDERS
                ) -> tuple[List[tuple], List[str]]:
    """The plain-text part of each alert, with the sender it came from.

    Returns ([(sender, text, day received)], errors). The HTML half is mostly markup;
    the plain part is the template the parsers were written against.
    """
    out: List[tuple] = []
    errors: List[str] = []
    for sender in senders:
        try:
            listing = _get(token, "messages",
                           q=f"from:{sender} newer_than:{days}d",
                           maxResults=max_messages)
        except requests.RequestException as exc:
            errors.append(f"{sender}: {exc}")
            continue
        for ref in listing.get("messages") or []:
            try:
                msg = _get(token, f"messages/{ref['id']}", format="full")
            except requests.RequestException as exc:
                errors.append(f"{ref['id']}: {exc}")
                continue
            for text in _walk_parts(msg.get("payload") or {}):
                if "<" not in text[:200] and len(text.strip()) > 200:
                    out.append((sender, text, _day(msg)))
                    break
    return out, errors


def leads(token: str, days: int = 30, max_messages: int = 120,
          senders: Iterable[str] = NAMED_SENDERS) -> tuple[List, List[str]]:
    """Company/role leads named in his alert mail.

    The link harvest got 4231 URLs and no boards, because LinkedIn and
    Indeed wrap every link in their own tracker. The company name in the
    body is the part that survives, and a name plus `probe` reaches a board.
    """
    from .alerts import dedupe, parse
    texts, errors = alert_texts(token, days, max_messages, senders)
    found: List = []
    for sender, text, day in texts:
        found.extend(replace(lead, date=day)
                     for lead in parse(text, source=sender))
    return dedupe(found), errors

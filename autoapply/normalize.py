"""Normalisation used by dedupe.

Deliberately conservative. Over-normalising silently merges genuinely
different roles -- "Senior ML Engineer" is not "ML Engineer" -- and a false
suppression is worse than a duplicate, because he never sees it to correct it.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

# Legal/entity suffixes only. Words that carry meaning ("ai", "labs", "health")
# are left alone on purpose.
_COMPANY_SUFFIXES = {
    "inc", "incorporated", "llc", "llp", "ltd", "limited", "corp",
    "corporation", "co", "gmbh", "plc", "sa", "nv", "bv", "ag", "pty",
    "holdings", "group",
}

# An allowlist, not a blocklist of trackers. ATS URLs carry a long tail of
# search-context junk (keyword, radius, lastSelectedFacet, locationId,
# sessionId, cid ...) and enumerating it is a losing game, so only params that
# actually identify a posting survive.
_ID_PARAMS = {
    "gh_jid", "jobid", "jobids", "job_id", "jk", "jobkey", "ashby_jid",
    "opportunityid", "job_application_id", "id", "jid", "req", "reqid",
    "requisitionid", "postingid", "posting_id", "vacancyid",
}

# A path that identifies one posting has a numeric or long-hex segment
# somewhere in it. "deltacontrols.com/careers/" does not -- and his tracker has
# two different roles behind exactly that URL.
_ID_SEGMENT = re.compile(r"(?:^|[/_-])(?:\d{3,}|[0-9a-f]{8,})(?:$|[/_.-])", re.I)

_WS = re.compile(r"\s+")
_NON_ALNUM = re.compile(r"[^a-z0-9 ]+")
_PARENS = re.compile(r"\([^)]*\)|\[[^\]]*\]")


def norm_company(name: str) -> str:
    """'Scribd, Inc.' -> 'scribd'; 'Sanctuary AI' -> 'sanctuary ai'."""
    s = (name or "").lower()
    s = _PARENS.sub(" ", s)
    s = _NON_ALNUM.sub(" ", s)
    tokens = [t for t in _WS.split(s) if t]
    while tokens and tokens[-1] in _COMPANY_SUFFIXES:
        tokens.pop()
    return " ".join(tokens)


def norm_title(title: str) -> str:
    """Lowercase, drop parentheticals and punctuation. Seniority words stay."""
    s = (title or "").lower()
    s = _PARENS.sub(" ", s)
    s = re.split(r"\s+[-–|]\s+(?:remote|hybrid|on-?site)\b", s)[0]
    s = _NON_ALNUM.sub(" ", s)
    return " ".join(t for t in _WS.split(s) if t)


def norm_url(url: str) -> str:
    """Canonical form: https, no www, no trailing slash, identifier params only."""
    if not url:
        return ""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return url.strip().lower()
    if not parts.netloc:
        # "Indeed", "LinkedIn" and other free-text entries in the sheet.
        return ""
    host = parts.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    path = (parts.path or "").rstrip("/")
    kept = sorted(
        (k, v) for k, v in parse_qsl(parts.query, keep_blank_values=False)
        if k.lower() in _ID_PARAMS
    )
    return urlunsplit(("https", host, path, urlencode(kept), ""))


def url_identifies_posting(url: str) -> bool:
    """Is this URL specific to one posting, or a generic careers page?

    Only URLs that pass this are used for exact-match dedupe. Matching on
    'company.com/careers/' would collide every role at that company.
    """
    normalised = norm_url(url)
    if not normalised:
        return False
    parts = urlsplit(normalised)
    if parts.query:                      # an allowlisted id param survived
        return True
    return bool(_ID_SEGMENT.search(parts.path))

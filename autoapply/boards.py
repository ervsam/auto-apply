"""Board registry, loaded from config/boards.json so it can be edited without code changes."""

from __future__ import annotations

import os
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "boards.json"
PRIVATE_PATH = CONFIG_PATH.with_name("private.json")

# Sources a fetcher exists for. Anything else means "probe has not resolved it".
FETCHABLE_SOURCES = ("greenhouse", "ashby", "lever", "breezy", "bamboohr",
                     "workday", "smartrecruiters", "rippling", "workable",
                     "jazzhr")

# Workday cannot be discovered by asking: its board lives at a per-tenant host
# and site that no GET will reveal. Those entries are configured, never probed.
# JazzHR is here because its board is an HTML page and the probe reads JSON.
# Workable is here because guessing a slug from a name finds other companies:
# by 2026-12-21 that had already put Portofino Bakery in as Google and a
# Louisiana engineering firm in as RBC. Both are added from a job link only.
NON_PROBEABLE_SOURCES = ("workday", "jazzhr", "workable")

# Sources a job URL names outright, so `add` records them instead of writing
# "unknown" and waiting for a probe. SmartRecruiters is here for a second
# reason: its API answers 200 for any slug, so a probe cannot confirm a board
# that has no openings today, while the URL it came from can.
# Workable is here for the same reason: on 2026-12-21 the slug "valsoft"
# answered 200 with no jobs while the real board, "valsoft-corp", had 282.
URL_RESOLVED_SOURCES = ("workday", "smartrecruiters", "workable", "jazzhr")


@dataclass
class Board:
    token: str
    source: str = "unknown"
    display_name: str | None = None
    enabled: bool = True
    host: str | None = None      # Workday only, e.g. clio.wd3.myworkdayjobs.com
    site: str | None = None      # Workday only, e.g. ClioCareerSite

    @property
    def company(self) -> str:
        return self.display_name or self.token


def _word_pattern(markers: List[str]):
    """Match each marker on word boundaries, so 'ai' does not match 'maintain'."""
    if not markers:
        return None
    alts = "|".join(re.escape(m.strip()) for m in markers if m.strip())
    return re.compile(r"(?<![a-z0-9])(?:" + alts + r")(?![a-z0-9])", re.I)


@dataclass
class TitleFilter:
    include_any: List[str]
    exclude_any: List[str]

    def __post_init__(self):
        self._include = _word_pattern(self.include_any)
        self._exclude = _word_pattern(self.exclude_any)

    def keep(self, title: str) -> bool:
        t = (title or "").lower()
        if self._exclude and self._exclude.search(t):
            return False
        if self._include is None:
            return True
        if self._include.search(t):
            return True
        # A parenthetical can split a phrase: "Data (Python) Developer" is a
        # data developer role. Try again with the brackets removed.
        stripped = re.sub(r"\s+", " ",
                          re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", t)).strip()
        return bool(self._include.search(stripped))


# Words that carry no place: what is left of "Remote", "Hybrid - 2 Locations"
# or "Multiple offices" once the punctuation and digits are gone. A string
# made only of these names nowhere, and is kept under keep_unknown. "Global"
# and "Worldwide" are deliberately absent: they do name a scope, and it is not
# Canada.
# A UK postcode ("EC2V 7HR", "SW1A 1AA"). Artefact's London office is given
# as "17th Floor, 5 Aldermanbury Square, London, EC2V 7HR", with no country
# anywhere in it, and London is a real Ontario city with real jobs -- so the
# postcode, not the city name, is what settles that one.
_UK_POSTCODE = re.compile(r"\b[a-z]{1,2}\d[a-z\d]?\s*\d[a-z]{2}\b", re.I)

PLACELESS_WORDS = {
    "remote", "hybrid", "onsite", "on", "site", "in", "office", "offices",
    "flexible", "anywhere", "various", "multiple", "several", "location",
    "locations", "home", "wfh", "work", "from", "and", "or", "the", "other",
    "tbd", "na", "n", "a", "x",
}


_BC_CITIES = {"delta", "richmond", "surrey", "victoria"}
_JOB_PLACE = re.compile(
    r"\b(?:locat\w+|based|on-?site|hybrid|in-office|remote|relocat\w+|resid\w+|"
    r"live|commut\w+|this (?:role|position|job)|"
    r"(?:authori[sz]ed|eligib\w+|entitled|permit\w*|right|able) (?:\w+ ){0,2}work)\b")
_OTHER_COUNTRY = re.compile(
    r"\bu\.s\.|\b(?:usa?|united states|uk|united kingdom|england|europe|"
    r"asia|emea|apac|ireland|india|australia|germany|france|singapore|"
    r"global(?:ly)?|worldwide)\b")


@dataclass
class LocationFilter:
    """Keeps Canada, keeps strings that name nowhere, drops the rest.

    He is open to relocating within Canada, so country is a hard constraint
    rather than a preference. Canada markers are checked first, so a posting
    listing several cities including a Canadian one survives.

    **A string that names a place it cannot place is dropped, not kept**
    (changed 2026-12-20). Until then the rule was the deduper's
    suppress-on-certainty: keep anything not provably foreign. That works for
    a denylist of countries and fails completely for one of city names, which
    is what this grew into -- 280 markers that still missed every full street
    address. On 2026-12-20, 11 of the 42 roles in the apply queue were
    foreign and they held the top four places: "Stationsplein 32, 3511 ED
    Utrecht" names no country, "Casablanca" was spelt Maroc, "Sunnyvale"
    carried no state, and "London, EC2V 7HR" could as well have been Ontario.
    Each was tailored, at model cost, and ranked above Vancouver.

    The denylist is kept as a short circuit, not as the thing that decides.
    What decides now is whether the string names somewhere, which is testable
    without enumerating the world: strip the punctuation and digits, and if a
    word survives that is not in PLACELESS_WORDS, the posting names a place.
    If that place were Canadian, canada_any would have matched it, so an
    unmatched place is foreign or unknown enough not to spend an hour on.

    The risk this takes is a Canadian town missing from canada_any, so the
    tracker test in tests/test_filters.py re-checks every location he has
    actually applied to.
    """

    canada_any: List[str]
    foreign_any: List[str]
    keep_unknown: bool = True
    # Cities that are Canadian only until something foreign is named in the
    # same string. Surrey is also in England, Richmond in Virginia, Victoria
    # in Australia, Cambridge in Massachusetts. Checked after foreign_any, so
    # "Richmond, VA" is dropped and a bare "Richmond" is kept. Found
    # by checking the filter against real postings.
    canada_weak: List[str] = field(default_factory=list)

    def keep(self, location: str) -> bool:
        # Runs of whitespace collapsed, because Workday writes
        # "Nottingham,  Eng" with two spaces and a marker of ", eng" would
        # never match it.
        t = re.sub(r"\s+", " ", (location or "")).strip().lower()
        if not t:
            return self.keep_unknown
        if any(m in t for m in self.canada_any):
            return True
        if any(m in t for m in self.foreign_any) or _UK_POSTCODE.search(t):
            return False
        if any(m in t for m in self.canada_weak):
            return True
        return self.keep_unknown if self.names_nowhere(t) else False

    def is_canada(self, location: str) -> bool:
        """Does the string itself say Canada? `keep` also passes unknowns."""
        t = re.sub(r"\s+", " ", (location or "")).strip().lower()
        if any(m in t for m in self.canada_any):
            return True
        # "London" alone does not say Canada; see `settled_by`.
        return False

    def is_shared_name(self, location: str) -> bool:
        """A city Canada shares with somewhere else, and nothing to settle it."""
        t = re.sub(r"\s+", " ", (location or "")).strip().lower()
        return (any(m in t for m in self.canada_weak)
                and not any(m in t for m in self.canada_any)
                and not any(m in t for m in self.foreign_any)
                and not _UK_POSTCODE.search(t))

    def settled_by(self, location: str, text: str) -> bool:
        """Does the posting put this job in Canada?

        `keep` lets a bare "London" through because the location is read
        before the posting is. On 2026-12-22 that let 16 jobs at one firm in London,
        England through, and one was tailored. Its postings do say
        "Canada", in a list of where the firm has offices, so the word alone
        is not enough: the sentence has to be about where this job is, and
        name no other country.
        """
        if not self.is_shared_name(location):
            return True
        place = location.lower()
        cities = [c for c in self.canada_weak if c in place]
        for line in re.split(r"\n+|(?<=[.!?;])\s+", text or ""):
            low = line.lower()
            for city in cities:
                province, short = (("british columbia", r"b\.?c\.?")
                                   if city in _BC_CITIES else ("ontario", "on"))
                if re.search(re.escape(city) + r"\s*[,(]\s*(?:" + province
                             + "|" + short + r"|canada)(?![a-z])", low):
                    return True
                if (re.search(r"\b(?:canada|" + province + r")\b", low)
                        and _JOB_PLACE.search(low)
                        and not _OTHER_COUNTRY.search(low)):
                    return True
        return False

    @staticmethod
    def names_nowhere(text: str) -> bool:
        """True when nothing is left of the string but filler."""
        words = [w for w in re.split(r"[^a-z\u00c0-\u024f]+", text.lower()) if w]
        return all(w in PLACELESS_WORDS for w in words)


def load_config(path: Path | None = None
                ) -> tuple[List[Board], TitleFilter, LocationFilter]:
    path = path or CONFIG_PATH
    data = json.loads(path.read_text())
    boards = [
        Board(
            token=b["token"],
            source=b.get("source", "unknown"),
            display_name=b.get("display_name"),
            enabled=b.get("enabled", True),
            host=b.get("host"),
            site=b.get("site"),
        )
        for b in data.get("boards", [])
    ]
    tf = data.get("title_prefilter", {})
    lf = data.get("location_filter", {})
    return (
        boards,
        TitleFilter(
            include_any=[s.lower() for s in tf.get("include_any", [])],
            exclude_any=[s.lower() for s in tf.get("exclude_any", [])],
        ),
        LocationFilter(
            canada_any=[s.lower() for s in lf.get("canada_any", [])],
            foreign_any=[s.lower() for s in lf.get("foreign_any", [])],
            keep_unknown=lf.get("keep_unknown", True),
            canada_weak=[s.lower() for s in lf.get("canada_weak", [])],
        ),
    )


def load_paths(path: Path | None = None) -> dict:
    """Output locations for tailored resumes and vault notes.

    A relative path is resolved against the repo root, so the default output
    folder travels with the checkout instead of being pinned to one machine.
    """
    data = json.loads((path or CONFIG_PATH).read_text())
    raw = data.get("paths") or {}
    root = (path or CONFIG_PATH).resolve().parent.parent
    # An override for a machine where the resume sits elsewhere, so the config
    # does not have to be edited to run the tool from another checkout.
    env = os.environ.get("AUTOAPPLY_RESUME_BASE")
    if env:
        raw = dict(raw, resume_base=env)
    out = {}
    for k, v in raw.items():
        if k.startswith("_"):
            continue
        q = Path(v).expanduser()
        out[k] = q if q.is_absolute() else root / q
    return out


def load_max_age_days(path: Path | None = None) -> float | None:
    """Sourcing-time recency cutoff. Stale postings are not worth analysing."""
    data = json.loads((path or CONFIG_PATH).read_text())
    v = data.get("max_age_days")
    return float(v) if v else None


def load_do_not_check(path: Path | None = None) -> set[str]:
    """Companies he has decided to stop checking. His decision, so it blocks.

    The names are "do_not_check" in config/private.json, which is not in git.
    """
    from .normalize import norm_company
    try:
        data = json.loads((path or PRIVATE_PATH).read_text())
    except OSError:
        return set()
    names = data.get("do_not_check") or []
    return {norm_company(n) for n in names if n}


# A board earns a place in the daily run by having produced something. The
# rest are swept weekly. With 65 boards the whole list is cheap; at several
# hundred it is not, and most of them post nothing in a given week.
ACTIVE_DAYS = 45


def record_activity(kept: dict[str, int], when: str,
                    path: Path | None = None) -> None:
    """Note which boards produced a posting, so the daily run can skip the
    ones that have gone quiet. Boards absent from `kept` are untouched."""
    path = path or CONFIG_PATH
    data = json.loads(path.read_text())
    for b in data.get("boards", []):
        n = kept.get(b["token"])
        if n is None:
            continue
        b["last_fetched"] = when
        if n:
            b["last_kept"] = when
    path.write_text(json.dumps(data, indent=2) + "\n")


def active_tokens(when: str, days: int = ACTIVE_DAYS,
                  path: Path | None = None) -> set:
    """Boards worth fetching today: the productive ones, plus any never
    fetched — a new board has to get one chance to show what it posts."""
    from datetime import date, timedelta
    cutoff = (date.fromisoformat(when) - timedelta(days=days)).isoformat()
    out = set()
    for b in json.loads((path or CONFIG_PATH).read_text()).get("boards", []):
        last_kept = b.get("last_kept")
        if last_kept is None or last_kept >= cutoff:
            out.add(b["token"])
    return out


def probed_sources(path: Path | None = None) -> set:
    """The ATS set the registry was last probed against.

    Adding a fetcher does not re-examine anything on its own. Rippling went in
    on 2026-12-08 and the 14 tokens sitting at "unreachable" stayed
    unreachable, when one of them may well be a Rippling board. This is how
    `run` notices the code can now read a system it could not before.
    """
    data = json.loads((path or CONFIG_PATH).read_text())
    return set(data.get("probed_sources") or [])


def save_probed_sources(path: Path | None = None) -> None:
    path = path or CONFIG_PATH
    data = json.loads(path.read_text())
    data["probed_sources"] = sorted(FETCHABLE_SOURCES)
    path.write_text(json.dumps(data, indent=2) + "\n")


def save_sources(resolved: dict[str, str], path: Path | None = None) -> None:
    """Write probe results back into the config, leaving everything else as-is."""
    path = path or CONFIG_PATH
    data = json.loads(path.read_text())
    for b in data.get("boards", []):
        verdict = resolved.get(b["token"])
        if verdict is None:
            continue
        if b.get("source") in NON_PROBEABLE_SOURCES:
            # Nothing a probe returns is news about these. A verdict here is
            # the probe failing to reach a host it was never able to ask.
            continue
        b["source"] = verdict
        # Re-enable on success: a board switched off by one transient failure
        # must come back when a later probe reaches it.
        b["enabled"] = verdict in FETCHABLE_SOURCES
    path.write_text(json.dumps(data, indent=2) + "\n")

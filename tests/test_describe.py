"""Description extraction tests.

Payload shapes verified against live responses on 2026-11-27.
"""

import json
import tempfile
from datetime import timezone
from pathlib import Path

from autoapply.describe import Cache, Description, _from_payload, html_to_text
from autoapply.models import Posting


def test_greenhouse_double_escaping_is_undone():
    """Greenhouse escapes its HTML, so entities need unescaping twice."""
    raw = ("&lt;div&gt;&lt;p&gt;About us&lt;/p&gt;&lt;h3&gt;Requirements&lt;/h3&gt;"
           "&lt;ul&gt;&lt;li&gt;5+ years&lt;/li&gt;&lt;li&gt;Python &amp;amp; PyTorch"
           "&lt;/li&gt;&lt;/ul&gt;&lt;/div&gt;")
    out = html_to_text(raw)
    assert "<" not in out and "&amp;" not in out
    assert "5+ years" in out and "Python & PyTorch" in out


def test_line_structure_survives_so_required_section_still_works():
    """`required_section` splits on headings, so newlines have to be kept."""
    from autoapply.gates import required_section
    raw = "<p>We use Kafka</p><h3>Requirements</h3><ul><li>2 years Python</li></ul>"
    sec = required_section(html_to_text(raw))
    assert "Python" in sec and "Kafka" not in sec


def test_ashby_body_comes_free_from_the_payload():
    p = Posting("ashby", "cohere", "Cohere", "SWE", "u", "1",
                raw={"descriptionPlain": "WHO ARE WE?\nCohere is..."})
    d = _from_payload(p)
    assert d.ok and d.source == "payload"
    assert "Cohere is" in d.text


def test_lever_body_is_assembled_from_its_three_fields():
    """Lever splits the posting into an opening, bulleted lists and notes."""
    p = Posting("lever", "waabi", "Waabi", "RE", "u", "1", raw={
        "descriptionBodyPlain": "Overview of the role",
        "lists": [{"text": "Requirements", "content": "<li>3+ years</li>"}],
        "additionalPlain": "Waabi is an equal opportunity employer",
    })
    d = _from_payload(p)
    assert "Overview of the role" in d.text
    assert "Requirements" in d.text and "3+ years" in d.text
    assert "equal opportunity" in d.text


def test_breezy_is_reported_as_unsupported_not_silently_empty():
    from autoapply.describe import describe
    d = describe(Posting("breezy", "pixieset", "Pixieset", "t", "u", "1"))
    assert not d.ok and "detail endpoint" in d.error


def test_cache_round_trip_keeps_the_real_date():
    with tempfile.TemporaryDirectory() as tmp:
        c = Cache(Path(tmp))
        p = Posting("workday", "clio", "Clio", "Technical Trainer", "u", "BF-REQ-3525")
        assert c.get(p) is None
        from datetime import datetime
        c.put(p, Description(text="body text",
                             posted_at=datetime(2026, 11, 19, tzinfo=timezone.utc),
                             country="United Kingdom"))
        hit = c.get(p)
        assert hit is not None and hit.source == "cache"
        assert hit.text == "body text"
        assert hit.posted_at.day == 19, "the real date must survive the cache"
        assert hit.country == "United Kingdom"


def test_cache_does_not_store_failures():
    """A failed fetch must not be cached, or the next run inherits the failure."""
    with tempfile.TemporaryDirectory() as tmp:
        c = Cache(Path(tmp))
        p = Posting("greenhouse", "affirm", "Affirm", "t", "u", "1")
        c.put(p, Description(error="HTTP 429"))
        assert c.get(p) is None
        assert c.writes == 0


def test_detail_keys_survive_the_shortlist_round_trip():
    """Workday's detail URL is built from host and site, which come from the
    board config and not the payload — so they have to ride along in the JSON."""
    p = Posting("workday", "clio", "Clio", "t", "u", "R1", raw={
        "externalPath": "/job/London/Technical-Trainer_BF-REQ-3525",
        "_host": "clio.wd3.myworkdayjobs.com", "_site": "ClioCareerSite",
        "bulletFields": ["BF-REQ-3525"], "postedOn": "Posted 8 Days Ago",
    })
    d = json.loads(json.dumps(p.to_dict()))
    assert "raw" not in d
    assert d["detail"]["_host"] == "clio.wd3.myworkdayjobs.com"
    assert d["detail"]["_site"] == "ClioCareerSite"
    assert d["detail"]["externalPath"].startswith("/job/")
    assert "bulletFields" not in d.get("detail", {}), "only the three keys ride along"


# --- the two body fetchers added 2026-12-08 ------------------------------
# A source with a board fetcher but none here produces a Description with no
# text, and a posting with no text is skipped before the model sees it. Both
# shipped that way for a day.

_SR_DETAIL = {
    "id": "744000165853398",
    "releasedDate": "2026-12-07T22:42:23.557Z",
    "location": {"city": "Ottawa", "country": "ca"},
    "experienceLevel": {"id": "mid_senior_level", "label": "Mid-Senior Level"},
    "jobAd": {"sections": {
        "companyDescription": {"title": "Company Description",
                               "text": "<p>We build bold.</p>"},
        "jobDescription": {"title": "Job Description",
                           "text": "<p>You will lead the platform.</p>"},
        "qualifications": {"title": "Qualifications",
                           "text": "<ul><li>10+ years of experience.</li></ul>"},
        "additionalInformation": {"title": "Additional Information",
                                  "text": "<p>$120,000 - $160,000 CAD.</p>"},
    }},
}

_RIPPLING_DETAIL = {
    "uuid": "3540664e",
    "name": "Data (Python) Developer",
    "createdOn": "2026-12-02T11:25:30.016000-08:00",
    "description": {
        "company": "<div><p>DarkVision is a Vancouver-based tech company.</p></div>",
        "role": "<div><h5>Your Job</h5><p>Experience developing production "
                "code in Python.</p></div>",
    },
}


class _OneShot:
    def __init__(self, payload):
        self.payload = payload
        self.urls = []

    def request(self, method, url, timeout=None, **kw):
        self.urls.append(url)

        class R:
            status_code = 200

            def raise_for_status(self):
                return None

            def json(self_inner):
                return self.payload
        return R()


def _posting(source, org="GDMSI", external_id="744000165853398"):
    from autoapply.models import Posting
    return Posting(source, org, "Co", "A role", "u", external_id, "")


def test_smartrecruiters_sections_keep_their_headings():
    """`required_section` splits the text on headings to find the
    qualifications, so flattening the four sections would hide which list is
    which."""
    from autoapply.describe import _smartrecruiters

    s = _OneShot(_SR_DETAIL)
    d = _smartrecruiters(_posting("smartrecruiters"), s)
    assert "v1/companies/GDMSI/postings/744000165853398" in s.urls[0]
    assert "Qualifications" in d.text and "10+ years of experience" in d.text
    assert d.text.index("Company Description") < d.text.index("Job Description")
    assert "<p>" not in d.text
    assert d.posted_at is not None and d.posted_at.day == 7
    assert d.country == "CA"
    assert d.min_experience == "Mid-Senior Level"


def test_a_smartrecruiters_ad_with_no_sections_is_empty_not_broken():
    from autoapply.describe import _smartrecruiters

    d = _smartrecruiters(_posting("smartrecruiters"), _OneShot({"jobAd": {}}))
    assert d.text == "" and not d.ok


def test_rippling_leads_with_the_role_not_the_company_boilerplate():
    """The gates read the top of the text for the qualifications; three
    paragraphs about the company push them down."""
    from autoapply.describe import _rippling

    s = _OneShot(_RIPPLING_DETAIL)
    d = _rippling(_posting("rippling", org="darkvision", external_id="3540664e"), s)
    assert "board/darkvision/jobs/3540664e" in s.urls[0]
    assert d.text.index("production code in Python") < \
        d.text.index("Vancouver-based tech company")
    assert "<div>" not in d.text


def test_ripplings_detail_supplies_the_date_its_index_lacks():
    """And the offset in the string is kept: forcing UTC on a -08:00 timestamp
    moves the posting eight hours later than it was published."""
    from autoapply.describe import _rippling

    d = _rippling(_posting("rippling", org="darkvision"),
                  _OneShot(_RIPPLING_DETAIL))
    assert d.posted_at is not None
    assert d.posted_at.utcoffset().total_seconds() == -8 * 3600
    assert (d.posted_at.year, d.posted_at.month, d.posted_at.day) == (2026, 12, 2)


def test_every_fetchable_source_can_have_its_body_read():
    """The gap that let two sources ship without this: a board fetcher with no
    body fetcher sources roles into a dead end."""
    from autoapply.describe import (FETCHERS, FREE_SOURCES,
                                    UNSUPPORTED_SOURCES)
    from autoapply.boards import FETCHABLE_SOURCES

    covered = set(FETCHERS) | set(FREE_SOURCES) | set(UNSUPPORTED_SOURCES)
    missing = sorted(set(FETCHABLE_SOURCES) - covered)
    assert not missing, f"no way to read a posting body for: {missing}"

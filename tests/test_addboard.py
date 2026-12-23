"""Board detection from job URLs. Every URL here is from his tracker."""

from autoapply.addboard import detect


def _d(url):
    r = detect(url)
    assert not isinstance(r, str), f"{url} -> {r}"
    return r


def test_each_supported_system_is_recognised():
    assert (_d("https://jobs.lever.co/waabi/b8498714").source,
            _d("https://jobs.lever.co/waabi/b8498714").token) == ("lever", "waabi")
    assert _d("https://job-boards.greenhouse.io/affirm/jobs/7719653003").token == "affirm"
    assert _d("https://jobs.ashbyhq.com/cohere/4a3c3eb2").token == "cohere"
    assert _d("https://pixieset.breezy.hr/p/2867da97f1ac").token == "pixieset"
    assert _d("https://d3security.bamboohr.com/careers/42").token == "d3security"


def test_workday_yields_all_three_parts():
    d = _d("https://clio.wd3.myworkdayjobs.com/en-US/ClioCareerSite/job/London/T_BF-1")
    assert (d.source, d.token, d.host, d.site) == (
        "workday", "clio", "clio.wd3.myworkdayjobs.com", "ClioCareerSite")
    # No locale segment, and a three-digit shard.
    d2 = _d("https://alsglobal.wd103.myworkdayjobs.com/External/job/North-Van/J_R7444")
    assert (d2.token, d2.site) == ("alsglobal", "External")


def test_url_encoded_slugs_are_decoded():
    """Ashby allows spaces in org slugs."""
    d = _d("https://jobs.ashbyhq.com/Blackpoint%20Cyber/3e14cd73")
    assert d.token == "blackpoint cyber"


def test_unsupported_hosts_say_which_system_they_are():
    for url, expect in [
        ("https://careers2-planview.icims.com/jobs/5080/x/job", "iCIMS"),
        ("https://efpv.fa.us6.oraclecloud.com/hcmUI/x", "Oracle"),
        ("https://www.linkedin.com/jobs/view/4469796395/", "LinkedIn"),
        ("https://grnh.se/582dpah64us", "short link"),
    ]:
        r = detect(url)
        assert isinstance(r, str) and expect.lower() in r.lower(), (url, r)


def test_non_urls_are_rejected():
    assert isinstance(detect("Indeed"), str)
    assert isinstance(detect(""), str)


def test_a_wrong_add_can_be_undone(tmp=None):
    """greenhouse/canada came from an alert line that was not a company."""
    import json
    import tempfile
    from pathlib import Path

    from autoapply.addboard import forget

    cfg = {"boards": [{"token": "canada", "source": "greenhouse"},
                      {"token": "waabi", "source": "lever"},
                      {"token": "Gigi", "source": "ashby"}]}
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "boards.json"
        path.write_text(json.dumps(cfg))
        removed, missing = forget(["canada", "gigi", "nosuch"], path=path)
        assert sorted(r.lower() for r in removed) == ["canada", "gigi"]
        assert missing == ["nosuch"]
        left = json.loads(path.read_text())["boards"]
        assert [b["token"] for b in left] == ["waabi"]


# --- SmartRecruiters, and the hint for a careers page ---------------------

def test_smartrecruiters_is_read_off_the_url():
    """It was on the unsupported list until 7 Dec 2026. The slug is the first
    path segment, and the API accepts it in any case."""
    d = _d("https://jobs.smartrecruiters.com/GDMSI/"
           "744000164648598-junior-technical-infrastructure-analyst"
           "?utm_source=northerndev")
    assert (d.source, d.token) == ("smartrecruiters", "gdmsi")
    assert _d("https://careers.smartrecruiters.com/Shopify").token == "shopify"


def test_a_smartrecruiters_board_does_not_wait_for_a_probe():
    """The URL names the system, and an empty board cannot be confirmed by
    asking -- the API answers 200 for any slug."""
    assert not _d("https://jobs.smartrecruiters.com/GDMSI/744000164648598").needs_probe


def test_an_apply_widget_is_not_mistaken_for_a_company():
    r = detect("https://jobs.smartrecruiters.com/oneclick-ui/company/84/"
               "publication/9f2?dcr_ci=Company")
    assert isinstance(r, str) and "widget" in r


def test_add_records_a_url_resolved_source_but_defers_the_rest():
    import json
    import tempfile
    from pathlib import Path

    from autoapply.addboard import add

    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "boards.json"
        path.write_text(json.dumps({"boards": []}))
        added, _ = add([_d("https://jobs.smartrecruiters.com/GDMSI/7440001"),
                        _d("https://jobs.lever.co/waabi/b8498714")], path=path)
        assert added == 2
        by_token = {b["token"]: b for b in json.loads(path.read_text())["boards"]}
        assert by_token["gdmsi"]["source"] == "smartrecruiters"
        assert by_token["waabi"]["source"] == "unknown", (
            "a probeable source is still the probe's to confirm")


def test_a_careers_page_refusal_is_a_known_string_the_cli_can_act_on():
    """`add` prints the click-Apply hint once when this comes back, so the
    message has to be matchable, not just readable."""
    from autoapply.addboard import UNRECOGNISED, VANITY_HINT

    assert detect("https://careers.qualcomm.com/careers/job/446717859953") == (
        UNRECOGNISED)
    assert detect("https://careers.manulife.com/global/en/job/MFZ/x") == UNRECOGNISED
    assert "Apply" in VANITY_HINT and "address bar" in VANITY_HINT


def test_the_hint_is_printed_once_however_many_urls_failed():
    import argparse
    import io
    import sys

    from autoapply.cli import cmd_add

    args = argparse.Namespace(
        urls=["https://careers.qualcomm.com/careers/job/1",
              "https://careers.manulife.com/global/en/job/2"],
        from_tracker=False, forget=None, write=False)
    err = io.StringIO()
    real, sys.stderr = sys.stderr, err
    try:
        cmd_add(args)
    finally:
        sys.stderr = real
    assert err.getvalue().count("click Apply") == 1
    assert err.getvalue().count("cannot use") == 2


def test_rippling_is_read_off_the_url():
    """It was on the unsupported list until 2026-12-08. DarkVision runs on it
    and he has applied there twice, so the board was never registered."""
    d = _d("https://ats.rippling.com/darkvision/jobs/"
           "3540664e-9d4b-46f2-87fd-0c031c63feed?jobSite=LinkedIn")
    assert (d.source, d.token) == ("rippling", "darkvision")
    assert d.needs_probe, "an unknown slug 404s, so probing confirms it"


# --- what a pasted batch actually contains -------------------------------

def test_a_link_without_a_scheme_is_still_a_link():
    """Copying out of Discord or a newsletter drops it, and "not a URL:
    'job.northern.dev/intuit-swe-1-...'" is a silly thing to say about
    something that plainly is one."""
    d = _d("jobs.lever.co/waabi/b8498714")
    assert (d.source, d.token) == ("lever", "waabi")
    assert d.url.startswith("https://"), "the scheme is filled in"


def test_prose_is_still_not_a_url():
    for junk in ("Indeed", "", "some words here", "the lever posting"):
        r = detect(junk)
        assert isinstance(r, str) and r.startswith("not a URL"), junk


def test_a_redirector_is_recognised_without_being_fetched():
    from autoapply.addboard import is_redirector

    assert is_redirector("https://job.northern.dev/veeva-systems-sdet-a14d14ad")
    assert is_redirector("https://grnh.se/582dpah64us")
    assert not is_redirector("https://jobs.lever.co/waabi/abc")


def test_resolving_a_redirector_uses_where_it_landed():
    from autoapply.addboard import detect, resolve_redirect

    class FakeResp:
        url = "https://jobs.lever.co/waabi/b8498714?utm_source=northerndev"

    class FakeSession:
        def __init__(self):
            self.asked = []

        def get(self, url, **kw):
            self.asked.append((url, kw.get("allow_redirects")))
            return FakeResp()

    s = FakeSession()
    landed = resolve_redirect("https://job.northern.dev/waabi-swe-abc", s)
    assert s.asked == [("https://job.northern.dev/waabi-swe-abc", True)]
    assert detect(landed).token == "waabi"


def test_a_board_url_is_never_fetched_to_resolve_it():
    """The request is only worth making for a host that is known to redirect."""
    from autoapply.addboard import resolve_redirect

    class Boom:
        def get(self, *a, **kw):
            raise AssertionError("a real board must not be fetched")

    url = "https://jobs.lever.co/waabi/abc"
    assert resolve_redirect(url, Boom()) == url


def test_a_redirector_that_will_not_resolve_is_not_an_error():
    from autoapply.addboard import resolve_redirect

    class Dead:
        def get(self, *a, **kw):
            raise OSError("no network")

    url = "https://job.northern.dev/x"
    assert resolve_redirect(url, Dead()) == url


def test_dayforce_says_what_it_is_and_why_not():
    r = detect("https://jobs.dayforcehcm.com/en-CA/eclipse/CANDIDATEPORTAL/jobs/4345")
    assert isinstance(r, str) and "Dayforce" in r
    assert "no public endpoint" in r

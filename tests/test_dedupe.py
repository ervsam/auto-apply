from datetime import datetime, timezone

from autoapply.dedupe import STALE_AFTER_DAYS, dedupe
from autoapply.models import Posting
from tests.fixtures import tracker_rows

# Fixed "now" so staleness assertions do not rot.
NOW = datetime(2026, 11, 27, tzinfo=timezone.utc)


def p(company, title, url, external_id="", source="greenhouse", org="x"):
    return Posting(source=source, org=org, company=company, title=title,
                   url=url, external_id=external_id)


def _one(posting):
    return dedupe([posting], tracker_rows(), now=NOW)


def test_same_posting_different_tracking_param_is_suppressed():
    r = _one(p("Hooli", "Applied Machine Learning Scientist (Remote)",
               "https://job-boards.greenhouse.io/hooli/jobs/1000000001?gh_src=ZZZZZ",
               "1000000001", org="hooli"))
    assert r.kept == []
    assert r.suppressed[0].tier == "url"


def test_a_recent_application_is_never_recommended_again():
    """Applied to within the previous two months, so suppressed outright."""
    aug17 = datetime(2026, 8, 17, tzinfo=timezone.utc)
    for company, title, url in [
        ("Initrode", "AI Application QA Specialist",
         "https://xxxx.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_2001/job/10001/"),
        ("Vandelay", "AI/ML Developer, IT",
         "https://vandelay.wd10.myworkdayjobs.com/en-US/VI/job/Vancouver-BC/AI-ML-Developer--IT_JR100001-1"),
    ]:
        r = dedupe([p(company, title, url)], tracker_rows(), now=aug17)
        assert r.kept == [], f"{company} should not be re-recommended"
        assert r.suppressed[0].tier in ("url", "company_title")


def test_ashby_id_matches_even_on_a_different_url():
    r = _one(p("Wonka", "ML Engineer New Grad",
               "https://jobs.ashbyhq.com/wonka/00000000-0000-4000-8000-000000000001/application",
               "00000000-0000-4000-8000-000000000001", source="ashby", org="wonka"))
    assert r.kept == []
    assert r.suppressed[0].tier in ("url", "id_in_url")


def test_recent_company_title_match_is_suppressed():
    r = _one(p("Tyrell", "Junior Software Developer",
               "https://tyrell.com/careers/other-link", org="tyrell"))
    assert r.kept == []
    assert r.suppressed[0].tier == "company_title"


def test_legacy_company_title_match_goes_to_review_not_suppression():
    """The same title months later is usually a re-posting."""
    r = _one(p("Globex", "Machine Learning Scientist",
               "https://globex.avature.net/en_US/careers/JobDetail/100009"))
    assert len(r.kept) == 1, "a months-old match must not be hidden"
    assert r.review[0].tier == "company_title_stale"


def test_umbrella_reposting_also_surfaces():
    r = _one(p("Umbrella", "AI Developer (LLM & Agentic Systems)",
               "https://yyyy.fa.ca3.oraclecloud.com/hcmUI/CandidateExperience/fr-CA/sites/CX_2001/job/10009"))
    assert len(r.kept) == 1
    assert r.review[0].tier == "company_title_stale"


def test_near_title_is_flagged_but_kept():
    r = _one(p("Acme", "Machine Learning Engineer III (Fraud)",
               "https://job-boards.greenhouse.io/acme/jobs/9999999999", org="acme"))
    assert len(r.kept) == 1
    assert r.review[0].tier == "fuzzy_title"


def test_company_legal_suffix_does_not_defeat_matching():
    """'Wayne' must reach the tracker's 'Wayne, Inc.' row. The application is
    from March, so the correct outcome is a flag, not a silent drop."""
    r = _one(p("Wayne", "Machine Learning Engineer",
               "https://jobs.ashbyhq.com/WayneInc/other-id", source="ashby", org="WayneInc"))
    assert r.review and r.review[0].tier == "company_title_stale"
    assert r.review[0].tracker_row.company == "Wayne, Inc."


def test_open_rows_do_not_suppress():
    """An 'Open' row is a lead not acted on yet: still show it."""
    r = _one(p("Cyberdyne", "Senior Software Developer - Artificial Intelligence",
               "https://grnh.se/000000us"))
    assert len(r.kept) == 1


def test_genuinely_new_posting_is_kept():
    r = _one(p("Jobber", "Machine Learning Engineer",
               "https://job-boards.greenhouse.io/jobber/jobs/1234567", "1234567", org="jobber"))
    assert len(r.kept) == 1
    assert r.suppressed == [] and r.review == []


def test_same_role_from_two_boards_collapses():
    a = p("Jobber", "ML Engineer", "https://job-boards.greenhouse.io/jobber/jobs/777", org="jobber")
    b = p("Jobber", "ML Engineer", "https://job-boards.greenhouse.io/jobber/jobs/777", org="jobberhq")
    r = dedupe([a, b], tracker_rows(), now=NOW)
    assert len(r.kept) == 1
    assert r.suppressed[0].tier == "duplicate_in_run"


def test_staleness_boundary_is_honoured():
    assert STALE_AFTER_DAYS == 60.0


def test_generic_careers_url_does_not_collide_two_roles():
    """His tracker holds two different Delta roles behind one careers URL."""
    url = "https://deltacontrols.com/careers/"
    a = p("Delta", "Applied AI Developer", url)
    b = p("Delta", "AI Software Developer - Intermediate", url)
    r = dedupe([a, b], tracker_rows(), now=NOW)
    assert len(r.kept) == 2, "two distinct roles must both survive"


def test_free_text_url_entries_are_ignored():
    """Some sheet rows say just 'Indeed' or 'LinkedIn' in the URL column."""
    r = _one(p("Brand New Co", "Machine Learning Engineer", "Indeed"))
    assert len(r.kept) == 1

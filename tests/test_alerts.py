"""The alert parsers, against the mail he actually receives.

Both fixtures are the plain-text part of a real digest, pasted on
2026-12-02, with the tracking query strings shortened. Shortening the URL
is safe; changing the line order would make the test worthless.
"""

from autoapply.alerts import (candidate_tokens, dedupe, parse, parse_indeed,
                              parse_linkedin, worth_probing)

LINKEDIN = """
Hi Ervin,
Deloitte is hiring for a AI Research Engineer role. This is based on your alert for “Machine Learning Engineer”.
AI Research Engineer
Deloitte
Vancouver, BC

3 connections
View job: https://www.linkedin.com/comm/jobs/view/4496753959/?trackingId=XCjUtkpPUaeWxtkxjDEBkw%3D%3D&midToken=AQGBq_i4y3CkSg

---------------------------------------------------------
  

AI Research Engineer
Deloitte
Victoria, BC

1 company alum
View job: https://www.linkedin.com/comm/jobs/view/4496768658/?trackingId=1if%2Bor5bwpVNEZYt7ZfQWQ%3D%3D

---------------------------------------------------------
  

Machine Learning Engineer
Bornea Dynamics
Beamsville, ON
Apply with resume & profile
View job: https://www.linkedin.com/comm/jobs/view/4496663156/?trackingId=Htf7Z%2F7zTSxC50s1b01Nig%3D%3D
"""

INDEED = """Indeed Job Alert
16 new machine learning engineer opportunities in Burnaby, BC

Jobs 1-16 of 16 new jobs
See matching results on Indeed: https://ca.indeed.com/jobs?q=machine+learning+engineer&hl=en&from=ja&l=Burnaby%2C+BC


Intern, FORGE
Wayve - Vancouver, BC
$220,000 a year
You have strong foundations in deep learning and some research experience in at least one relevant area, such as multimodal learning, representation learning,…
Just posted
https://ca.indeed.com/rc/clk/dl?jk=cf63e7f0a4cd55b4&from=ja&tk=1k8seblre243t000

Intern, Spatial AI
Wayve - Vancouver, BC
$190,000 a year
You have strong Python and PyTorch skills, and experience training deep learning models.
1 day ago
https://ca.indeed.com/rc/clk/dl?jk=b23836c8c13390a8&from=ja&tk=1k8seblre243t000

AI & Technology Co-op
Aryze Developments Inc - Victoria, BC
$22–27 an hour
You'll take ownership of an AI initiative, taking it from early idea through to a working solution.
Just posted
https://ca.indeed.com/rc/clk/dl?jk=6267d5f4fa3ebd87&from=ja&tk=1k8seblre243t000
"""

def test_every_linkedin_card_is_found():
    assert len(parse_linkedin(LINKEDIN)) == 3


def test_linkedin_fields_land_in_the_right_order():
    first = parse_linkedin(LINKEDIN)[0]
    assert (first.company, first.title, first.location) == (
        "Deloitte", "AI Research Engineer", "Vancouver, BC")
    assert first.url.startswith("https://www.linkedin.com/")
    assert first.source == "linkedin"


def test_the_greeting_is_not_read_as_a_card():
    for lead in parse_linkedin(LINKEDIN):
        assert "Hi Ervin" not in lead.title
        assert "hiring for" not in lead.title
        assert "alert" not in lead.company.lower()


def test_linkedin_card_noise_is_dropped():
    leads = parse_linkedin(LINKEDIN)
    assert [l.company for l in leads] == ["Deloitte", "Deloitte",
                                          "Bornea Dynamics"]
    # "3 connections", "1 company alum", "Apply with resume & profile".
    assert leads[2].location == "Beamsville, ON"
    assert leads[2].title == "Machine Learning Engineer"


def test_every_indeed_card_is_found():
    assert len(parse_indeed(INDEED)) == 3


def test_the_indeed_digest_header_is_not_a_card():
    for lead in parse_indeed(INDEED):
        assert "Jobs 1-16" not in lead.title
        assert "Indeed Job Alert" not in lead.title


def test_indeed_company_and_location_split():
    leads = parse_indeed(INDEED)
    assert (leads[0].company, leads[0].location) == ("Wayve", "Vancouver, BC")
    assert leads[0].title == "Intern, FORGE"
    assert leads[2].company == "Aryze Developments Inc"
    assert leads[2].title == "AI & Technology Co-op"
    assert leads[2].source == "indeed"


def test_two_roles_at_one_company_both_survive():
    leads = parse_indeed(INDEED)
    assert [l.title for l in leads if l.company == "Wayve"] == [
        "Intern, FORGE", "Intern, Spatial AI"]


def test_the_indeed_url_carries_the_job_key():
    assert "jk=" in parse_indeed(INDEED)[0].url


HYPHENATED = """Software Engineer - Backend
Affirm - Remote
Just posted
https://ca.indeed.com/rc/clk/dl?jk=abc123
"""


def test_a_hyphenated_title_is_not_mistaken_for_the_company_line():
    leads = parse_indeed(HYPHENATED)
    assert len(leads) == 1
    assert leads[0].company == "Affirm"
    assert leads[0].title == "Software Engineer - Backend"


def test_parse_picks_the_template():
    assert len(parse(LINKEDIN)) == 3
    assert len(parse(INDEED)) == 3


def test_nothing_from_an_unrelated_message():
    assert parse("Your application was received.\n") == []


def test_dedupe_keeps_the_same_title_in_two_cities():
    # Deloitte lists AI Research Engineer in both Vancouver and Victoria.
    twice = parse(LINKEDIN) + parse(LINKEDIN)
    assert len(dedupe(twice)) == 3
    assert sorted(l.location for l in dedupe(twice)) == [
        "Beamsville, ON", "Vancouver, BC", "Victoria, BC"]


def test_a_single_word_company_gives_one_token():
    assert candidate_tokens("Deloitte") == ["deloitte"]


def test_run_together_comes_first():
    # serverobotics is the real token for Serve Robotics.
    assert candidate_tokens("Serve Robotics")[0] == "serverobotics"


def test_hyphenated_and_first_word_are_offered():
    assert candidate_tokens("Bornea Dynamics") == [
        "borneadynamics", "bornea-dynamics", "bornea"]


def test_a_legal_suffix_is_dropped():
    assert candidate_tokens("Aryze Developments Inc")[0] == "aryzedevelopments"
    assert candidate_tokens("Pixieset Ltd.")[0] == "pixieset"


def test_punctuation_and_ampersands_collapse():
    assert candidate_tokens("Ryan & Co.")[0] == "ryan"
    assert candidate_tokens("D3 Security")[0] == "d3security"


def test_a_leading_the_is_dropped():
    assert candidate_tokens("The Brick House")[0] == "brickhouse"


def test_a_name_with_nothing_left_yields_nothing():
    assert candidate_tokens("") == []
    assert candidate_tokens("Inc.") == []


# Lines from the 2 Dec 2026 run, where 48 leads included eight that were not
# roles at all. Each of these produced a company name, and four of them
# produced a board.
REAL_DIGEST = """Technical Sales Manager - AI Software & Services
Intersog
Vancouver, BC
Matches your profile:
- Bachelor's Degree (Preferred)
- English (Required)
View job: https://www.linkedin.com/comm/jobs/view/4490000001/

---------------------------------------------------------

Associate Data Scientist
AlgaeCal
Burnaby, BC
Benefits:
- RRSP match
- Life insurance
- Company events
View job: https://www.linkedin.com/comm/jobs/view/4490000002/

---------------------------------------------------------

Analytics Engineer
Tantalus
Burnaby, BC
Toronto, ON
View job: https://www.linkedin.com/comm/jobs/view/4490000003/
"""


def test_a_card_with_sections_below_the_location_still_parses():
    leads = parse_linkedin(REAL_DIGEST)
    assert [l.company for l in leads] == ["Intersog", "AlgaeCal", "Tantalus"]
    assert leads[0].title == "Technical Sales Manager - AI Software & Services"
    assert leads[0].location == "Vancouver, BC"


def test_a_requirement_or_benefit_bullet_is_never_a_company():
    for lead in parse_linkedin(REAL_DIGEST):
        assert not lead.company.startswith("-")
        assert not lead.company.endswith(":")
        assert "RRSP" not in lead.company
        assert "Required" not in lead.company


def test_a_place_is_never_a_company():
    assert not worth_probing("Canada")
    assert not worth_probing("Toronto, ON")
    assert not worth_probing("British Columbia")
    assert not worth_probing("Vancouver, BC")
    assert not worth_probing("Remote")


def test_a_short_single_word_is_not_probed():
    # ashby/gigi, ashby/ema and lever/inpho all exist, and none of them
    # belonged to the company in the alert.
    for name in ("Gigi", "Ema", "Aloe", "Kake"):
        assert not worth_probing(name), name


def test_a_specific_name_is_probed():
    for name in ("Wayve", "ClickHouse", "Remarcable", "Flexspring",
                 "exacare ai", "Serve Robotics", "Bornea Dynamics",
                 "D3 Security"):
        assert worth_probing(name), name


def test_a_job_board_noun_is_not_a_company():
    for name in ("Jobs", "Confidential", "Staffing", "English"):
        assert not worth_probing(name), name


# LinkedIn's "jobs facet suggestions" digest is a different template from the
# job-alert digest, and on 3 Dec 2026 it put a bare tracking URL where the
# company sits. Stripping its punctuation produced a 900-character token,
# which is not a legal DNS label, and the probe aborted the whole run.
FACET_URL = ("https://www.linkedin.com/comm/jobs/search-results?keywords="
             "machine%20learning%20engineer&f_TPR=r2592000&midToken=AQGBq")


def test_a_url_is_never_probed_as_a_company():
    assert not worth_probing(FACET_URL)
    assert not worth_probing("www.deloitte.com")
    assert not worth_probing("careers@acme.io")


def test_a_name_too_long_to_be_a_company_is_rejected():
    assert not worth_probing("A" * 61)
    assert worth_probing("A" * 20)


def test_no_candidate_token_can_exceed_a_dns_label():
    for token in candidate_tokens(FACET_URL):
        assert len(token) <= 40, len(token)


def test_a_bare_url_line_is_not_a_card_field():
    digest = ("Machine Learning Engineer\n"
              "https://www.linkedin.com/comm/jobs/search-results?x=1\n"
              "Acme Robotics\n"
              "Vancouver, BC\n"
              "View job: https://www.linkedin.com/comm/jobs/view/1/\n")
    leads = parse_linkedin(digest)
    assert len(leads) == 1
    assert leads[0].company == "Acme Robotics"
    assert leads[0].title == "Machine Learning Engineer"

"""Gate tests, including the measurement against his own decisions.

The gates encode rules from the job-application-pipeline skill. The test that
matters is the last one: no rule may block a role he actually chose to apply
to. Measured at 14% when `seniority` was encoded as a hard blocker, 0% once it
was corrected to a strike — which is what the skill says it is.
"""

import json
from pathlib import Path

from autoapply.gates import (TITLE_ONLY_GATES, closed_door_companies,
                             required_section, screen)
from autoapply.models import Posting, TrackerRow

SNAPSHOT = Path(__file__).resolve().parent.parent / "data" / "tracker-snapshot.json"


def p(title):
    return Posting("greenhouse", "org", "Co", title, "https://x.com/jobs/1", "1")


def test_hard_blockers_block():
    assert screen(p("Machine Learning Engineer"),
                  "Requirements:\n- 5+ years of production ML").decision == "block"
    assert screen(p("ML Engineer"),
                  "Requirements:\n- Strong Kubernetes and Terraform").decision == "block"
    assert screen(p("ML Engineer"),
                  "You will define standards across the org.").decision == "block"


def test_never_claim_in_nice_to_haves_does_not_block():
    """'If Kubernetes ... sits in the *required* section rather than
    nice-to-haves, it is out.' Searching the whole posting would block almost
    everything, since most name Kafka or Spark somewhere."""
    r = screen(p("AI Engineer"),
               "Requirements:\n- 2 years Python\nNice to have:\n- Kubernetes\n- Spark")
    assert r.decision == "pass", r.why


def test_a_range_starting_low_is_not_a_blocker():
    """'A range starting at 1 or 2 is softer than a N+ floor and is not
    automatically a blocker.'"""
    assert screen(p("ML Engineer"), "Requirements:\n- 1-2 years experience").decision == "pass"
    assert screen(p("ML Engineer"), "Requirements:\n- 2-4 years experience").decision == "pass"
    assert screen(p("ML Engineer"), "Requirements:\n- 4-8 years experience").decision == "block"


def test_required_section_is_isolated():
    t = ("About us\nWe use Kafka everywhere.\nRequirements:\n- 2 years Python\n"
         "Nice to have:\n- Kubernetes")
    sec = required_section(t)
    assert "Python" in sec and "Kafka" not in sec and "Kubernetes" not in sec


def test_seniority_is_a_strike_not_a_blocker():
    """SKILL.md lists exactly three hard blockers. Senior framing is under
    'Fast self-screen heuristics', and the rule has an override a title cannot
    evaluate: 'unless the responsibilities are unusually close to his thesis'."""
    r = screen(p("Senior Machine Learning Engineer"), "", only=TITLE_ONLY_GATES)
    assert r.decision == "pass"
    assert [g.verdict for g in r.strikes] == ["strike"]


def test_two_strikes_is_review():
    r = screen(p("Senior Full Stack Developer"), "", only=TITLE_ONLY_GATES)
    assert r.decision == "review"


def test_staff_matches_the_band_not_the_phrase():
    """'Member of Technical Staff 2' is a title, not a seniority band."""
    r = screen(p("Member of Technical Staff 2 - DataHub"), "", only=TITLE_ONLY_GATES)
    assert r.decision == "pass", r.why
    assert screen(p("Staff Software Engineer"), "", only=TITLE_ONLY_GATES).strikes


def test_two_rejection_closed_door_rule():
    """Two rejections close a door; one does not."""
    rows = [TrackerRow("Rejected", "Soylent", "SWE Agents", "u1"),
            TrackerRow("Rejected", "Soylent", "Applied AI Engineer", "u2"),
            TrackerRow("Rejected", "Acme", "MLE", "u3"),
            TrackerRow("Applied", "Beta", "MLE", "u4")]
    closed = closed_door_companies(rows)
    assert "soylent" in closed
    assert "acme" not in closed, "one rejection is not a closed door"
    assert "beta" not in closed


def test_no_gate_blocks_a_role_he_applied_to():
    """The measurement. A block he disagrees with is the unrecoverable error:
    the posting never reaches him, so he cannot correct it.
    """
    if not SNAPSHOT.exists():
        return
    from autoapply.tracker import _rows_from_values
    rows = _rows_from_values(json.loads(SNAPSHOT.read_text()))
    applied = [r for r in rows if r.status.strip().lower() in
               ("applied", "rejected", "interviewed", "interviewing", "ghosted")]
    assert len(applied) > 100, "snapshot looks wrong"
    blocked = []
    for r in applied:
        res = screen(Posting("t", "x", r.company, r.position, r.url, "", r.location),
                     "", only=TITLE_ONLY_GATES)
        if res.decision == "block":
            blocked.append(f"{r.company} — {r.position} [{res.why}]")
    assert not blocked, f"gates would have hidden {len(blocked)} roles he applied to: {blocked[:5]}"


def test_an_explicit_do_not_check_decision_blocks():
    q = Posting("ashby", "soylent", "Soylent", "Applied AI Engineer", "u", "1")
    r = screen(q, "Requirements:\n- 2 years Python", do_not_check={"soylent"})
    assert r.decision == "block"
    assert r.blocks[0].gate == "do_not_check"


def test_a_rejection_count_only_strikes():
    """A large company has many teams, so a count alone never blocks."""
    q = Posting("greenhouse", "acme", "Acme", "Software Development Engineer",
                "u", "1")
    r = screen(q, "Requirements:\n- 2 years Python", closed_doors={"acme"})
    assert r.decision == "pass", r.why
    assert any(g.gate == "closed_door" for g in r.strikes)


def test_the_rejection_rule_does_not_contradict_his_record():
    """No application he actually made may be blocked by the rejection count."""
    if not SNAPSHOT.exists():
        return
    import collections
    from autoapply.normalize import norm_company
    from autoapply.tracker import _rows_from_values
    rows = _rows_from_values(json.loads(SNAPSHOT.read_text()))
    dated = sorted([r for r in rows if r.applied_date], key=lambda r: r.applied_date)
    rejects, after = collections.Counter(), []
    for r in dated:
        c = norm_company(r.company)
        if rejects[c] >= 2:
            after.append(f"{r.company} — {r.position}")
        if r.status.strip().lower() == "rejected":
            rejects[c] += 1
    assert after, "expected to find applications made after 2+ rejections"
    for label in after:
        company = norm_company(label.split(" — ")[0])
        res = screen(Posting("t", "x", label.split(" — ")[0], label.split(" — ")[1],
                             "u", "1"), "", only=TITLE_ONLY_GATES,
                     closed_doors={company})
        assert res.decision != "block", f"rejection count would have hidden {label}"


def test_tooling_is_a_strike_not_a_blocker():
    """Missing tooling is a gap to name, not a reason to skip."""
    r = screen(p("Machine Learning Engineer II"),
               "Requirements:\n- 2 years Python\n- Experience with Spark and Airflow")
    assert r.decision != "block", r.why
    assert any(g.gate == "tooling" for g in r.strikes)


def test_platform_in_required_still_blocks():
    r = screen(p("ML Engineer"), "Requirements:\n- Deep Kubernetes experience")
    assert r.decision == "block"
    r2 = screen(p("ML Engineer"), "Requirements:\n- Build distributed systems at scale")
    assert r2.decision == "block"


def test_a_language_offered_as_an_alternative_does_not_block():
    """'Java, C#/.NET, Python, or Go' is satisfied by Python."""
    r = screen(p("SWE 3"), "Requirements:\n- Proficiency in Java, C#/.NET, Python, or Go")
    assert r.decision != "block", r.why


def test_ordinary_english_is_not_the_go_language():
    """11 blocks on the 27 Nov run came from 'go' matching go-to-market and
    'willingness to go out of your way'."""
    for text in ["Requirements:\n- Drive go-to-market strategy",
                 "Requirements:\n- Willingness to go out of your way to help",
                 "Requirements:\n- Our goal is to go further"]:
        assert screen(p("SWE"), text).decision == "pass", text


# --------------------------------------------------------------------------- #
# 2026-12-02: one Applied Scientist II ranked first in the apply queue
# with "PhD in operations research, mathematics, statistics, economics, or a
# related quantitative discipline" under Minimum Qualifications.
# --------------------------------------------------------------------------- #

def _gate(name, title, body):
    from autoapply.gates import GATES
    return GATES[name](title.lower(), f"{title}\n{body}".lower())


REQ = "Minimum Qualifications\n"


def test_a_required_doctorate_blocks():
    g = _gate("doctorate", "Applied Scientist II",
              REQ + "- PhD in operations research, mathematics, statistics, "
                    "economics, or a related quantitative discipline")
    assert g.verdict == "block"


def test_a_doctorate_offered_as_one_option_does_not_block():
    """"a 2025 or 2026 graduate with or pursuing a B.S., M.S., or PhD".
    He holds the master's, so this is a door."""
    for clause in [
        "- a 2025 or 2026 graduate with or pursuing a B.S., M.S., or PhD",
        "- BS, MS, or PhD in computer science, engineering, or a related field",
        "- 2+ years of experience as a machine learning engineer or PhD",
        "- MS or PhD in a quantitative field",
        "- PhD preferred",
        "- PhD or equivalent practical experience",
    ]:
        assert _gate("doctorate", "ML Engineer", REQ + clause).verdict == "pass", clause


def test_a_doctorate_counted_as_experience_credit_does_not_block():
    """"relevant PhD can count for up to 2 years of experience"."""
    g = _gate("doctorate", "Senior Machine Learning Engineer (Fraud)",
              REQ + "- you have 6+ years experience launching ML models at "
                    "scale. relevant PhD can count for up to 2 years of "
                    "experience.")
    assert g.verdict == "pass"


def test_a_doctorate_in_the_nice_to_haves_does_not_block():
    g = _gate("doctorate", "ML Engineer",
              REQ + "- 2 years of Python\n\nNice to have\n- PhD in ML")
    assert g.verdict == "pass"


def test_a_scientist_title_strikes_but_never_blocks():
    """Blocking would repeat the seniority mistake."""
    for title in ["Applied Scientist II", "Research Scientist",
                  "Senior Data Scientist, Banking Data",
                  "Research Engineer, World Models"]:
        g = _gate("research_title", title, "a posting body")
        assert g.verdict == "strike", title


def test_an_engineer_title_is_not_a_research_title():
    for title in ["Machine Learning Engineer", "AI Native Software Engineer II",
                  "Senior Software Engineer", "AI Automation Engineer"]:
        assert _gate("research_title", title, "body").verdict == "pass", title


def test_a_required_language_strikes_rather_than_blocks():
    """Decided on 2026-08-31: five
    otherwise-junior roles died purely on a required language, and that
    filter was costing him more applications than it saved. The never-claim
    list still governs every resume and letter — this changes what he
    applies to, not what he writes."""
    for lang in ["Java", "C#", "Golang", "Rust", "Ruby on Rails", "PHP"]:
        g = _gate("never_claim", "Backend Engineer",
                  REQ + f"- 2 years of professional {lang} experience")
        assert g.verdict == "strike", f"{lang}: {g.verdict}"


def test_a_required_platform_still_blocks():
    """Platforms were not part of that decision. Kubernetes and the cloud
    providers remain hard blockers until he says otherwise."""
    for plat in ["Kubernetes", "Azure", "Terraform", "GCP"]:
        g = _gate("never_claim", "Backend Engineer",
                  REQ + f"- production experience with {plat}")
        assert g.verdict == "block", f"{plat}: {g.verdict}"


def test_the_never_claim_list_still_covers_the_languages():
    """What he applies to changed; what he may write did not."""
    from autoapply.gates import NEVER_CLAIM
    for lang in ("java", "c#", "golang", "rust", "php"):
        assert lang in NEVER_CLAIM


# --------------------------------------------------------------------------- #
# 2026-12-02: a good Software Engineer II posting was blocked twice, on two
# faults.
# --------------------------------------------------------------------------- #

def test_a_decimal_year_figure_is_read_whole():
    """"You have a total of 1.5+ years of experience as a software engineer"
    matched as "5+ years" and blocked a posting asking for eighteen months.
    The number has to be read whole, decimals included."""
    g = _gate("years_floor", "Software Engineer II",
              REQ + "- You have a total of 1.5+ years of experience")
    assert g.verdict == "pass", g.evidence
    assert g.evidence.startswith("1.5")


def test_three_years_is_a_strike_and_four_is_the_wall():
    """Decided on 2026-12-02."""
    assert _gate("years_floor", "x", REQ + "- 3+ years").verdict == "strike"
    assert _gate("years_floor", "x", REQ + "- at least 3.5 years").verdict == "strike"
    assert _gate("years_floor", "x", REQ + "- 4+ years").verdict == "block"
    assert _gate("years_floor", "x", REQ + "- 7+ years").verdict == "block"


def test_the_largest_figure_in_the_posting_decides():
    """A posting naming 2 years in one line and 6 in another is a 6-year ask."""
    g = _gate("years_floor", "x", REQ + "- 2+ years of Python\n- 6+ years overall")
    assert g.verdict == "block" and "6" in g.evidence


def test_a_platform_in_a_familiarity_list_strikes_rather_than_blocks():
    """"familiar with the building blocks of distributed systems, and the
    technologies like AWS, MySQL and Kubernetes" — two of the three are his,
    which makes it a list to argue with rather than a wall."""
    g = _gate("never_claim", "Software Engineer II",
              REQ + "- You are familiar with the building blocks of "
                    "distributed systems, and the technologies like AWS, "
                    "MySQL and Kubernetes")
    assert g.verdict == "strike", g.evidence


def test_a_platform_demanded_on_its_own_still_blocks():
    """The downgrade needs both halves: soft wording and a technology he has.
    Neither alone is enough."""
    hard = _gate("never_claim", "x",
                 REQ + "- 3 years operating Kubernetes clusters in production")
    assert hard.verdict == "block"
    alone = _gate("never_claim", "x", REQ + "- familiarity with Kubernetes")
    assert alone.verdict == "block", "familiar, but nothing of his in the list"


def test_a_clause_marked_a_plus_cannot_block():
    """GitLab's postings carry no Requirements heading, so required_section()
    falls back to the whole ad and the nice-to-haves came with it."""
    from autoapply.gates import gate_never_claim
    text = ("An overview of this role\nYou'll build Python systems.\n"
            "- Familiarity with Ruby on Rails, Kubernetes, Google Cloud, "
            "Amazon Web Services, GraphQL, gRPC, Harbor, or SWE-bench-style "
            "evaluations is a plus.\n")
    r = gate_never_claim("Intermediate Backend Engineer (Python)", text)
    assert r.verdict == "strike"
    assert "stated plus" in r.evidence


def test_a_required_platform_still_blocks():
    from autoapply.gates import gate_never_claim
    text = ("Requirements\n- 2 years of hands-on Google Cloud administration "
            "in production.\n")
    assert gate_never_claim("Platform Engineer", text).verdict == "block"


def test_aws_spelled_out_counts_as_a_technology_he_has():
    from autoapply.gates import _found_word, HAS_TECH
    assert _found_word("familiarity with Amazon Web Services and Kubernetes",
                       HAS_TECH) == "amazon web services"

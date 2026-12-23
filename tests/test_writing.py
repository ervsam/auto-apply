"""Story choice, conceded duties, solid skills, shared city names, comments.

One application is the case behind most of these.
"""

import argparse
import json
import tempfile
from pathlib import Path

from autoapply import concede, rules, stories
from autoapply.boards import load_config
from autoapply.letter import Letter, check, load_good_letters
from autoapply.models import Posting
from autoapply.profileskills import clean_do_not_add, read, to_add

POSTING = """We are looking for a Machine Learning Developer. You will work on
inference optimization.

Headquartered in Chicago with offices throughout the U.S., Canada, Europe, and Asia, we trade.

Responsibilities:

- Build and maintain systems to deploy and serve language models.

- Improve inference speed, efficiency, and reliability.

- Adapt models to domain-specific tasks through fine-tuning.

Qualifications:

- Strong Python skills and solid software engineering practices

- Familiarity with model deployment, Linux, Docker, or GPU computing.
"""
OLD_GAP = ("I have not served language models in production or done model "
           "post-training.")
GOOD_GAP = "I have not fine-tuned a language model."


# ---------- the story ----------

def _pick(title, *duties):
    return stories.choose(title, "What you'll do\n\n" + "\n".join(
        f"- {d}" for d in duties)).story.id


def test_a_model_serving_job_opens_on_the_model_with_a_time_budget():
    c = stories.choose("Machine Learning Developer", POSTING)
    assert c.story.id == "time_budget"
    assert c.duties[1] == "Improve inference speed, efficiency, and reliability."
    assert "inference" in c.reason


def test_each_kind_of_work_gets_its_own_story():
    assert _pick("Software Engineer", "Write high-performance C++ for the planner",
                 "Profile and fix slow code paths") == "time_budget"
    assert _pick("Backend Developer", "Design and maintain backend services and APIs",
                 "Own the database schema") == "live_change"
    assert _pick("AI Engineer", "Build LLM agents that call tools",
                 "Write evals for the prompts") == "evaluation"
    assert _pick("Data Scientist", "Build statistical models to forecast demand",
                 "Analyse experiments") == "imbalance"
    assert _pick("Engineer", "Write safety requirements and guardrails",
                 "Improve reliability and lead incident response") == "fallback"


def test_the_responsibilities_list_beats_a_list_under_about_the_role():
    """Some postings put blog links under the role heading, some put reasons to
    apply; both were read as the duties."""
    text = ("About the role\n\nWe help customers.\n\nEXAMPLE INITIATIVES\n\n"
            "- The fastest inference server we have written about\n\n"
            "RESPONSIBILITIES\n\n- Build product features end to end\n")
    assert stories.duties(text) == ["Build product features end to end"]


def test_a_bullet_alone_on_its_line_is_still_a_bullet():
    text = "What You'll Do\n\n-\nWrite real-time perception software\n"
    assert stories.duties(text) == ["Write real-time perception software"]


def test_what_you_will_need_is_not_what_you_will_do():
    text = ("What you will need\n\n- Five years of backend experience\n\n"
            "What you will do\n\n- Design services and their APIs\n")
    assert stories.duties(text) == ["Design services and their APIs"]


def test_a_letter_that_opens_on_another_story_is_sent_back():
    story = stories.STORIES["time_budget"]
    other = Letter(body="Faithfulness came out lowest when I scored Job Match.",
                   specific_to_company="x")
    assert "wrong_story" in {i.rule for i in check(other, "", None, story)}
    right = Letter(body="My thesis model ran inside a C++ planner.",
                   specific_to_company="x")
    assert "wrong_story" not in {i.rule for i in check(right, "", None, story)}


def test_the_drafter_is_told_which_story_and_why():
    choice = stories.choose("Machine Learning Developer", POSTING)
    block = stories.opening_block(choice)
    assert "Improve inference speed" in block and choice.story.text in block


def test_a_good_letter_is_an_example_but_not_for_its_own_role():
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "a.txt").write_text("# Acme | Dev | live_change | 2026-12-01\nBody A\n")
        (Path(d) / "acme-trading.txt").write_text("# Acme Trading | MLD | time_budget | 2026-12-22\nBody D\n")
        assert [r[0] for r in load_good_letters(Path(d), "time_budget")] == ["Acme Trading", "Acme"]
        assert [r[0] for r in load_good_letters(Path(d), skip="acme-trading")] == ["Acme"]


# ---------- giving away the main job ----------

def test_a_wide_gap_gives_away_a_main_duty_and_names_two():
    assert {f[0] for f in concede.findings([OLD_GAP], POSTING)} == {"main_duty", "two_gaps"}


def test_a_narrow_gap_is_the_right_size():
    assert concede.findings([GOOD_GAP], POSTING) == []


def test_two_verbs_for_one_thing_are_one_gap():
    assert concede.findings(["I have not built or published an SDK."], POSTING) == []


def test_the_new_check_is_silent_until_it_is_switched_on():
    letter = Letter(body=OLD_GAP, gap_sentence=OLD_GAP, specific_to_company="x")
    before = concede.approved
    try:
        concede.approved = lambda: set()
        assert "main_duty" not in {i.rule for i in check(letter, POSTING)}
        concede.approved = lambda: {"main_duty"}
        got = {i.rule for i in check(letter, POSTING)}
        assert "main_duty" in got and "two_gaps" not in got
    finally:
        concede.approved = before


def test_a_question_about_their_work_is_not_a_second_gap():
    body = (GOOD_GAP + "\n\nWhen you make a language model faster to serve, how "
            "do you check that its answers on your own tasks have not become worse?")
    letter = Letter(body=body, gap_sentence=GOOD_GAP, specific_to_company="x")
    assert "gap_repeated" not in {i.rule for i in check(letter, POSTING)}
    twice = Letter(body=GOOD_GAP + " I have not used vLLM.",
                   gap_sentence=GOOD_GAP, specific_to_company="x")
    assert "gap_repeated" in {i.rule for i in check(twice, POSTING)}


# ---------- skills ----------

PROFILE = """## Skills — solid

Python, Docker, Git, Linux, REST APIs.

AWS and IAM became claimable after the deployment.

## Skills — weak or qualified

- **React / TypeScript** — real but small.
- **SQL** — coursework.

## Absent — treat as genuinely missing

Kubernetes, Go.

## Direction
"""


def test_a_solid_skill_is_never_on_the_do_not_add_list():
    s = read(PROFILE)
    assert clean_do_not_add(["Linux", "vLLM", "SQL", "Kubernetes", "aws"], s) == \
        ["vLLM", "SQL", "Kubernetes"]


def test_only_solid_skills_the_posting_names_are_added():
    s = read(PROFILE)
    posting = "Linux, Docker, Kubernetes, React, SQL and Go. We use GitHub."
    assert to_add(posting, "Python, Docker", s) == {"Engineering": ["Linux"]}


def test_the_skill_goes_at_the_end_of_its_line_once():
    from autoapply.tailor import add_to_skills
    tex = r"\textbf{Engineering}{: Docker, CI/CD} \\"
    once = add_to_skills(tex, {"Engineering": ["Linux"]})
    assert once == r"\textbf{Engineering}{: Docker, CI/CD, Linux} \\"
    assert add_to_skills(once, {"Engineering": ["Linux"]}) == once


# ---------- places ----------

def test_a_shared_city_name_needs_the_posting_to_say_canada():
    loc = load_config()[2]
    assert not loc.settled_by("London", POSTING)
    assert not loc.settled_by("London", "")
    for city, text in (("London", "This role is based in London, Ontario."),
                       ("London", "Location: London, ON"),
                       ("Surrey", "Hybrid from our Surrey, BC office."),
                       ("Richmond", "You are legally authorized to work in Canada.")):
        assert loc.settled_by(city, text), (city, text)


def test_every_shared_name_follows_the_same_rule():
    loc = load_config()[2]
    for city in loc.canada_weak:
        assert loc.is_shared_name(city) and not loc.is_canada(city), city
        assert not loc.settled_by(city, POSTING), city
        assert loc.settled_by(city, f"This job is in {city}, Canada."), city


def test_a_plain_canadian_location_is_not_questioned():
    loc = load_config()[2]
    for place in ("Montreal", "London, ON", "Vancouver, BC", "Remote", ""):
        assert loc.settled_by(place, POSTING), place


def test_a_london_job_is_blocked_and_the_montreal_one_is_not():
    from autoapply.gates import screen

    def fired(place):
        p = Posting(source="greenhouse", org="acme", company="Acme Trading", external_id="1",
                    title="Software Developer", location=place, url="u")
        return "shared_city_name" in {g.gate for g in screen(p, POSTING).blocks}
    assert fired("London") and not fired("Montreal")


# ---------- comments ----------

def test_a_comment_reaches_its_own_role_only_and_a_rule_waits_for_yes():
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        said = "Mention the C++ binding here. Never open a letter on Job Match."
        rows = rules.suggest(d, [("acme", said, "")])
        assert [r["text"] for r in rows] == ["Never open a letter on Job Match."]
        assert said in rules.prompt_block(said, rows)
        assert rules.prompt_block("", rows) == "", "not agreed yet"
        rules.answer(d, 1, True)
        assert "Never open a letter" in rules.prompt_block("", rules.load(d))


def test_a_rule_he_refused_is_not_suggested_again():
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        comment = [("acme", "Always mention BAKPAO.", "")]
        rules.suggest(d, comment)
        rules.answer(d, 1, False)
        assert [r["answer"] for r in rules.suggest(d, comment)] == ["no"]
        assert rules.prompt_block("", rules.load(d)) == ""


def test_the_resume_step_gets_the_comment():
    from autoapply.tailor import build_plan
    seen = []

    class Client:
        def __init__(self):
            self.chat = type("C", (), {"completions": self})()

        def create(self, **kw):
            seen.append(kw["messages"][1]["content"])
            m = type("M", (), {"content": "{}"})()
            return type("R", (), {"choices": [type("K", (), {"message": m})()]})()
    build_plan(r"\section{Technical Skills}" + "\n" + r"\end{document}", "Acme Trading", "MLD", POSTING, Client(),
               notes=rules.prompt_block("Lead with the thesis.", []))
    assert "Lead with the thesis." in seen[0]


# ---------- the folder he finished by hand ----------

def test_a_folder_he_finished_by_hand_is_left_alone():
    from autoapply import cli
    p = Posting(source="greenhouse", org="acme", company="Acme Trading", external_id="1",
                title="Machine Learning Developer", location="Montreal", url="u")
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d) / cli.role_slug(p.company, p.title)
        folder.mkdir()
        (folder / cli.KEEP_FILE).write_text("")
        (folder / "cover-letter.txt").write_text("his")
        _, st = cli.tailor_one(p, POSTING, {"verdict": "apply"}, "", {"resume_out_dir": Path(d)},
                               None, PROFILE, argparse.Namespace())
        assert st["letter"] == "kept"
        assert (folder / "cover-letter.txt").read_text() == "his"



# ---------- claims he has corrected ----------

def _with_false_claims(run):
    from autoapply import falseclaims
    before = falseclaims.PATH
    with tempfile.TemporaryDirectory() as d:
        falseclaims.PATH = Path(d) / "false-claims.json"
        falseclaims.PATH.write_text(json.dumps({
            "resume": ["patented"],
            "letter": [{"about": "acme", "says": "launch", "why": "never launched"}]}))
        try:
            return run()
        finally:
            falseclaims.PATH = before


def test_a_letter_cannot_repeat_a_claim_he_corrected():
    def fired(text):
        return _with_false_claims(lambda: "false_claim" in {i.rule for i in check(
            Letter(body=text, specific_to_company="x"), "")})
    assert fired("At Acme I launched the app.")
    for fine in ("At Acme I built the app.", "I have not launched the Acme app.",
                 "When did Acme launch?"):
        assert not fired(fine), fine


def test_a_resume_cannot_repeat_a_claim_he_corrected():
    from autoapply.resume import ResumeDoc, validate
    tex = r"\section{Engineering Experience}\resumeItem{Patented a thing.}\end{document}"
    got = _with_false_claims(lambda: [v.source for v in validate(ResumeDoc(tex))])
    assert "patented" in got

"""Reading a form, answering it, and what must never be guessed."""

import json
import tempfile
from pathlib import Path

from autoapply import answers as A
from autoapply import details as D
from autoapply import forms as F
from autoapply.models import Posting


def _gh(label, kind="input_text", name="question_1", required=True, values=()):
    return {"label": label, "required": required, "description": None,
            "fields": [{"type": kind, "name": name,
                        "values": [{"label": v, "value": i} for i, v in enumerate(values)]}]}


# The shapes Greenhouse returned on 2026-12-24.
GREENHOUSE = {
    "questions": [
        _gh("First Name", name="first_name"),
        _gh("Email", name="email"),
        {"label": "Resume/CV", "required": True, "fields": [
            {"type": "input_file", "name": "resume", "values": []},
            {"type": "textarea", "name": "resume_text", "values": []}]},
        _gh("Why do you want to work here?", "textarea", "question_2"),
        _gh("Do you require sponsorship to work in Canada?",
            "multi_value_single_select", "question_3", values=["Yes", "No"]),
        _gh("What are your salary expectations?", name="question_4"),
        _gh("Have you previously worked at Acme?",
            "multi_value_single_select", "question_5", values=["Yes", "No"]),
    ],
    "location_questions": [
        {"label": "Longitude", "fields": [{"type": "input_hidden", "name": "longitude"}]},
        _gh("Location", name="location")],
    "compliance": [{"type": "eeoc", "questions": [
        _gh("Gender", "multi_value_single_select", "gender", False,
            ["Decline To Self Identify", "Female", "Male"])]}],
    "demographic_questions": {"questions": [
        {"id": 498, "label": "How do you identify? (race/ethnicity)", "required": True,
         "type": "multi_value_multi_select",
         "answer_options": [{"id": 1, "label": "Asian"}, {"id": 2, "label": "White"}]}]},
}


def _entry(path, title, kind, required=True, options=()):
    return {"isRequired": required, "descriptionHtml": "<p>In a few lines.</p>",
            "field": {"path": path, "title": title, "type": kind,
                      "selectableValues": [{"label": o, "value": o} for o in options]}}


ASHBY = {"applicationForm": {"sections": [{"title": "", "fieldEntries": [
    _entry("_systemfield_name", "Name", "String"),
    _entry("_systemfield_resume", "Resume", "File"),
    _entry("q1", "Why do you want to work at Acme?", "String"),
    _entry("q2", "Are you legally authorized to work in the job location?", "Boolean"),
    _entry("_systemfield_location", "Location", "Location")]}]},
    "surveyForms": [{"sections": [{"fieldEntries": [
        _entry("s1", "What is your religion or belief?", "ValueSelect", False, ["A", "B"])]}]}]}


def _data(payload=GREENHOUSE, **kw):
    form = F.Form(source="greenhouse", url="u", questions=F.parse_greenhouse(payload))
    return dict(form.to_dict(), company="Acme", drafts={}, mine={}, no_ai=False, **kw)


def _row(rows, label):
    return next(r for r in rows if label in r["label"])


def test_greenhouse_questions_keep_the_names_the_page_uses():
    got = {q.id: q for q in F.parse_greenhouse(GREENHOUSE)}
    assert "resume_text" not in got and "longitude" not in got
    assert got["resume"].kind == "file"
    assert got["candidate-location"].kind == "place"
    assert got["question_3"].options == ["Yes", "No"]
    assert got["gender"].survey and got["498"].survey and got["498"].kind == "multi"
    assert got["question_4"].max_chars == F.GREENHOUSE_LINE


def test_ashby_questions_are_read_from_the_pages_own_request():
    got = {q.id: q for q in F.parse_ashby(ASHBY)}
    assert got["q2"].kind == "yesno" and got["_systemfield_location"].kind == "place"
    assert got["q1"].help == "In a few lines." and got["s1"].survey


class _Session:
    def __init__(self, status, payload):
        self.status, self.payload = status, payload

    def request(self, method, url, **kw):
        import requests
        r = requests.Response()
        r.status_code, r._content, r.url = self.status, json.dumps(self.payload).encode(), url
        return r


def _post(source):
    return Posting(source, "acme", "Acme", "Engineer", "https://x", "1")


def test_a_job_taken_down_is_reported_as_closed():
    assert F.read(_post("greenhouse"), _Session(404, {})).closed
    assert F.read(_post("ashby"), _Session(200, {"data": {"jobPosting": None}})).closed


def test_an_ashby_change_is_an_error_and_not_a_closed_job():
    got = F.read(_post("ashby"), _Session(200, {"errors": [{"message": "x"}]}))
    assert got.error and not got.closed


def test_a_system_with_no_reader_says_so():
    assert "no form reader" in F.read(_post("workday")).error


# ---- what is known, what is drafted, what is his

DETAILS = {"first_name": "Sam", "last_name": "Lee", "email": "s@example.com",
           "city": "Vancouver", "province": "British Columbia",
           "sponsorship_canada": "No", "authorized_canada": "Yes"}


def test_known_answers_come_from_his_details():
    rows = A.resolve(_data(), DETAILS, True)
    assert _row(rows, "First Name")["answer"] == "Sam"
    assert _row(rows, "sponsorship")["answer"] == "No"
    assert _row(rows, "Location")["answer"] == "Vancouver, British Columbia"
    assert _row(rows, "Resume")["from"] == "file"


def test_a_blank_detail_is_never_guessed():
    rows = A.resolve(_data(), {}, True)
    for label in ("First Name", "sponsorship", "salary", "Gender", "race"):
        assert _row(rows, label)["from"] == "", label
    assert "Your details" in _row(rows, "salary")["note"]


def test_a_permit_answer_about_canada_only_answers_for_canada():
    q = {"label": "Will you now or in the future require sponsorship?"}
    assert D.key_for(q, True) == "sponsorship_canada"
    assert D.key_for(q, False) == "", "a job abroad is a different question"
    assert D.key_for({"label": "Are you authorized to work in the U.S.?"}, True) == ""
    assert D.key_for({"label": "Are you authorized to work in the United States or "
                               "Canada?"}, False) == "authorized_canada"


def test_labels_seen_on_real_forms_find_their_detail():
    for label, key in [
            ("LinkedIn Profile", "linkedin"), ("LinkedIn Url", "linkedin"),
            ("Website / Portfolio", "website"), ("Legal Surname", "last_name"),
            ("Preferred Full Name", "full_name"), ("Pronouns\n", "pronouns"),
            ("Which U.S. State or Canadian Province do you reside in?", "province"),
            ("What is the zip code of your primary residence?", "postal_code"),
            (" How did you first learn about Acme as an employer? ", "how_heard"),
            ("What is your current country of residence?", "country"),
            ("What is your availability or desired start date?", "start_date"),
            ("Most Recent Employer", "current_company")]:
        assert D.key_for({"label": label}, True) == key, label
    for label in ["Name Pronunciation", "Name of your last manager",
                  "If you were referred by an employee, please write down their name",
                  "In which countries do you now have, or ever had, citizenship?"]:
        assert D.key_for({"label": label}, True) == "", label


def test_an_option_has_to_say_exactly_the_answer():
    assert D.pick(["He/him/his", "She/her/hers"], "he/him") == "He/him/his"
    assert D.pick(["Alberta", "British Columbia"], "BC") == "British Columbia"
    assert D.pick(["No", "Yes, EU Blue Card", "Yes, other"], "No") == "No"
    assert D.pick(["No", "Yes, EU Blue Card", "Yes, other"], "Yes") is None
    assert D.pick(["LinkedIn", "Campus events"], "Company website") is None


def test_only_open_questions_reach_the_model():
    def q(label, kind="long", required=True, **kw):
        return dict({"label": label, "kind": kind, "required": required,
                     "options": [], "help": ""}, **kw)
    for label, kind in [("Why do you want to work here?", "short"),
                        ("Briefly articulate why your skills fit", "long"),
                        ("Describe your most significant accomplishment", "short")]:
        assert A.is_open(q(label, kind)), label
    for label, kind in [("Other Links", "long"), ("Notice Period (months)", "short"),
                        ("What are your salary expectations?", "short"),
                        ("Please describe any disability", "long"),
                        ("I certify that the above is true", "long"),
                        ("If you were referred, write down their name", "long"),
                        ("Why do you want to work here?", "select")]:
        assert not A.is_open(q(label, kind)), label


def test_a_form_that_asks_for_no_ai_gets_no_drafts():
    data = _data()
    data["questions"][3]["help"] = "Please do not use AI to write this answer."
    assert A.bans_ai(data)
    assert not A.bans_ai(_data())
    ai_job = _data()
    ai_job["questions"][3]["label"] = "Describe an AI system you have built"
    assert not A.bans_ai(ai_job)


class _Client:
    """Stands in for the model; one canned reply per call."""

    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []
        self.chat = self
        self.completions = self

    def create(self, **kw):
        self.prompts.append(kw["messages"][1]["content"])
        body = json.dumps({"answers": self.replies.pop(0)})

        class M:
            message = type("m", (), {"content": body})
        return type("r", (), {"choices": [M], "usage": None})


def _draft(data, *replies):
    c = _Client(*replies)
    return c, A.draft(data, "Acme", "Engineer", "We build planners.",
                      "He trained a model on 900,000 examples.", "resume", "", c)


def test_an_invented_number_is_sent_back_and_then_shown():
    c, got = _draft(_data(), [{"n": 1, "answer": "I cut costs by 47%."}],
                    [{"n": 1, "answer": "I trained a model on 900,000 examples."}])
    assert len(c.prompts) == 2 and "47 is not in" in c.prompts[1]
    assert got["question_2"]["issues"] == []
    c, got = _draft(_data(), *[[{"n": 1, "answer": "I cut costs by 47%."}]] * 3)
    assert [i["rule"] for i in got["question_2"]["issues"]] == ["new_number"]


def test_a_made_up_feeling_about_the_company_is_caught():
    q = _data()["questions"][3]
    rules = {i["rule"] for i in A.check("I have always admired Acme.", q, "")}
    assert "unverified_feeling" in rules


def test_a_question_the_facts_cannot_answer_stays_empty_with_a_reason():
    _c, got = _draft(_data(), [{"n": 1, "answer": "", "confirm": "Needs a real example."}])
    data = _data()
    data["drafts"] = got
    row = _row(A.resolve(data, {}, True), "Why do you")
    assert row["from"] == "" and row["note"] == "Needs a real example."


def test_the_same_question_twice_is_drafted_once():
    data = _data()
    data["questions"].append(dict(data["questions"][3], id="question_9"))
    c, got = _draft(data, [{"n": 1, "answer": "I build planners."}])
    assert len(c.prompts) == 1 and got["question_9"]["text"] == got["question_2"]["text"]


def test_a_draft_respects_the_boxs_limit():
    q = {"label": "Why us?", "kind": "short", "help": "", "max_chars": 255}
    assert "too_long" in {i["rule"] for i in A.check("word " * 60, q, "")}
    assert A.limit_of({"label": "Why? (100-150 words)", "help": ""}) == (150, 0)


# ---- his own answers

def _folder():
    root = Path(tempfile.mkdtemp())
    A.save(root, _data())
    return root, root / "answers.json"


def test_what_he_writes_survives_a_fresh_read():
    root, path = _folder()
    A.write_mine(root, "question_2", "My own words.", path)
    form = F.Form(source="greenhouse", questions=F.parse_greenhouse(GREENHOUSE))
    data = A.store(root, form, "Acme", "Engineer", "Toronto")
    row = _row(A.resolve(data, {}, True), "Why do you")
    assert (row["answer"], row["from"]) == ("My own words.", "you")


def test_a_failed_read_keeps_the_questions_on_file():
    root, path = _folder()
    data = A.store(root, F.Form(source="greenhouse", closed=True, error="gone"),
                   "Acme", "Engineer", "Toronto")
    assert data["questions"] and data["closed"]


def test_a_short_answer_is_reused_at_the_same_company_only():
    root, path = _folder()
    A.write_mine(root, "question_5", "No", path)
    details = D.load(path)
    fresh = _data()
    assert _row(A.resolve(fresh, details, True), "previously")["from"] == "saved"
    fresh["company"] = "Globex"
    assert _row(A.resolve(fresh, details, True), "previously")["from"] == ""


def test_pay_permits_and_identity_are_never_carried_over():
    root, path = _folder()
    for qid, value in [("question_4", "90000"), ("question_3", "No"), ("gender", "Male")]:
        A.write_mine(root, qid, value, path)
    assert not D.load(path).get("saved")


def test_only_known_details_are_written_and_only_he_can_read_them():
    path = Path(tempfile.mkdtemp()) / "answers.json"
    D.update({"city": "Vancouver", "password": "x"}, path)
    assert json.loads(path.read_text()) == {"city": "Vancouver"}
    assert path.stat().st_mode & 0o077 == 0


# ---- education and work history

def _history(**kw):
    return _data(dict({"questions": []}, **kw))


def test_the_education_section_is_read_though_it_is_not_a_question():
    got = {q["id"]: q for q in _history(education="education_required")["questions"]}
    assert got["school--0"]["required"] and got["degree--0"]["required"]
    assert got["discipline--0"]["maybe"], "only some pages show it"
    assert _history()["questions"] == []
    assert _history(education="education_hidden")["questions"] == []


def test_education_comes_from_his_details():
    rows = A.resolve(_history(education="education_optional"),
                     {"school": "State University", "degree": "Master's Degree",
                      "discipline": "Computer Science"}, True)
    assert [r["answer"] for r in rows] == ["State University", "Master's Degree",
                                           "Computer Science"]


def test_work_history_dates_are_split_the_way_the_page_asks():
    form = _history(employment="employment_required")
    past = {r["id"]: r["answer"] for r in A.resolve(form, {
        "current_company": "Acme", "job_title": "TA", "job_start": "Sept 2022",
        "job_end": "December 2025"}, True)}
    assert past["start-date-month-0"] == "September" and past["start-date-year-0"] == "2022"
    assert past["end-date-month-0"] == "December" and past["current-role-0"] == ""
    now = {r["id"]: r["answer"] for r in A.resolve(form, {
        "job_start": "May 2024", "job_end": "Present"}, True)}
    assert now["current-role-0"] == "Current role" and "end-date-year-0" not in now
    blank = A.resolve(form, {}, True)
    assert all(r["from"] == "" for r in blank)


def test_a_second_school_is_added_only_when_he_has_one():
    form = _history(education="education_optional")
    assert not [r for r in A.resolve(form, {"school": "State University"}, True)
                if r["id"].endswith("--1")]
    got = {r["id"]: r["answer"] for r in A.resolve(form, {
        "school": "State University", "school_2": "City College",
        "degree_2": "Bachelor's Degree"}, True)}
    assert got["school--0"] == "State University"
    assert (got["school--1"], got["degree--1"]) == ("City College", "Bachelor's Degree")

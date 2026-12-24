"""Forms on the six systems that are not Greenhouse or Ashby, and spoken
languages. The pages below are cut down from real ones."""

import json
import tempfile
from pathlib import Path

from autoapply import answers as A
from autoapply import details as D
from autoapply import fill
from autoapply import formsites as S
from tests.test_fill import _browser, _q

LEVER = """<ul><li class="application-question resume"><label><div class=application-label>
Resume/CV <span class=required>\u2731</span></div><input type=file name=resume></label></li>
<li class=application-question><label><div class=application-label>Full name
<span class=required>\u2731</span></div><input type=text name=name required></label></li>
<li class=application-question><label><div class=application-label>Current location</div>
<input name=location id=location-input><input type=hidden name=selectedLocation>
<div class=dropdown-container><div class=dropdown-results></div></div></label></li>
<li class="application-question custom-question"><div><div class="application-label full-width">
<div class=text>Do you need sponsorship to work in Canada?<span class=required>\u2731</span></div></div>
<ul><li><label><input type=radio name="cards[x][field0]" value=Yes required><span>Yes</span></label></li>
<li><label><input type=radio name="cards[x][field0]" value=No required><span>No</span></label></li></ul></div></li>
<li class="application-question custom-question"><div class=application-label><div class=text>Which country?</div></div>
<select name="cards[x][field1]" required><option value="">Select ...</option>
<option value=Canada>Canada</option><option value=France>France</option></select></li>
<li class=application-question><div class=application-label><div class=text>Why us?</div></div>
<textarea name="cards[x][field2]"></textarea></li>
<li class=application-question><div class=application-label>Gender</div>
<select name="eeo[gender]"><option value="">Select ...</option><option value=Male>Male</option></select></li></ul>
<button id=btn-submit type=button onclick="window.sent=1">Submit application</button>"""

JAZZ = """<div id=resumator-application-form><label for=resumator-firstname-value>First Name*</label>
<input type=text name=resumator-firstname-value id=resumator-firstname-value>
<label for=resumator-address-value>Address</label>
<input type=text name=resumator-address-value id=resumator-address-value>
<input type=text name=resumator-city-value id=resumator-city-value>
<input type=text name=resumator-postal-value id=resumator-postal-value>
<label for=resumator-resume-value>Resume*</label>
<input type=file name=resumator-resume-value id=resumator-resume-value>
<textarea name=resumator-resumetext-value></textarea>
<label for=q1>Are you legally eligible to work in Canada on an ongoing basis?*</label>
<select name="resumator-questionnaire[1]" id=q1><option value="">-- No answer --</option>
<option value=Yes>Yes</option><option value=No>No</option></select>
<a href="#" id=resumator-submit-resume onclick="window.sent=1">Submit Application</a></div>"""


def _ids(questions):
    return {q.id: q for q in questions}


def test_lever_is_read_from_its_page():
    got = _ids(S.parse_lever(LEVER))
    assert got["resume"].kind == "file" and got["resume"].required
    assert got["name"].label == "Full name" and got["location"].kind == "place"
    ask = got["cards[x][field0]"]
    assert (ask.kind, ask.options, ask.required) == ("select", ["Yes", "No"], True)
    assert got["cards[x][field1]"].options == ["Canada", "France"]
    assert got["cards[x][field2]"].kind == "long" and got["eeo[gender]"].survey


def test_jazz_is_read_from_its_page():
    got = _ids(S.parse_jazz(JAZZ))
    assert "resumator-resumetext-value" not in got
    assert got["resumator-firstname-value"].required
    assert got["resumator-city-value"].label == "City"
    assert got["resumator-questionnaire[1]"].options == ["Yes", "No"]
    assert S.parse_jazz("<p>gone</p>") == []


def test_bamboo_uses_the_names_and_provinces_the_page_shows():
    got = _ids(S.parse_bamboo({
        "firstName": {"isRequired": True, "label": "First Name"},
        "state": {"isRequired": True, "label": "State",
                  "options": [{"id": "53", "text": "BC"}, {"id": "60", "text": "ON"}]},
        "dateAvailable": {"isRequired": True, "label": "Date Available"},
        "resumeFileId": {"isRequired": True, "label": "Resume"},
        "genderId": [],
        "customQuestions": [
            {"id": "7", "isRequired": True, "type": "yes_no", "question": "Relocate?"},
            {"id": "8", "isRequired": True, "type": "multi", "question": "Area?",
             "options": [{"id": 1, "option": "Vision"}]}]}))
    assert got["state.value"].options == ["British Columbia", "Ontario"]
    assert got["customQuestionAnswers.yes_no_7"].kind == "yesno"
    assert got["customQuestionAnswers.multi_8"].options == ["Vision"]
    assert got["dateAvailable"].kind == "date" and got["resumeFileId"].kind == "file"


def test_workable_numbers_and_groups():
    got = _ids(S.parse_workable([{"fields": [
        {"id": "CA_1", "label": "Salary expectations", "required": True, "type": "number"},
        {"id": "education", "label": "Education", "required": False, "type": "group"},
        {"id": "experience", "label": "Experience", "required": True, "type": "group"},
        {"id": "QA_2", "label": "On site?", "required": True, "type": "boolean"}]}]))
    assert got["CA_1"].number and got["QA_2"].kind == "yesno"
    assert "education" not in got and got["experience"].kind == "group"


def test_rippling_company_questions_carry_the_id_the_page_uses():
    got = _ids(S.parse_rippling({
        "basicQuestions": [{"oid": "location", "fieldType": "SHORT_ANSWER",
                            "title": "Location (city only)", "required": True}],
        "additionalQuestions": [{"id": "abc", "form": {"questions": [
            {"uniqueKey": "k1", "title": "Are you Human?", "isRequired": True,
             "questionType": "KNOCKOUT", "strChoices": ["Yes", "No"]}]}}]}))
    assert got["location"].kind == "place"
    ask = got["customQuestions.abc.k1"]
    assert ask.options == ["Yes", "No"]
    assert D.is_legal({"label": ask.label, "options": []}), "his to answer"


# ---- answers these forms made necessary

def _one(kind="short", details=None, **kw):
    q = dict({"id": "q", "label": "", "kind": kind, "required": True, "options": [],
              "help": "", "survey": False}, **kw)
    return A.resolve({"questions": [q], "company": "Acme"}, details or {}, True)[0]


def test_eligible_without_sponsorship_is_not_the_question_about_needing_it():
    """The word is the same and the answer is the opposite."""
    free = {"authorized_canada": "Yes", "sponsorship_canada": "No"}
    label = "Are you eligible to work in Canada without sponsorship?"
    assert _one("yesno", free, label=label)["answer"] == "Yes"
    assert _one("yesno", dict(free, sponsorship_canada="Yes"), label=label)["answer"] == "No"
    assert _one("yesno", {"sponsorship_canada": "No"}, label=label)["answer"] == ""
    assert _one("yesno", free, label="Will you require sponsorship?")["answer"] == "No"


def test_a_date_box_and_a_number_box_take_only_that():
    assert _one("date", {"start_day": "2027-01-11"}, label="Date Available")["answer"] == "01/11/2027"
    assert _one("date", {"start_day": "2 weeks"}, label="Date Available")["answer"] == ""
    ask = dict(label="What are your annual salary expectations?", number=True)
    assert _one(details={"salary": "$90,000 CAD"}, **ask)["answer"] == "90000"
    got = _one(details={"salary": "80,000 to 95,000"}, **ask)
    assert got["answer"] == "" and "one number" in got["note"]


def test_an_address_box_that_asks_for_a_city_does_not_get_the_street():
    d = {"address": "1 Main St", "city": "Vancouver", "province": "British Columbia",
         "country": "Canada"}
    asks = "Include your city, region, and country"
    assert _one(details=d, label="Address", help=asks)["answer"] == \
        "Vancouver, British Columbia, Canada"
    assert _one(details=d, label="Address")["answer"] == "1 Main St"


def test_a_cover_letter_box_gets_the_letter_and_not_a_new_draft():
    got = _one("long", label="Cover letter")
    assert got["from"] == "file" and not got["open"]


# ---- filling, in a browser

def _fill(source, html, rows, after, letter=""):
    play, browser = _browser()
    if browser is None:
        return None
    try:
        folder = Path(tempfile.mkdtemp())
        (folder / fill.RESUME).write_bytes(b"%PDF-1.4")
        if letter:
            (folder / "cover-letter.txt").write_text(letter)
        page = browser.new_page()
        page.set_content(html)
        done = fill.fill_page(page, source, rows, folder)
        return done, page.evaluate(after)
    finally:
        browser.close()
        play.stop()


def test_filling_lever():
    html = LEVER + """<script>const box = document.getElementById('location-input');
box.oninput = () => setTimeout(() => { const r = document.querySelector('.dropdown-results');
 r.innerHTML = ''; ['Vancouver, WA, USA', 'Vancouver, BC, CAN'].forEach(t => {
  const d = document.createElement('div'); d.textContent = t;
  d.onclick = () => { box.value = t; r.innerHTML = ''; }; r.append(d); }); }, 200);</script>"""
    got = _fill("lever", html, [
        _q("resume", "file", "resume"), _q("name", "short", "Sam Lee"),
        _q("location", "place", "Vancouver, British Columbia"),
        _q("cards[x][field0]", "select", "No"), _q("cards[x][field1]", "select", "Canada"),
        _q("cards[x][field2]", "long", "Because.")],
        """() => [document.querySelector('[name=location]').value,
        document.querySelector('[name="cards[x][field0]"]:checked').value,
        document.querySelector('[name="cards[x][field1]"]').value, window.sent || 0]""")
    if got is not None:
        assert got[0].failed == [] and len(got[0].filled) == 6
        assert got[1] == ["Vancouver, BC, CAN", "No", "Canada", 0]


def test_filling_jazz():
    got = _fill("jazzhr", JAZZ, [
        _q("resumator-firstname-value", "short", "Sam"),
        _q("resumator-resume-value", "file", "resume"),
        _q("resumator-questionnaire[1]", "select", "Yes")],
        "() => [document.getElementById('q1').value, window.sent || 0]")
    if got is not None:
        assert got[0].failed == [] and got[1] == ["Yes", 0]


BAMBOO = """<button onclick="show()" type=button>Apply for This Job</button><div id=here></div>
<script>let sent = 0, opened = 0; function show(){ opened++; here.innerHTML = `
<form onsubmit="sent++; return false"><input id=firstName name=firstName>
<div><button type=button aria-haspopup=listbox id=prov>-Select-</button>
<select name="state.value" aria-hidden=true tabindex=-1></select></div>
<div><div><input name=resumeFileId type=hidden></div><input type=file id=f></div>
<label for=d>Date Available *</label><input id=d>
<label><input type=radio name="customQuestionAnswers.yes_no_7" value=Yes>Yes</label>
<label><input type=radio name="customQuestionAnswers.yes_no_7" value=No>No</label>
<button type=submit>Submit Application</button></form><div id=menu></div>`;
prov.onclick = () => { menu.innerHTML = ''; ['Alberta', 'British Columbia'].forEach(t => {
 const o = document.createElement('div'); o.setAttribute('role', 'option'); o.textContent = t;
 o.onclick = () => { prov.textContent = t; menu.innerHTML = ''; }; menu.append(o); }); }; }</script>"""


def test_filling_bamboo_opens_the_form_first_and_never_sends_it():
    got = _fill("bamboohr", BAMBOO, [
        _q("firstName", "short", "Sam"), _q("state.value", "select", "British Columbia"),
        _q("resumeFileId", "file", "resume"),
        _q("dateAvailable", "date", "01/11/2027", label="Date Available"),
        _q("customQuestionAnswers.yes_no_7", "yesno", "No")],
        "() => [prov.textContent, f.files.length, d.value, opened, sent]")
    if got is not None:
        assert got[0].failed == []
        assert got[1] == ["British Columbia", 1, "01/11/2027", 1, 0]


WORKABLE = """<form onsubmit="window.sent=1; return false"><input id=firstname name=firstname>
<input name=CA_1 id=CA_1 oninput="this.value=Number(this.value.replace(/\\D/g,'')).toLocaleString('en-US')">
<input type=file data-ui=resume><textarea name=cover_letter></textarea>
<fieldset role=radiogroup data-ui=QA_2><label><input type=radio name=QA_2 value=true><span>YES</span></label>
<label><input type=radio name=QA_2 value=false><span>NO</span></label></fieldset>
<button type=submit>Submit application</button></form>
<button data-ui=cookie-consent-accept onclick="window.cookies='yes'">Accept all</button>
<button data-ui=cookie-consent-decline onclick="window.cookies='no'">Decline all</button>"""


def test_filling_workable_and_declining_its_cookies():
    got = _fill("workable", WORKABLE, [
        _q("firstname", "short", "Sam"), _q("CA_1", "short", "90000"),
        _q("resume", "file", "resume"), _q("QA_2", "yesno", "Yes"),
        _q("cover_letter", "long", "cover letter text", **{"from": "file"})],
        """() => [CA_1.value, document.querySelector('[name=QA_2]:checked').value,
        document.querySelector('[name=cover_letter]').value, window.cookies, window.sent || 0]""",
        letter="Dear team.")
    if got is not None:
        assert got[0].failed == [] and got[1] == ["90,000", "true", "Dear team.", "no", 0]


RIPPLING = """<input data-input=first_name><input type=File data-testid=input-resume>
<div data-testid=phone_number><input data-input=phone_number></div>
<div data-testid=location><input aria-haspopup=listbox id=loc></div>
<div data-testid="customQuestions.a.k1"><div role=combobox id=k1 tabindex=0>Select</div></div>
<div role=radiogroup data-testid="customQuestions.a.k2">
<label><input type=radio name=k2 value=Yes>Yes</label><label><input type=radio name=k2 value=No>No</label></div>
<button type=submit onclick="window.sent=1">Apply</button><div id=menu></div><script>
const list = (el, items, set) => { menu.innerHTML = ''; items.forEach(t => {
 const o = document.createElement('div'); o.setAttribute('role','option'); o.textContent = t;
 o.onclick = () => { set(t); menu.innerHTML = ''; }; menu.append(o); }); };
k1.onclick = () => list(k1, ['Yes','No'], t => k1.textContent = t);
loc.oninput = () => list(loc, ['Vancouver, BC, Canada','Vancouver, WA, USA'], t => loc.value = t);
</script>"""


def test_filling_rippling():
    got = _fill("rippling", RIPPLING, [
        _q("first_name", "short", "Sam"), _q("resume", "file", "resume"),
        _q("phone_number", "short", "+1 604 555 0100"),
        _q("location", "place", "Vancouver, British Columbia"),
        _q("customQuestions.a.k1", "select", "No"),
        _q("customQuestions.a.k2", "select", "Yes")],
        """() => [document.querySelector('[data-input=phone_number]').value, loc.value,
        k1.textContent, document.querySelector('[name=k2]:checked').value, window.sent || 0]""")
    if got is not None:
        assert got[0].failed == []
        assert got[1] == ["604 555 0100", "Vancouver, BC, Canada", "No", "Yes", 0]


def test_filling_the_first_smartrecruiters_page_through_its_components():
    html = """<x-input></x-input><input type=file id=parse><input type=file id=real><script>
const r = document.querySelector('x-input').attachShadow({mode:'open'});
r.innerHTML = '<label for="first-name-input">First name</label><input id="first-name-input">';
</script>"""
    got = _fill("smartrecruiters", html, [
        _q("first-name-input", "short", "Sam"), _q("resume", "file", "resume")],
        "() => [r.querySelector('input').value, parse.files.length, real.files.length]")
    if got is not None:
        assert got[0].failed == [] and got[1] == ["Sam", 0, 1]


# ---- spoken languages

def _speaks(title, text="", his=("English", "Swedish")):
    from autoapply import boards, gates
    path = Path(tempfile.mkdtemp()) / "private.json"
    path.write_text(json.dumps({"spoken_languages": list(his)}))
    old, boards.PRIVATE_PATH = boards.PRIVATE_PATH, path
    try:
        return gates.gate_spoken_language(title.lower(), text.lower()).verdict
    finally:
        boards.PRIVATE_PATH = old


def test_a_job_in_a_language_he_does_not_speak_is_blocked():
    for title, text in [
            ("AI Language Evaluators - French", ""),
            ("Software Engineer, Agent (Spanish)", ""),
            ("Generative AI Associate Korean Speaker", ""),
            ("Forward Deployed Engineer", "- Fluency in English and Korean language."),
            ("Developer", "Excellent communication skills in French and English are required, "
                          "particularly with vendors outside Quebec"),
            ("Engineer", "Native proficiency in Korean is a must"),
            ("Engineer", "You are fluent in Polish")]:
        assert _speaks(title, text) == "block", (title, text)


def test_a_language_that_is_only_mentioned_does_not_block():
    for title, text in [
            ("Specialist", "- French proficiency, with fluency in reading (nice to have)"),
            ("Engineer", "French language skills are a plus."),
            ("Engineer", "- A second language, particularly German, French, or Arabic"),
            ("Engineer", "Build features that work fully in English and French"),
            ("Engineer", "- Tune and polish features. Strong written communication."),
            ("Engineer", "Strong written and verbal skills in English or French"),
            ("Engineer", "Professional fluency in English"),
            ("Translator", "Fluent in Swedish and English"),
            ("Engineer", "Experience with Java, C# or Go")]:
        assert _speaks(title, text) == "pass", (title, text)

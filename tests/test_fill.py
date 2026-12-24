"""Filling a form in a real browser, against pages built like the real ones.

Skipped where Playwright or a browser is not installed. What matters most is
the last group: nothing here can send an application.
"""

import tempfile
from pathlib import Path

from autoapply import fill

# A list that opens under a box and filters as you type, as both sites use.
SCRIPT = """<script>
let sent = 0;
document.addEventListener('submit', e => { e.preventDefault(); sent++; });
function combo(id, options, late){
  const box = document.getElementById(id), wrap = box.closest('.select__control');
  let menu;
  const close = () => { if(menu) menu.remove(); menu = null; };
  const open = () => { close(); menu = document.createElement('div');
    options.filter(o => o.toLowerCase().includes(box.value.toLowerCase())).forEach(o => {
      const d = document.createElement('div'); d.setAttribute('role','option');
      d.textContent = o; d.onclick = () => { close(); box.value = '';
        let v = wrap.querySelector('.select__single-value');
        if(!v){ v = document.createElement('div'); v.className='select__single-value'; wrap.prepend(v); }
        v.textContent = o; }; menu.append(d); });
    wrap.after(menu); };
  box.onclick = () => late || open();
  box.oninput = () => late ? setTimeout(open, 400) : open();
}
</script>"""


def _select(qid):
    return (f'<div class=select__control><input id="{qid}" role=combobox '
            f'autocomplete=off></div>')


GREENHOUSE = SCRIPT + f"""<form id=application-form>
<input id=first_name><input id=email>{_select('country')}<input id=phone type=tel>
{_select('candidate-location')}
<input id=resume type=file onchange="shown.textContent=this.files[0].name"><p id=shown></p>
<textarea id=question_1></textarea>{_select('question_2')}
<input type=checkbox name="question_3[]" id=a value=1><label for=a>Python</label>
<input type=checkbox name="question_3[]" id=b value=2><label for=b>C++</label>
<input id=question_4 maxlength=5>
<button type=submit>Submit application</button></form>
<script>combo('country',['Canada +1','United States +1']);
combo('candidate-location',['Vancouver, Washington, United States',
  'Vancouver, British Columbia, Canada'],1);
combo('question_2',['Yes','No','No, but I can relocate']);</script>"""

ASHBY = """<div data-field-path="_systemfield_name"><input id=n></div>
<div data-field-path="q1"><textarea></textarea></div>
<div data-field-path="q2"><button type=button class=o onclick="this.className='o on'">Yes</button>
 <button type=button class=o onclick="this.className='o on'">No</button><input type=checkbox hidden></div>
<div data-field-path="q3"><input type=radio name=r id=r1><label for=r1>Woman</label>
 <input type=radio name=r id=r2><label for=r2>Man</label></div>
<button onclick="window.sent=1">Submit Application</button>"""


def _q(qid, kind, answer, **kw):
    return dict({"id": qid, "label": qid, "kind": kind, "answer": answer,
                 "from": "details" if answer else "", "required": True,
                 "issues": [], "options": []}, **kw)


def _browser():
    try:
        from playwright.sync_api import sync_playwright
        play = sync_playwright().start()
    except Exception:
        return None, None
    try:
        return play, play.chromium.launch()
    except Exception:
        play.stop()
        return None, None


def _run(source, html, rows, after="() => 0"):
    play, browser = _browser()
    if browser is None:
        return None
    try:
        folder = Path(tempfile.mkdtemp())
        (folder / fill.RESUME).write_bytes(b"%PDF-1.4")
        page = browser.new_page()
        page.set_content(html)
        done = fill.fill_page(page, source, rows, folder)
        return done, page.evaluate(after)
    finally:
        browser.close()
        play.stop()


def test_a_greenhouse_form_is_filled_and_read_back():
    got = _run("greenhouse", GREENHOUSE, [
        _q("first_name", "short", "Sam"), _q("phone", "short", "+1 604 555 0100"),
        _q("candidate-location", "place", "Vancouver, British Columbia"),
        _q("resume", "file", "resume"), _q("question_1", "long", "Two\nlines."),
        _q("question_2", "select", "No"), _q("question_3[]", "multi", "C++"),
    ], """() => [first_name.value, phone.value, question_1.value, a.checked, b.checked,
       ...[...document.querySelectorAll('.select__single-value')].map(e => e.textContent), sent]""")
    if got is None:
        return
    done, page = got
    assert done.failed == [] and len(done.filled) == 7
    assert page == ["Sam", "6045550100", "Two\nlines.", False, True, "Canada +1",
                    "Vancouver, British Columbia, Canada", "No", 0]


def test_an_ashby_form_is_filled_and_read_back():
    got = _run("ashby", ASHBY, [
        _q("_systemfield_name", "short", "Sam Lee"), _q("q1", "long", "Because."),
        _q("q2", "yesno", "No"), _q("q3", "select", "Man")],
        "() => [n.value, document.querySelectorAll('.on')[0].innerText, r1.checked, r2.checked, window.sent || 0]")
    if got is None:
        return
    done, page = got
    assert done.failed == [] and page == ["Sam Lee", "No", False, True, 0]


def test_an_answer_the_page_did_not_take_is_reported_not_counted():
    got = _run("greenhouse", GREENHOUSE, [
        _q("question_2", "select", "Maybe"), _q("missing", "short", "x"),
        _q("first_name", "short", ""), _q("question_1", "long", "x", issues=[1])])
    if got is None:
        return
    done, _ = got
    assert done.filled == [] and done.failed == ["question_2", "missing"]
    assert len(done.left) == 2, "an empty one and a draft with a problem"


def test_a_city_name_shared_by_two_places_is_left_for_him():
    got = _run("greenhouse", GREENHOUSE, [_q("candidate-location", "place", "Vancouver")])
    if got is not None:
        assert got[0].failed == ["candidate-location"]


def test_no_click_can_press_a_submit_button():
    play, browser = _browser()
    if browser is None:
        return
    try:
        page = browser.new_page()
        for html, where in [(GREENHOUSE, "button[type=submit]"),
                            (ASHBY, "text=Submit Application"),
                            ("<button type=button>Send application</button>", "button"),
                            ("<input type=submit value=Go>", "input")]:
            page.set_content(html)
            try:
                fill._click(page.locator(where).first)
            except fill.Refused:
                continue
            raise AssertionError(f"clicked {where}")
        page.set_content('<input type=text value="how I apply models">')
        fill._click(page.locator("input"))
    finally:
        browser.close()
        play.stop()


def test_submitting_is_blocked_while_filling_and_works_afterwards():
    play, browser = _browser()
    if browser is None:
        return
    try:
        page = browser.new_page()
        page.set_content(GREENHOUSE)
        go = "() => { document.querySelector('form').requestSubmit(); return sent; }"
        page.evaluate(fill.GUARD)
        assert page.evaluate(go) == 0
        page.evaluate(fill.UNGUARD)
        assert page.evaluate(go) == 1, "his own click has to work"
    finally:
        browser.close()
        play.stop()


def test_the_panel_shows_the_employers_words_as_text():
    play, browser = _browser()
    if browser is None:
        return
    try:
        page = browser.new_page()
        page.set_content("<p>x</p>")
        page.evaluate(fill.PANEL, ["1 filled in", ["<img src=x onerror=boom()>"]])
        assert page.locator("#autoapply-panel img").count() == 0
        assert "Left" not in page.locator("#autoapply-panel").inner_text()
    finally:
        browser.close()
        play.stop()


def test_a_field_only_some_forms_have_is_not_a_failure_when_missing():
    got = _run("greenhouse", GREENHOUSE, [
        _q("discipline--0", "select", "Computer Science", required=False, maybe=True)])
    if got is not None:
        assert got[0].failed == [] and got[0].filled == []


def test_a_second_school_presses_add_another_once():
    page = GREENHOUSE + f"""<div class="education--container"><div id=more></div>
<button type=button onclick="addSchool()">Add another</button></div>
<script>let added = 0;
function addSchool(){{ added++;
  more.innerHTML = `{_select('school--1')}{_select('degree--1')}`;
  combo('school--1', ['City College', 'City College North']);
  combo('degree--1', ['Bachelor of Law', "Bachelor's Degree"]); }}</script>"""
    got = _run("greenhouse", page, [
        _q("school--1", "select", "City College"),
        _q("degree--1", "select", "Bachelor's Degree")],
        "() => [added, ...[...document.querySelectorAll('#more .select__single-value')].map(e => e.textContent)]")
    if got is not None:
        assert got[0].failed == []
        assert got[1] == [1, "City College", "Bachelor's Degree"]

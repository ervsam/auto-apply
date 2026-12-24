"""Fill in one application form in a real browser window, and stop.

It never submits. Nothing here clicks a submit button: every click goes
through `_click`, which refuses one, and while the filling runs the page's own
submit event is blocked too. He reads the form, deals with anything left, and
presses the button himself. A "prove you are human" check is his as well.

After each field the page is read back. A field that did not take the answer
is reported as left for him, not as filled.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

RESUME = "Ervin_Samuel_resume.pdf"
LETTER = "cover-letter.pdf"
LETTER_NAME = "Ervin_Samuel_cover_letter.pdf"

_SUBMIT = re.compile(r"\b(?:submit|send application|apply)\b", re.I)

GUARD = """() => {
  if (window.__fillGuard) return;
  window.__fillGuard = e => { e.preventDefault(); e.stopImmediatePropagation(); };
  document.addEventListener('submit', window.__fillGuard, true);
}"""
UNGUARD = """() => {
  document.removeEventListener('submit', window.__fillGuard, true);
  window.__fillGuard = null;
}"""
# Text only, never HTML: the labels come from the employer's page.
PANEL = """([title, lines]) => {
  const old = document.getElementById('autoapply-panel'); if (old) old.remove();
  const box = document.createElement('div'); box.id = 'autoapply-panel';
  box.style.cssText = 'position:fixed;right:16px;bottom:16px;z-index:2147483647;'
    + 'max-width:340px;max-height:60vh;overflow:auto;background:#121722;color:#eef1f6;'
    + 'font:14px/1.5 -apple-system,sans-serif;padding:16px 18px;border-radius:12px;'
    + 'box-shadow:0 8px 30px rgba(0,0,0,.35)';
  const h = document.createElement('div'); h.textContent = title;
  h.style.cssText = 'font-weight:650;margin-bottom:6px;padding-right:20px';
  const x = document.createElement('button'); x.type = 'button'; x.textContent = '\\u00d7';
  x.setAttribute('aria-label', 'Close');
  x.style.cssText = 'position:absolute;top:8px;right:12px;background:none;border:0;color:inherit;font-size:20px;cursor:pointer';
  x.onclick = () => box.remove();
  box.append(x, h);
  for (const t of lines) { const d = document.createElement('div');
    d.textContent = t; d.style.margin = '4px 0'; box.append(d); }
  document.body.append(box);
}"""


class Refused(RuntimeError):
    """A click that would have sent the application."""


@dataclass
class Result:
    filled: List[str] = field(default_factory=list)
    left: List[str] = field(default_factory=list)      # his to do, required
    skipped: List[str] = field(default_factory=list)   # optional and empty
    failed: List[str] = field(default_factory=list)    # tried, did not take
    error: str = ""


def _click(locator) -> None:
    what = locator.evaluate(
        "e => { const b = e.closest('button,input,a') || e;"
        " return [b.type || '', (b.innerText || b.value || '').slice(0, 80),"
        "         b.tagName]; }")
    kind, words, tag = what
    pressable = tag in ("BUTTON", "A") or kind in ("submit", "image", "button")
    if pressable and (kind in ("submit", "image") or _SUBMIT.search(words)):
        raise Refused(words or kind)
    locator.click()


def _squash(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def _by_id(scope, qid: str):
    return scope.locator(f'[id="{qid}"]').first


def _choose(scope, box, wanted: str, typed: str = "", loose: bool = False,
            wait: int = 6000) -> bool:
    """Pick one entry from a list that opens under a box.

    `loose` is for places and dialling codes, where the list says more than
    the answer does: "Vancouver, British Columbia, Canada" for "Vancouver".
    Everywhere else the words have to be the same.
    """
    _click(box)
    if typed:
        box.press_sequentially(typed, delay=25)
    options = scope.page.locator('[role="option"]:visible')
    try:
        options.first.wait_for(state="visible", timeout=wait)
    except Exception:
        return False
    return _pick_listed(scope, options, wanted, loose) or (
        box.press("Escape") or False)


# Lists write a province either way.
_SHORT = {"british columbia": "bc", "ontario": "on", "alberta": "ab",
          "quebec": "qc", "manitoba": "mb", "nova scotia": "ns",
          "saskatchewan": "sk", "new brunswick": "nb"}


def _says(text: str, part: str) -> bool:
    short = _SHORT.get(part)
    return part in text or bool(
        short and re.search(rf"(?:^|[ ,(]){short}(?:$|[ ,)])", text))


def _pick_listed(scope, options, wanted: str, loose: bool) -> bool:
    """Click the one entry in an open list that says this."""
    parts = [_squash(p) for p in wanted.split(",") if p.strip()]
    for _ in range(12):                    # a looked-up list settles late
        texts = [_squash(t) for t in options.all_inner_texts()]
        hits = [i for i, t in enumerate(texts) if t == _squash(wanted)]
        if not hits and loose and parts:
            # There is a Vancouver in Washington too, so more than one match
            # is his to settle.
            hits = [i for i, t in enumerate(texts)
                    if re.split(r"\s*(?:,|\+)", t)[0] == parts[0]
                    and all(_says(t, p) for p in parts)]
            if len(hits) > 1:
                break
        if hits:
            _click(options.nth(hits[0]))
            return True
        scope.page.wait_for_timeout(250)
    return False


# --------------------------------------------------------------------------- #
# Greenhouse
# --------------------------------------------------------------------------- #

def _gh_shown(scope, qid: str) -> str:
    """What a Greenhouse list shows as chosen, read off its own box."""
    return _by_id(scope, qid).evaluate(
        "e => { const c = e.closest('.select__control') || e.parentElement;"
        " return [...c.querySelectorAll('.select__single-value,"
        ".select__multi-value__label')].map(x => x.innerText).join('\\n'); }")


def _gh_field(scope, q: dict, files: dict) -> bool:
    qid, answer = q["id"], q["answer"]
    if q["kind"] == "file":
        box = _by_id(scope, qid)
        if not box.count() or answer not in files:
            return False
        box.set_input_files(files[answer])
        name = files[answer]["name"]
        try:
            scope.get_by_text(name).first.wait_for(timeout=20000)
        except Exception:
            return False
        return True
    ticks = scope.locator(f'input[type="checkbox"][name="{qid}"]')
    if q["kind"] in ("select", "multi") and ticks.count():
        return _tick(scope, ticks, answer.split("\n"))
    box = _by_id(scope, qid)
    if qid == "school--1" and not box.count():
        add = scope.locator(".education--container button").filter(
            has_text=re.compile(r"^\s*Add another\s*$"))
        if add.count():
            _click(add.first)
            try:
                box.wait_for(timeout=3000)
            except Exception:
                return False
    if not box.count():
        return False
    if q["kind"] == "place":
        return (_choose(scope, box, answer, answer.split(",")[0], loose=True,
                        wait=12000)
                and _squash(answer.split(",")[0]) in _squash(_gh_shown(scope, qid)))
    if q["kind"] in ("select", "multi"):
        wanted = answer.split("\n") if q["kind"] == "multi" else [answer]
        for w in wanted:
            if not _choose(scope, box, w, w[:40]):
                return False
        shown = _squash(_gh_shown(scope, qid))
        return all(_squash(w) in shown for w in wanted)
    if qid == "phone":
        return _gh_phone(scope, box, answer)
    box.fill(answer)
    return box.input_value().strip() == answer.strip()


def _gh_phone(scope, box, answer: str) -> bool:
    digits = re.sub(r"\D", "", answer)
    country = _by_id(scope, "country")
    if country.count() and len(digits) == 11 and digits.startswith("1"):
        # +1 is Canada and the US both; the form wants to know which.
        if not _choose(scope, country, "Canada", "Canada", loose=True):
            return False
        digits = digits[1:]
        box.fill(digits)
    else:
        box.fill(answer)
    return re.sub(r"\D", "", box.input_value()).endswith(digits[-10:])


def _tick(scope, inputs, wanted: List[str]) -> bool:
    """Tick the boxes, or the round button, whose own label says this."""
    left = {_squash(w) for w in wanted if w.strip()}
    for i in range(inputs.count()):
        one = inputs.nth(i)
        label = _squash(one.evaluate(
            "e => { const l = e.labels && e.labels[0];"
            " return l ? l.innerText : ''; }"))
        if label in left:
            if not one.is_checked():
                one.evaluate("e => (e.labels && e.labels[0] || e).click()")
            if not one.is_checked():
                return False
            left.discard(label)
    return not left


# --------------------------------------------------------------------------- #
# Ashby
# --------------------------------------------------------------------------- #

def _ashby_field(scope, q: dict, files: dict) -> bool:
    entry = scope.locator(f'[data-field-path="{q["id"]}"]').first
    if not entry.count():
        return False
    answer = q["answer"]
    if q["kind"] == "file":
        if answer not in files:
            return False
        entry.locator('input[type="file"]').first.set_input_files(files[answer])
        try:
            entry.get_by_text(files[answer]["name"]).first.wait_for(timeout=20000)
        except Exception:
            return False
        return True
    if q["kind"] == "yesno":
        want = _squash(answer)
        button = entry.locator("button").filter(
            has_text=re.compile(rf"^\s*{re.escape(want)}\s*$", re.I)).first
        if want not in ("yes", "no") or not button.count():
            return False
        before = button.get_attribute("class")
        _click(button)
        scope.page.wait_for_timeout(120)
        box = entry.locator('input[type="checkbox"]').first
        if want == "yes" and box.count():
            return box.is_checked()
        return button.get_attribute("class") != before
    marks = entry.locator('input[type="radio"], input[type="checkbox"]')
    if q["kind"] in ("select", "multi") and marks.count():
        return _tick(scope, marks, answer.split("\n"))
    combo = entry.locator('input[role="combobox"]').first
    if combo.count():
        place = q["kind"] == "place"
        for w in ([answer] if place else answer.split("\n")):
            if not _choose(scope, combo, w, w.split(",")[0] if place else w[:40],
                           loose=place, wait=12000 if place else 6000):
                return False
        if q["kind"] == "multi":
            return True
        return _squash(answer.split(",")[0]) in _squash(combo.input_value())
    box = entry.locator("textarea, input:not([type=file])").first
    if not box.count():
        return False
    box.fill(answer)
    return box.input_value().strip() == answer.strip()


# --------------------------------------------------------------------------- #
# Lever, JazzHR, Workable and BambooHR: ordinary fields with a name
# --------------------------------------------------------------------------- #

def _attach(scope, box, file: dict) -> bool:
    if not box.count():
        return False
    box.set_input_files(file)
    for _ in range(80):
        # The page shows the name, or the box itself still holds the file.
        if scope.get_by_text(file["name"]).count() or (
                box.count() and box.evaluate("e => !!(e.files && e.files.length)")):
            return True
        scope.page.wait_for_timeout(250)
    return False


def _same_text(got: str, want: str) -> bool:
    if got.strip() == want.strip():
        return True
    # "+1 604 555 0100" shown as "(604) 555-0100", "90000" as "90,000".
    a, b = re.sub(r"\D", "", got), re.sub(r"\D", "", want)
    letters = re.sub(r"[^a-z]", "", want.lower())
    return not letters and len(b) >= 4 and (a == b or a[-10:] == b[-10:])


def _named_field(scope, q: dict, files: dict) -> bool:
    qid, answer = q["id"], q["answer"]
    named = scope.locator(f'[name="{qid}"]')
    if q["kind"] == "file":
        if answer not in files:
            return False
        box = scope.locator(f'input[type="file"][name="{qid}"],'
                            f'input[type="file"][data-ui="{qid}"]').first
        if not box.count():
            # BambooHR keeps the name on a hidden box beside the real one.
            box = scope.locator(
                f'xpath=.//input[@name="{qid}"]/ancestor::*'
                f'[.//input[@type="file"]][1]//input[@type="file"]').first
        return _attach(scope, box, files[answer])
    marks = scope.locator(f'input[type="radio"][name="{qid}"],'
                          f'input[type="checkbox"][name="{qid}"]')
    if marks.count():
        return _tick(scope, marks, answer.split("\n"))
    if q["kind"] == "date" and not named.count():
        named = scope.get_by_label(re.compile(rf"^{re.escape(q['label'])}\b"))
    box = named.first
    if not box.count():
        return False
    if box.evaluate("e => e.tagName") == "SELECT":
        if box.get_attribute("aria-hidden") != "true":
            box.select_option(label=answer)
            return _squash(box.evaluate(
                "e => e.selectedOptions[0] ? e.selectedOptions[0].text : ''")) \
                == _squash(answer)
        opener = scope.locator(
            f'xpath=.//select[@name="{qid}"]/ancestor::*[.//button'
            f'[@aria-haspopup="listbox"]][1]//button[@aria-haspopup="listbox"]').first
        if _squash(opener.inner_text()) != _squash(answer):
            if not _choose(scope, opener, answer):
                return False
        return _squash(answer) in _squash(opener.inner_text())
    if q["kind"] == "place" and scope.locator(".dropdown-results").count():
        _click(box)
        box.press_sequentially(answer.split(",")[0], delay=40)
        listed = scope.locator(".dropdown-results > *:visible")
        try:
            listed.first.wait_for(timeout=12000)
        except Exception:
            return False
        return (_pick_listed(scope, listed, answer, True)
                and _squash(answer.split(",")[0]) in _squash(box.input_value()))
    box.fill(answer)
    if q["kind"] == "date":
        box.press("Tab")
    return _same_text(box.input_value(), answer)


# --------------------------------------------------------------------------- #
# Rippling
# --------------------------------------------------------------------------- #

def _rippling_field(scope, q: dict, files: dict) -> bool:
    qid, answer = q["id"], q["answer"]
    if q["kind"] == "file":
        return answer in files and _attach(
            scope, scope.locator(f'[data-testid="input-{qid}"]').first,
            files[answer])
    part = scope.locator(f'[data-testid="{qid}"]').first
    if part.count():
        marks = part.locator('input[type="radio"], input[type="checkbox"]')
        if marks.count():
            for w in answer.split("\n"):
                _click(part.get_by_text(w, exact=True).first)
                if not part.locator(f'input[value="{w}"]').first.is_checked():
                    return False
            return True
        combo = part.locator('[role="combobox"], input[aria-haspopup="listbox"]').first
        if combo.count():
            typed = combo.evaluate("e => e.tagName") == "INPUT"
            place = q["kind"] == "place"
            first = answer.split(",")[0]
            for w in ([answer] if place else answer.split("\n")):
                if not _choose(scope, combo, w, (first if place else w) if typed
                               else "", loose=place, wait=12000 if place else 6000):
                    return False
            shown = _squash(combo.input_value() if typed else part.inner_text())
            return all(_squash(w) in shown for w in
                       ([first] if place else answer.split("\n")))
    box = scope.locator(f'input[data-input="{qid}"]').first
    if not box.count():
        box = part.locator("input, textarea").first
    if not box.count():
        return False
    if qid == "phone_number":
        answer = re.sub(r"^\+1\D*", "", answer)      # +1 is chosen already
    box.fill(answer)
    return _same_text(box.input_value(), answer)


# --------------------------------------------------------------------------- #
# SmartRecruiters, first page
# --------------------------------------------------------------------------- #

def _smart_field(scope, q: dict, files: dict) -> bool:
    qid, answer = q["id"], q["answer"]
    if q["kind"] == "file":
        # The first drop box reads a resume to fill the form in, and the last
        # one is the resume that is sent.
        return answer in files and _attach(
            scope, scope.locator('input[type="file"]').last, files[answer])
    box = (scope.get_by_label(re.compile(rf"^{re.escape(qid)}\b")).first
           if " " in qid or q["kind"] == "place"
           else scope.locator(f'input[id="{qid}"]').first)
    if not box.count():
        return False
    if q["kind"] == "place":
        first = answer.split(",")[0]
        return (_choose(scope, box, answer, first, loose=True, wait=12000)
                and _squash(first) in _squash(box.input_value()))
    if qid == "Phone number":
        answer = re.sub(r"^\+1\D*", "", answer)
    box.fill(answer)
    return _same_text(box.input_value(), answer)


WRITERS = {"greenhouse": _gh_field, "ashby": _ashby_field,
           "lever": _named_field, "jazzhr": _named_field,
           "workable": _named_field, "bamboohr": _named_field,
           "rippling": _rippling_field, "smartrecruiters": _smart_field}

# What is on the page once its form is.
READY = {"greenhouse": '[id="first_name"]', "ashby": "[data-field-path]",
         "lever": '[name="name"]', "jazzhr": '[id="resumator-firstname-value"]',
         "workable": '[id="firstname"]', "bamboohr": '[id="firstName"]',
         "rippling": '[data-input="first_name"]',
         "smartrecruiters": 'input[id="first-name-input"]'}


def _open_form(page, source: str) -> None:
    """Get to the form: past a cookie notice, and BambooHR's first button."""
    if source == "bamboohr" and not page.locator(READY[source]).count():
        # Says "Apply", which `_click` refuses, and here it only opens the
        # form. Pressed only while there is no form to send.
        start = page.get_by_role("button", name=re.compile(
            r"^\s*apply for this job\s*$", re.I)).first
        start.wait_for(state="visible", timeout=30000)
        if not page.locator(READY[source]).count():
            start.click()
    page.locator(READY[source]).first.wait_for(state="visible", timeout=30000)
    for no in ('[data-ui="cookie-consent-decline"]', ".cc-deny"):
        button = page.locator(no + ":visible").first
        if button.count():
            button.click()


def files_of(folder: Path) -> dict:
    out = {}
    for what, name, as_name in (("resume", RESUME, RESUME),
                                ("cover letter", LETTER, LETTER_NAME)):
        path = folder / name
        if path.exists():
            out[what] = {"name": as_name, "mimeType": "application/pdf",
                         "buffer": path.read_bytes()}
    text = folder / "cover-letter.txt"
    if text.exists():
        out["cover letter text"] = text.read_text().strip()
    return out


def fill_page(page, source: str, rows: List[dict], folder: Path) -> Result:
    """Fill the open form. `rows` come from `answers.resolve`."""
    done = Result()
    writer = WRITERS[source]
    try:
        _open_form(page, source)
    except Exception:
        done.error = "the form did not appear"
        return done
    # The page draws the form before its code is attached to it.
    page.wait_for_timeout(1200)
    page.evaluate(GUARD)
    scope = page.locator("body")
    files = files_of(folder)
    try:
        # Files first: some sites read the resume and fill boxes from it,
        # which would overwrite what was typed.
        for q in sorted(rows, key=lambda r: r["kind"] != "file"):
            name = q["label"][:90]
            if not q["from"]:
                (done.left if q["required"] else done.skipped).append(name)
                continue
            if q["issues"]:
                done.left.append(name + " (the draft still has a problem)")
                continue
            if q["from"] == "file" and q["kind"] != "file":
                q = dict(q, answer=files.get(q["answer"], ""))
            try:
                ok = bool(q["answer"]) and writer(scope, q, files)
            except Refused:
                raise
            except Exception:                      # one odd field, not the form
                ok = False
            if not ok and q.get("maybe") and not scope.locator(
                    f'[id="{q["id"]}"], [name="{q["id"]}"]').count():
                continue                   # this form does not ask it
            (done.filled if ok else done.failed).append(name)
            if q["kind"] == "file" and ok:
                # Lever and Rippling read the resume and fill boxes from it.
                page.wait_for_timeout(
                    4000 if source in ("lever", "rippling") else 800)
    except Refused as exc:
        done.error = f"stopped: a click would have pressed \u201c{exc}\u201d"
    finally:
        page.evaluate(UNGUARD)
    return done


def panel_lines(done: Result, note: str = "") -> tuple:
    lines = [note] if note else []
    if done.error:
        lines.append(done.error)
    if done.left:
        lines.append("Left for you:")
        lines += ["\u2022 " + t for t in done.left]
    if done.failed:
        lines.append("Did not take, please fill in:")
        lines += ["\u2022 " + t for t in done.failed]
    lines.append("Read it all, then submit it yourself.")
    return f"{len(done.filled)} filled in", lines


def open_browser(play):
    """His own Chrome if it is there, else the browser Playwright installs."""
    try:
        return play.chromium.launch(channel="chrome", headless=False)
    except Exception:
        return play.chromium.launch(headless=False)


def run(url: str, source: str, rows: List[dict], folder: Path,
        report=print, note: str = "") -> Optional[Result]:
    """Open the form, fill it, and wait until he closes the window."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        report("the browser part is not installed yet. Run:\n"
               "  pip install playwright")
        return None
    with sync_playwright() as play:
        try:
            browser = open_browser(play)
        except Exception as exc:
            report("could not open a browser. Run:\n"
                   "  python -m playwright install chromium\n"
                   f"({str(exc).splitlines()[0][:120]})")
            return None
        page = browser.new_context(no_viewport=True).new_page()
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            done = fill_page(page, source, rows, folder)
            title, lines = panel_lines(done, note)
            page.evaluate(PANEL, [title, lines])
        except Exception as exc:
            done = Result(error=f"{type(exc).__name__}: "
                                f"{str(exc).splitlines()[0][:160]}")
            title, lines = panel_lines(done, note)
        report(title)
        for line in lines:
            report("  " + line)
        report("The window stays open until you close it.")
        try:
            if not page.is_closed():
                page.wait_for_event("close", timeout=0)
        except Exception:                          # the whole browser was quit
            pass
        try:
            browser.close()
        except Exception:
            pass
        return done

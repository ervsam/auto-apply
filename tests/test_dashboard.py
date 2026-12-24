"""The apply dashboard. One page instead of five files per role."""

import json
import re

from autoapply.changesview import changes_html
from autoapply.dashboard import render

ROLE = {
    "key": "later-senior-ai-automation-engineer", "company": "Later",
    "title": "Senior AI Automation Engineer", "location": "Vancouver, BC",
    "url": "https://example.com/job", "age": "18d", "verdict": "apply",
    "chance": "long_shot", "direction": "core", "score": "3.0",
    "letter": "clean", "letter_issues": [], "letter_text": "A letter.",
    "letter_plain": "A letter.", "words": 2, "reasoning": "Because.",
    "first": "Build automations.", "gaps": ["No production agents"],
    "pdf": "./later-senior-ai-automation-engineer/Ervin_Samuel_resume.pdf",
    "changes": "<h3>Reworded</h3>", "body": "The posting text.",
}


def _payload(html):
    return json.loads(re.search(r"const data = (\[.*?\]);\n", html, re.S).group(1))


def test_the_page_is_self_contained():
    """It is opened from the file system, so anything fetched would not load."""
    html = render([ROLE])
    assert "<script src=" not in html and "<link rel=\"stylesheet\"" not in html
    assert "http://" not in html.replace("http://www.w3.org", "")


def test_the_tab_icon_is_embedded_and_well_formed():
    """Inline like everything else, and a browser drops a malformed SVG icon
    without saying so."""
    from urllib.parse import unquote
    from xml.etree import ElementTree
    href = re.search(r'<link rel=icon [^>]*href="([^"]+)"', render([ROLE])).group(1)
    head, _, body = href.partition(",")
    assert head == "data:image/svg+xml"
    assert "#" not in body, "a bare # would cut the icon off as a fragment"
    assert ElementTree.fromstring(unquote(body)).tag.endswith("svg")


def test_every_role_carries_what_the_page_reads():
    data = _payload(render([ROLE]))
    assert data[0]["pdf"].startswith("./"), "relative, so file:// links resolve"
    assert data[0]["letter_plain"] == "A letter."


def test_an_empty_queue_explains_itself_rather_than_rendering_blank():
    html = render([])
    assert "Nothing in the queue" in html and "tailor --all" in html


def test_a_letter_that_breaks_a_rule_is_flagged_on_the_role():
    role = dict(ROLE, letter="2 issues",
                letter_issues=["colon — no colons in the body"])
    html = render([role])
    assert "letter_issues" in html
    assert "colon" in _payload(html)[0]["letter_issues"][0]


def test_the_payload_cannot_break_out_of_the_script_tag():
    """A posting body containing </script> would end the script early and
    leave the rest of the JSON as visible page text."""
    role = dict(ROLE, body="we use </script><h1>tags</h1> in our stack")
    html = render([role])
    assert html.count("</script>") == 1
    assert _payload(html)[0]["body"].startswith("we use <")


def test_a_missing_changes_file_says_what_to_run():
    assert "tailor --overwrite" in changes_html("")


def test_the_page_works_from_the_queue_the_commands_share():
    """queue and dashboard read the same collect_queue, so the two can never
    disagree about which roles are worth his time."""
    import inspect
    from autoapply import cli
    assert "collect_queue" in inspect.getsource(cli.cmd_dashboard)
    assert "collect_queue" in inspect.getsource(cli.cmd_queue)


def test_readiness_is_derived_when_it_is_not_given():
    from autoapply.dashboard import _ready
    assert _ready({"pdf": "./x/r.pdf", "letter": "clean"})
    assert _ready({"pdf": "./x/r.pdf", "letter": "cut"})
    assert not _ready({"pdf": "", "letter": "clean"}), "nothing to attach"
    assert not _ready({"pdf": "./x/r.pdf", "letter": "2 issues"})
    assert not _ready({"pdf": "./x/r.pdf", "letter": "no note"})


def test_the_resume_is_embedded_as_bytes_not_a_file_link():
    """Chrome refuses to embed one file:// document inside another, whatever
    macOS has granted — Full Disk Access was on and the pane still read
    "not readable". The bytes travel in the page and become a blob there."""
    role = dict(ROLE, pdf_b64="JVBERi0xLjQK")
    html = render([role])
    assert "URL.createObjectURL" in html and "atob(" in html
    assert _payload(html)[0]["pdf_b64"] == "JVBERi0xLjQK"


def test_a_pdf_too_large_to_embed_falls_back_to_a_link():
    html = render([dict(ROLE, pdf_b64="")])
    assert "too large to embed" in html
    assert ROLE["pdf"] in html, "the link is still there to click"


def test_the_embed_cap_is_generous_but_finite():
    """One page of LaTeX is ~140 KB. The cap stops a stray huge file from
    making the whole dashboard unopenable."""
    from autoapply.dashboard import PDF_EMBED_CAP
    assert 1024 * 1024 <= PDF_EMBED_CAP <= 16 * 1024 * 1024


# --- filters, the applied marker and the comment box ----------------------

def _role(**kw):
    base = dict(key="a-co-mle", company="A Co", title="MLE", url="u",
                age="today", verdict="apply", ready=True, band="entry ai",
                applied=False, comment="", gaps=[], letter_issues=[],
                letter_text="", letter_pdf="", letter_pdf_b64="",
                pdf="", pdf_b64="", changes="", body="")
    base.update(kw)
    return base


def _group_order(page):
    block = re.search(r"const GROUPS = \[(.*?)\];", page, re.S).group(1)
    return re.findall(r"\['([^']+)','", block)


def test_the_list_is_grouped_by_level_in_rank_order():
    """What cannot go out sits on top so it cannot hide, what was sent sits
    at the bottom, and the levels between read the way the queue ranks them."""
    from autoapply.dashboard import render
    assert _group_order(render([_role()])) == [
        "fix", "entry ai", "entry swe", "mid ai", "mid swe", "senior",
        "unranked", "sent"]


def test_every_band_the_queue_can_give_has_a_group():
    from autoapply.dashboard import render
    page = render([_role()])
    groups = _group_order(page)
    for band in ("entry ai", "entry swe", "mid ai", "mid swe"):
        assert band in groups
    assert "/^senior/.test(r.band) ? 'senior'" in page
    assert "r.band : 'unranked'" in page, "a band it does not know is still shown"


def test_an_applied_role_is_set_apart_in_the_list():
    """The list is built in the page, so the marker lives in the data and in
    the builder rather than in server-rendered markup."""
    from autoapply.dashboard import render
    page = render([_role(applied=True)])
    assert _payload(page)[0]["applied"] is True
    assert "if(r.applied) return 'sent';" in page
    assert "r.applied?' done':''" in page, "the row for a sent role is dimmed"


def test_an_applied_role_is_not_counted_as_ready_to_send():
    """A role he has sent, or one with something missing, is not one of the
    ones left to send."""
    from autoapply.dashboard import render
    page = render([_role(key="sent", applied=True), _role(key="open"),
                   _role(key="broken", ready=False)])
    assert '<b id=n-ready>1</b> to send' in page
    assert '<b id=n-applied>1</b> sent' in page


def test_the_queue_can_be_sorted_by_date_posted():
    """Freshness decides which of two equal roles is worth the evening, so
    the page sorts on the posting's age in days, not on its wording."""
    from autoapply.dashboard import render
    page = render([_role()])
    assert 'value="newest"' in page and 'value="oldest"' in page
    assert "age_days" in page, "the number behind 'today' and '18d'"


def test_the_screeners_words_are_turned_to_address_him():
    from autoapply.dashboard import _you
    assert _you("Ervin’s app fits. He also has Python.") == \
        "Your app fits. You also have Python."
    assert _you("He meets the bar, but his SQL is weak.") == \
        "You meet the bar, but your SQL is weak."
    assert _you("Ervin has built agents.") == "You have built agents."
    assert _you("This history is theirs; the team is here.") == \
        "This history is theirs; the team is here."
    page = render([_role(reasoning="It matches his work.", gaps=["he lacks SQL"])])
    assert _payload(page)[0]["reasoning"] == "It matches your work."
    assert _payload(page)[0]["gaps"] == ["You lack SQL"]


def test_the_list_says_what_a_role_is_missing():
    """"Needs work" on its own sends him into the folder to find out why, so
    the row names the blocker instead."""
    from autoapply.dashboard import render
    page = render([_role(ready=False, letter="missing")])
    for reason in ("no resume PDF", "no cover letter", "letter unchecked"):
        assert reason in page


def test_an_existing_comment_is_rendered_into_the_box():
    from autoapply.dashboard import render
    assert "work is dashboards" in render([_role(comment="work is dashboards")])


def test_a_comment_containing_markup_is_escaped():
    from autoapply.dashboard import render
    page = render([_role(comment="<script>alert(1)</script>")])
    assert "<script>alert(1)</script>" not in page.split("const data =")[0]


def test_the_page_posts_to_the_feedback_endpoint():
    from autoapply.dashboard import render
    page = render([_role()])
    assert "fetch('feedback'" in page
    assert "localStorage" in page, "and keeps a copy when nothing is serving"


def test_typing_in_the_comment_box_does_not_trigger_the_shortcuts():
    """j and k are letters before they are shortcuts."""
    from autoapply.dashboard import render
    page = render([_role()])
    guard = page.index("TEXTAREA|INPUT")
    assert guard < page.index("e.key === 'j'")


def test_the_letter_tab_embeds_the_pdf_and_keeps_the_text_as_fallback():
    """The letter is what gets read first at the other end, so the page shows
    the compiled page rather than the .txt it was built from."""
    from autoapply.dashboard import render

    page = render([_role(letter_pdf_b64="JVBERi0=", letter_pdf="./r/cover-letter.pdf",
                         letter_text="Dear team,")])
    assert "id=letterpdf" in page
    assert "blobFor(cur, 'letter')" in page or "src('letter', 'letter_pdf')" in page


def test_a_letter_that_never_compiled_still_shows_its_text():
    from autoapply.dashboard import render

    page = render([_role(letter_pdf_b64="", letter_pdf="",
                         letter_text="Dear team, this never compiled.")])
    assert "never compiled" in page
    assert "pdflatex did not run" in page


def test_the_two_pdfs_do_not_share_one_blob_cache():
    """One cache keyed by index alone served the resume blob for the letter."""
    from autoapply.dashboard import render

    page = render([_role()])
    assert "const at = (kind || 'resume') + ':' + i;" in page


def test_no_deleted_command_is_suggested_on_the_page():
    from autoapply.dashboard import render

    page = render([_role(pdf_b64="", pdf="")])
    for gone in ("autoapply compile", "autoapply changes", "autoapply log"):
        assert gone not in page, f"the page still tells him to run {gone}"


def test_the_served_page_is_light_and_carries_the_notes_as_they_are_now():
    from autoapply.dashboard import render, served_page
    page = served_page(
        render([_role(pdf_b64="JVBERi0=", letter_pdf_b64="JVBERi1=")]),
        {"a-co-mle": {"applied": True, "comment": "</script>x", "updated": ""}})
    assert "JVBERi" not in page, "the PDFs are fetched by path instead"
    role = _payload(page)[0]
    assert role["pdf_b64"] and role["letter_pdf_b64"], "still known to exist"
    assert 'const live = {"a-co-mle": {"applied": true' in page
    assert page.count("</script>") == 1


def test_a_phone_can_get_back_to_the_list_and_open_the_pdfs():
    from autoapply.dashboard import render
    page = render([_role(pdf_b64="JVBERi0=", letter_pdf_b64="JVBERi0=")])
    assert "history.back()" in page and "popstate" in page
    assert "id=pdflink" in page and "id=letterlink" in page


def test_the_served_page_carries_the_forms_and_details_as_they_are_now():
    from autoapply.dashboard import served_page
    page = render([ROLE])
    tricky = {"k": {"rows": [{"answer": "const details = [];</script>"}]}}
    out = served_page(page, {}, tricky, [{"key": "city", "value": "Vancouver"}])
    assert '\nconst details = [{"key": "city"' in out
    assert "\nconst liveForms = {" in out and out.count("</script>") == page.count("</script>")
    assert "\nconst details = [];" in page, "a page opened from disk has none"


def test_every_role_carries_its_places_for_the_filter_and_the_groups():
    from autoapply.dashboard import render
    page = render([_role(location="Toronto, ON; Remote, United States")],
                  lists={"old": [{"location": "London", "title": "T"}]})
    assert [p["country"] for p in _payload(page)[0]["places"]] == [
        "Canada", "United States"]
    assert '"city": "London"' in page, "the lists below are filtered too"
    assert "id=where" in page
    for by in ("level", "country", "city"):
        assert f'<option value="{by}"' in page

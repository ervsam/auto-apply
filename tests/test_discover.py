"""Finding companies in the inbox rather than typing them in."""

import base64

from autoapply.discover import Harvest, _walk_parts, boards_from, unwrap


def _b64(text):
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def test_a_tracking_wrapper_gives_up_the_real_link():
    """LinkedIn and Indeed wrap every link. The wrapper is their domain; the
    destination is the one that identifies the ATS."""
    assert unwrap(
        "https://click.linkedin.com/x?url=https%3A%2F%2Fjobs.lever.co%2Facme%2F1"
    ) == "https://jobs.lever.co/acme/1"
    plain = "https://job-boards.greenhouse.io/acme/jobs/55"
    assert unwrap(plain) == plain


def test_a_wrapper_with_no_destination_is_left_alone():
    url = "https://click.indeed.com/x?u=notaurl&src=mail"
    assert unwrap(url) == url


def test_every_text_part_of_a_message_is_read():
    """Alert mail is multipart: the links are usually in the HTML half."""
    payload = {"body": {"data": _b64("plain https://a.test")},
               "parts": [{"body": {"data": _b64("<a>https://b.test</a>")},
                          "parts": [{"body": {"data": _b64("https://c.test")}}]}]}
    text = " ".join(_walk_parts(payload))
    for host in ("a.test", "b.test", "c.test"):
        assert host in text


def test_known_boards_are_not_offered_again():
    urls = ["https://jobs.lever.co/waabi/123",
            "https://job-boards.greenhouse.io/newco/jobs/9"]
    found, _ = boards_from(urls, known={"waabi"})
    assert [d.token for d in found] == ["newco"]


def test_the_same_company_twice_is_one_board():
    urls = ["https://jobs.lever.co/newco/1", "https://jobs.lever.co/newco/2"]
    found, _ = boards_from(urls, known=set())
    assert len(found) == 1 and found[0].source == "lever"


def test_links_that_lead_nowhere_are_counted_not_dropped_silently():
    """Which ATS systems keep turning up unsupported is the useful signal in
    the noise — it says where the coverage gap is."""
    urls = ["https://www.linkedin.com/jobs/view/123",
            "https://example.com/about",
            "https://boards.smartrecruiters.com/acme/1"]
    found, reasons = boards_from(urls, known=set())
    assert found == []
    assert sum(reasons.values()) == 3


def test_the_hosts_that_led_nowhere_are_ranked():
    """A failed harvest still carries information: a host appearing forty
    times that happens to be an ATS nobody supports says where the coverage
    gap is. 2768 LinkedIn links say nothing, so they are left out."""
    from autoapply.discover import unknown_hosts
    urls = (["https://www.linkedin.com/jobs/view/1"] * 50
            + ["https://boards.smartrecruiters.com/acme/1"] * 3
            + ["https://acme.wd1.myworkdayjobs.com/en-US/careers"] * 2
            + ["https://jobs.lever.co/waabi/1"])     # resolves, so not listed
    hosts = dict(unknown_hosts(urls))
    assert "www.linkedin.com" not in hosts
    assert hosts.get("boards.smartrecruiters.com") == 3
    assert "jobs.lever.co" not in hosts


def test_leads_reads_names_out_of_the_mail_a_link_harvest_wasted():
    """The same message yields no board from its links and two from its text."""
    import autoapply.discover as D
    from tests.test_alerts import INDEED

    calls = []

    def fake_get(token, path, **params):
        calls.append((path, params))
        if path == "messages":
            return {"messages": [{"id": "m1"}]} if "indeed" in params["q"] else {}
        return {"payload": {"body": {"data": _b64(INDEED)}}}

    real = D._get
    D._get = fake_get
    try:
        got, errors = D.leads("tok", days=7, senders=("indeed",))
    finally:
        D._get = real

    assert errors == []
    assert [l.company for l in got] == ["Wayve", "Wayve",
                                        "Aryze Developments Inc"]
    # And the links in that very message resolve to nothing, which is why
    # the name path exists at all.
    urls = [l.url for l in got]
    assert boards_from(urls, known=set())[0] == []
    assert any("newer_than:7d" in c[1].get("q", "") for c in calls)

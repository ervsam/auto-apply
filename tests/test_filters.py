"""Title and location prefilter tests.

Every location string here was taken from a real run on 2026-11-27.
"""

from autoapply.boards import load_config


def _filters():
    _, title, location = load_config()
    return title, location


def test_canada_is_kept():
    _, loc = _filters()
    for s in ["Vancouver, Canada", "Burnaby", "Toronto, ON", "Remote (Canada)",
              "Canada - Remote (ON, AB)", "Ontario Remote Work",
              "North Vancouver", "Remote, Canada; Remote"]:
        assert loc.keep(s), s


def test_multi_city_postings_survive_if_one_is_canadian():
    """'Boston, MA; Vancouver, BC' is a Vancouver job as far as he's concerned."""
    _, loc = _filters()
    assert loc.keep("Boston, MA; Vancouver, BC")


def test_clearly_foreign_is_dropped():
    _, loc = _filters()
    for s in ["Ho Chi Minh, Vietnam", "Krakow, Poland", "Penang, Malaysia",
              "Glasgow, UK (ZUK118)", "Seattle, Washington", "Barcelona",
              "Bengaluru, India"]:
        assert not loc.keep(s), s


def test_ambiguous_and_empty_are_kept():
    """Suppress on certainty. 'Remote' might be Canada-eligible; 'London'
    might be London, Ontario. Neither is dropped on a guess."""
    _, loc = _filters()
    for s in ["Remote", "", "   ", "London", "Hybrid"]:
        assert loc.keep(s), s


def test_province_codes_do_not_match_inside_other_words():
    """A bare 'on' or 'ab' would match London, Boston and Alabama, so the
    province codes are only matched with a leading comma. These two are dropped
    on their US markers, and must not be rescued by a false province match."""
    _, loc = _filters()
    assert not loc.keep("Boston, MA")
    assert not loc.keep("Birmingham, Alabama")
    assert ", ab" not in "birmingham, alabama", "the Alabama trap itself"


def test_title_filter_is_validated_against_every_applied_role():
    """The real test: no role he actually applied to may be dropped.

    A false negative here is unrecoverable — the posting never reaches the
    shortlist, so he cannot correct it. Measured at 11% before word-boundary
    matching was introduced, 0% after.
    """
    import json
    from pathlib import Path
    snap = Path(__file__).resolve().parent.parent / "data" / "tracker-snapshot.json"
    if not snap.exists():
        return  # no snapshot checked out; nothing to measure against
    title, loc = _filters()
    vals = json.loads(snap.read_text())
    hdr = [h.strip().lower() for h in vals[0]]
    ip, il = hdr.index("position"), hdr.index("location")
    rows = [(r[ip].strip(), (r[il] if len(r) > il else "").strip())
            for r in vals[1:] if len(r) > ip and (r[ip] or "").strip()]
    dropped = [p for p, _ in rows if not title.keep(p)]
    assert not dropped, f"title filter would have hidden: {dropped}"
    loc_dropped = [(p, l) for p, l in rows if l and not loc.keep(l)]
    assert not loc_dropped, f"location filter would have hidden: {loc_dropped}"


def test_title_filter_keeps_target_roles_and_drops_the_rest():
    title, _ = _filters()
    for s in ["Machine Learning Engineer", "Senior Software Developer",
              "Applied Scientist II", "AI Engineer, Agentic Voice",
              "Member of Technical Staff 2- DataHub", "AI Builder",
              "Data (Python) Developer", "Forward Deployed Engineer"]:
        assert title.keep(s), s
    for s in ["Engineering Manager", "Director of ML", "Marketing Intern",
              "Account Executive", "Technical Recruiter", "VP Engineering"]:
        assert not title.keep(s), s


def test_countries_outside_canada_are_dropped():
    """Costa Rica reached the Apply list on 28 Nov because it was in neither
    list, and the keep-unknown default then let it through. Any named country
    that is not Canada has to be an explicit drop."""
    _, loc = _filters()
    for s in ["Costa Rica", "San Jose, Costa Rica", "Taipei, Taiwan",
              "Dubai, UAE", "Seoul, South Korea", "Nairobi, Kenya",
              "Mexico City", "Bogota, Colombia"]:
        assert not loc.keep(s), s


def test_canada_still_wins_over_a_foreign_marker_in_the_same_string():
    _, loc = _filters()
    assert loc.keep("Toronto, Canada; Mexico City")


def test_bare_foreign_city_names_are_dropped():
    """A Cadence role in SHANGHAI reached the apply queue on 2026-12-01: the
    markers needed a country word, and the location string had none."""
    _, loc = _filters()
    for s in ["SHANGHAI", "ZHUBEI 01", "Coimbatore", "Gurugram",
              "Noida, Uttar Pradesh", "Korea", "Europe", "Middle East",
              "Palo Alto", "Remote US", "Hsinchu", "Tel Aviv"]:
        assert not loc.keep(s), s


def test_london_stays_ambiguous():
    """London, Ontario is a real place with real jobs. Suppress on certainty
    means this one is not ours to drop."""
    _, loc = _filters()
    assert loc.keep("London")
    assert not loc.keep("London, UK")


def test_a_canadian_city_in_a_multi_location_string_still_keeps_it():
    _, loc = _filters()
    assert loc.keep("Mexico City, Mexico; New York, New York; Toronto, Canada")
    assert loc.keep("Remote, Canada; Remote, Poland; Remote, United Kingdom")


# --------------------------------------------------------------------------- #
# Cadence: once the board list grows past the 65 he typed, fetching all of
# them every morning is waste. The daily run takes the boards that have
# produced something; the weekly sweep takes everything.
# --------------------------------------------------------------------------- #

def _config(tmp, boards):
    import json
    from pathlib import Path
    p = Path(tmp) / "boards.json"
    p.write_text(json.dumps({"boards": boards, "title_prefilter": {},
                             "location_filter": {"keep_unknown": True,
                                                 "canada_any": [],
                                                 "foreign_any": []}}))
    return p


def test_a_board_that_has_produced_nothing_for_weeks_is_skipped_daily():
    import tempfile
    from autoapply.boards import active_tokens
    with tempfile.TemporaryDirectory() as d:
        cfg = _config(d, [
            {"token": "busy", "source": "lever", "last_kept": "2026-11-20"},
            {"token": "quiet", "source": "lever", "last_kept": "2026-06-01"},
        ])
        active = active_tokens("2026-12-02", path=cfg)
        assert active == {"busy"}


def test_a_board_never_fetched_still_gets_its_chance():
    """A company discovered this morning has no record yet. Skipping it
    would mean it never got one."""
    import tempfile
    from autoapply.boards import active_tokens
    with tempfile.TemporaryDirectory() as d:
        cfg = _config(d, [{"token": "brandnew", "source": "unknown"}])
        assert active_tokens("2026-12-02", path=cfg) == {"brandnew"}


def test_activity_is_recorded_without_disturbing_the_rest_of_the_entry():
    import json
    import tempfile
    from autoapply.boards import record_activity
    with tempfile.TemporaryDirectory() as d:
        cfg = _config(d, [
            {"token": "a", "source": "lever", "enabled": True, "host": "h"},
            {"token": "b", "source": "lever", "enabled": True},
            {"token": "c", "source": "workday", "enabled": True},
        ])
        record_activity({"a": 3, "b": 0}, "2026-12-02", path=cfg)
        got = {b["token"]: b for b in json.loads(cfg.read_text())["boards"]}
        assert got["a"]["last_kept"] == "2026-12-02"
        assert got["a"]["host"] == "h", "the rest of the entry is untouched"
        assert "last_kept" not in got["b"], "fetched, but produced nothing"
        assert got["b"]["last_fetched"] == "2026-12-02"
        assert "last_fetched" not in got["c"], "a board that was not fetched"


# --- a probe must not overwrite what no probe can resolve -----------------

def test_a_probe_verdict_cannot_overwrite_a_workday_board():
    """Probing them once switched off all 17 Workday tenants. None of the
    probe shapes can answer for a Workday board, so every one came back
    "unreachable" — indistinguishable from a company that changed ATS."""
    import json
    import tempfile
    from pathlib import Path

    from autoapply.boards import save_sources

    cfg = {"boards": [
        {"token": "clio", "source": "workday", "enabled": True,
         "host": "clio.wd3.myworkdayjobs.com", "site": "ClioCareerSite"},
        {"token": "gitlab", "source": "unknown", "enabled": True},
    ]}
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "boards.json"
        path.write_text(json.dumps(cfg))
        save_sources({"clio": "unreachable", "gitlab": "greenhouse"}, path=path)
        by_token = {b["token"]: b for b in json.loads(path.read_text())["boards"]}
        assert by_token["clio"]["source"] == "workday"
        assert by_token["clio"]["enabled"] is True
        assert by_token["gitlab"]["source"] == "greenhouse"


def test_smartrecruiters_is_fetchable_so_a_probe_hit_enables_it():
    import json
    import tempfile
    from pathlib import Path

    from autoapply.boards import FETCHABLE_SOURCES, save_sources

    assert "smartrecruiters" in FETCHABLE_SOURCES
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "boards.json"
        path.write_text(json.dumps(
            {"boards": [{"token": "gdmsi", "source": "unreachable",
                         "enabled": False}]}))
        save_sources({"gdmsi": "smartrecruiters"}, path=path)
        board = json.loads(path.read_text())["boards"][0]
        assert board["source"] == "smartrecruiters" and board["enabled"] is True


# --- the UK slipped through on 2026-12-09 --------------------------------

def test_workdays_doubled_space_does_not_hide_a_marker():
    """Workday writes "Nottingham,  Eng" with two spaces, so a marker of
    ", eng" never matched it and 10 Capital One roles in England reached the
    shortlist. One of them was tailored before anyone noticed."""
    from autoapply.boards import LocationFilter

    lf = LocationFilter(canada_any=["canada", "vancouver"],
                        foreign_any=[", eng", "england"])
    assert not lf.keep("Nottingham,  Eng")
    assert not lf.keep("London, Eng")
    assert not lf.keep("Nottingham, England")


def test_london_ontario_is_still_canadian():
    """Which is why the marker is ", eng" and not bare "london"."""
    from autoapply.boards import load_config

    _, _, lf = load_config()
    assert lf.keep("London, ON")
    assert lf.keep("London, Ontario")
    assert not lf.keep("London, Eng")


def test_no_location_rule_blocks_a_role_he_applied_to():
    """The non-circular measurement, the same one the gates are held to: the
    records are eight months of his own decisions, and a false drop is
    unrecoverable because the posting never reaches him."""
    import json
    from pathlib import Path

    from autoapply.boards import load_config

    snap = Path("data/tracker-snapshot.json")
    if not snap.exists():
        return
    _, _, lf = load_config()
    rows = json.loads(snap.read_text())
    head = [h.strip().lower() for h in rows[0]]
    il, ist = head.index("location"), head.index("status")
    blocked = [(r[il] or "").strip() for r in rows[1:]
               if len(r) > max(il, ist)
               and (r[ist] or "").strip().lower() in
               ("applied", "rejected", "interviewed")
               and not lf.keep((r[il] or "").strip())]
    assert not blocked, f"would have hidden {len(blocked)}: {blocked[:5]}"


# --------------------------------------------------------------------------- #
# A place it cannot place is dropped (2026-12-20)
# --------------------------------------------------------------------------- #

def test_a_street_address_abroad_is_dropped_though_no_country_is_named():
    """Offices abroad held the top of the queue on 2026-12-20."""
    _, loc = _filters()
    for s in ["Stationsplein 32, 3511 ED Utrecht",
              "Capital Tower, Boulevard Mly Youssef, Casablanca",
              "17th Floor, 5 Aldermanbury Square, London, EC2V 7HR",
              "Beirut, Lebanon", "Sunnyvale"]:
        assert not loc.keep(s), s


def test_a_string_naming_nowhere_is_still_kept():
    _, loc = _filters()
    for s in ["", "Remote", "2 Locations", "Hybrid - 3 Locations",
              "Multiple offices", "Work from home"]:
        assert loc.keep(s), s


def test_an_ambiguous_city_is_canadian_until_a_state_says_otherwise():
    """All four are Canadian cities with a namesake abroad."""
    _, loc = _filters()
    for s in ["Surrey", "Richmond", "Burlington", "Victoria"]:
        assert loc.keep(s), s
    for s in ["Richmond, VA", "Cambridge, MA", "Windsor, England"]:
        assert not loc.keep(s), s


def test_names_nowhere_reads_words_not_punctuation():
    from autoapply.boards import LocationFilter
    assert LocationFilter.names_nowhere("hybrid - 2 locations")
    assert LocationFilter.names_nowhere("remote (anywhere)")
    assert not LocationFilter.names_nowhere("remote - utrecht")


def test_a_uk_postcode_settles_london_without_a_country_word():
    """London is a real Ontario city, so the city name cannot decide it."""
    _, loc = _filters()
    assert loc.keep("London")
    assert loc.keep("London, ON")
    assert not loc.keep("17th Floor, 5 Aldermanbury Square, London, EC2V 7HR")
    assert not loc.keep("London, SW1A 1AA")

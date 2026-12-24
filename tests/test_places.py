"""Locations, in the spellings the boards really use."""

from autoapply.places import places


def at(text):
    return [(p["city"], p["country"]) for p in places(text)]


def test_one_place_written_many_ways_is_one_place():
    for text in ("Toronto", "Toronto, ON", "Toronto, Ontario, Canada", "Toronto, CAN",
                 "Canada - Toronto", "CA-Ontario-Toronto"):
        assert at(text) == [("Toronto", "Canada")], text
    assert at("Montréal, Quebec, Canada") == at("Montreal") == [("Montreal", "Canada")]


def test_the_word_after_a_shared_city_name_decides_the_country():
    assert at("London") == at("GB-London") == [("London", "United Kingdom")]
    assert at("London, ON") == [("London", "Canada")]
    assert at("Vancouver, WA") == [("Vancouver", "United States")]
    assert at("Vancouver, BC (HQ)") == [("Vancouver", "Canada")]


def test_ca_is_california_or_canada_by_what_is_beside_it():
    assert at("Santa Clara, CA") == [("Santa Clara", "United States")]
    assert at("US-CA-San Francisco") == [("San Francisco", "United States")]
    assert at("CA-Quebec-Montreal") == [("Montreal", "Canada")]


def test_several_places_in_one_line_are_all_kept():
    assert at("Los Angeles, Toronto, Singapore") == [
        ("Los Angeles", "United States"), ("Toronto", "Canada"),
        ("Singapore", "Singapore")]
    assert at("Portland, OR, or Remote within Canada or United States") == [
        ("Portland", "United States"), ("", "Canada")]


def test_a_city_not_on_the_list_is_named_when_its_country_is():
    assert at("Leuven, Belgium") == [("Leuven", "Belgium")]
    assert at("Medicine Hat, AB") == [("Medicine Hat", "Canada")]


def test_remote_is_kept_apart_from_the_place():
    p = places("Remote - Canada")
    assert p == [{"country": "Canada", "city": "", "remote": True}]


def test_what_cannot_be_read_is_not_guessed():
    for text in ("2 Locations", "na", "Remote", "", None):
        assert places(text) == [], text

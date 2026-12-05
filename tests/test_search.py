"""Local filtering: normalization and matching."""

from kpod.backend import Album, Artist, Song, matches, query_terms, search_key
from kpod.backend.search import normalize


def test_normalize():
    assert normalize("Beyoncé's B'Day") == "beyonces bday"
    assert normalize("Sigur Rós – Takk...") == "sigur ros  takk"
    assert normalize("Straße") == "strasse"


def test_search_key_uses_type_fields():
    assert search_key(Artist("1", "Björk", 3)) == "bjork"
    assert search_key(Album("1", "Homogenic", "Björk", 1997, 10, "")) == "homogenic bjork"
    song = Song("1", "Jóga", "Björk", "Homogenic", 2, 305, "", "flac", 900, 44100, 16)
    assert search_key(song) == "joga bjork homogenic flac"
    assert search_key(object()) == ""


def test_matches_all_terms_in_any_order():
    key = "joga bjork homogenic flac"
    assert matches(key, query_terms("BJÖRK jo"))
    assert matches(key, query_terms("flac homo"))
    assert not matches(key, query_terms("bjork mp3"))
    assert matches(key, query_terms("   "))  # empty query matches everything

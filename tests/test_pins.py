"""PinStore: per-account persistence."""

import json

import pytest

from kpod.backend import Pin, PinStore
from kpod.backend import pins as pins_module

ALBUM = Pin("album", "al1", "Album 1", "al1")


def test_toggle_and_persist():
    store = PinStore("me@a")
    assert store.toggle(ALBUM) is True and store.is_pinned("album", "al1")
    assert PinStore("me@a").pins == [ALBUM]
    assert store.toggle(ALBUM) is False
    assert PinStore("me@a").pins == []


def test_remove():
    store = PinStore("me@a")
    store.toggle(ALBUM)
    assert store.remove("album", "al1") is True and PinStore("me@a").pins == []
    assert store.remove("album", "al1") is False


def test_accounts_are_separate():
    PinStore("me@a").toggle(ALBUM)
    other = PinStore("you@b")
    assert other.pins == []
    other.toggle(Pin("artist", "ar1", "Artist 1", ""))
    data = json.loads(pins_module._path().read_text())
    assert set(data) == {"me@a", "you@b"} and len(data["me@a"]) == 1


def test_rejects_unknown_kinds():
    with pytest.raises(ValueError):
        PinStore("me@a").toggle(Pin("song", "s1", "Song", ""))


def test_ignores_broken_file_and_unknown_kinds():
    path = pins_module._path()
    path.parent.mkdir(parents=True)
    path.write_text("[]")
    assert PinStore("me@a").pins == []
    path.write_text(json.dumps({"me@a": [{"kind": "song", "id": "s", "name": "", "cover_art": ""}]}))
    assert PinStore("me@a").pins == []
    assert ALBUM.key == "album:al1"

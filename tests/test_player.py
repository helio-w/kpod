"""Player: queue, transport and auto-advance, with silent audio from the fake server."""

import pytest

pytest.importorskip("PySide6.QtMultimedia")

from fake_server import PASSWORD, USER  # noqa: E402
from kpod.backend import Song, SubsonicClient  # noqa: E402
from kpod.ui.models import DataclassListModel, FilterModel  # noqa: E402
from kpod.ui.player import Player  # noqa: E402


@pytest.fixture
def songs(qapp, server):
    model = DataclassListModel(Song)
    model.set_items([Song(f"s{i}", f"Song {i}", "Artist", "Album", i, 1, "al1", "wav", 128, 8000, 16)
                     for i in range(3)])
    return model


@pytest.fixture
def player(qapp, server):
    client = SubsonicClient(server.url, USER, PASSWORD)
    p = Player(lambda: client)
    p.volume = 0.0
    yield p
    p.stop()


def test_empty(player):
    assert not player.hasTrack and player.playbackStatus == "Stopped" and player.title == ""
    player.togglePlay()
    player.play()
    assert not player.playing


def test_play_and_transport(player, songs, wait, server):
    player.playList(songs, 1)
    assert player.currentId == "s1" and player.hasNext and player.hasPrevious
    assert player.duration == 1000  # from the server until the media is loaded
    wait(lambda: player.playing)
    assert player.playbackStatus == "Playing"
    assert server.calls("stream")[-1]["id"] == "s1"

    player.togglePlay()
    wait(lambda: player.playbackStatus == "Paused")
    player.next()
    assert player.currentId == "s2" and not player.hasNext
    player.next()  # end of queue: stays
    assert player.currentId == "s2"
    player.previous()  # just started: previous song
    assert player.currentId == "s1"

    player.stop()
    assert not player.hasTrack and not player.playing


def test_auto_advance_then_stop(player, songs, wait):
    player.playList(songs, 1)
    wait(lambda: player.currentId == "s2", timeout=10)
    wait(lambda: player.playbackStatus == "Stopped", timeout=10)
    assert player.currentId == "s2"  # the queue is kept after the last song


def test_plays_the_filtered_list(player, songs):
    filtered = FilterModel()
    filtered.setSourceModel(songs)
    filtered.filterText = "song 2"
    player.playList(filtered, 0)
    assert player.currentId == "s2" and not player.hasNext and not player.hasPrevious


def test_seek_and_volume(player, songs):
    seeks = []
    player.seeked.connect(seeks.append)
    player.playList(songs, 0)
    player.seek(-5)
    assert seeks == [0]
    player.volume = 3
    assert player.volume == 1.0

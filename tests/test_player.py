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


def test_pause_releases_the_audio_stream(player, songs, wait):
    # A paused QMediaPlayer keeps its audio stream running: Plasma shows Kpod as still playing.
    media = player._out._player
    player.playList(songs, 0)
    wait(lambda: player.playing)
    assert media.audioOutput() is not None
    player.togglePlay()
    wait(lambda: player.playbackStatus == "Paused")
    assert media.audioOutput() is None
    player.togglePlay()
    wait(lambda: player.playing)
    assert media.audioOutput() is not None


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
    player.volume = 0.2  # this computer: the system volume applies, Kpod stays at full level
    assert player.volume == 1.0 and not player.volumeAdjustable
    player.volumeDown()
    assert player.volume == 1.0


def test_queue_model_and_jump(player, songs):
    player.playList(songs, 0)
    assert [s.id for s in player.queue.items()] == ["s0", "s1", "s2"] and player.queueIndex == 0
    player.playIndex(2)
    assert player.currentId == "s2" and player.queueIndex == 2 and not player.hasNext
    player.playIndex(9)  # out of range: ignored
    assert player.currentId == "s2"
    player.playOne(songs, 1)
    assert [s.id for s in player.queue.items()] == ["s1"]
    player.stop()
    assert player.queue.count == 0 and player.queueIndex == -1


def test_shuffle(player, qapp):
    model = DataclassListModel(Song)
    model.set_items([Song(f"s{i}", f"Song {i}", "Artist", "Album", i, 1, "al1", "wav", 128, 8000, 16)
                     for i in range(30)])
    changes = []
    player.shuffleChanged.connect(lambda: changes.append(player.shuffle))
    player.playList(model, 4)
    player.shuffle = True
    order = [s.id for s in player.queue.items()]
    assert order[:5] == ["s0", "s1", "s2", "s3", "s4"] and order != [s.id for s in model.items()]
    assert player.currentId == "s4" and player.queueIndex == 4
    player.next()
    current = player.currentId
    player.shuffle = False
    assert [s.id for s in player.queue.items()] == [s.id for s in model.items()]
    assert player.currentId == current and player.queueIndex == int(current[1:])
    assert changes == [True, False]
    player.shuffle = True
    player.playList(model, 10)  # a new queue starts with the clicked song, the rest shuffled
    assert player.currentId == "s10" and player.queueIndex == 0 and player.shuffle


def test_playback_is_reported_to_the_server(player, songs, wait, server):
    player.playList(songs, 1)  # 1 s songs: s1 ends by itself, then s2
    wait(lambda: player.currentId == "s2", timeout=10)
    player.stop()
    player.shutdown()  # waits for the reports
    reports = [(q["mediaId"], q["state"]) for q in server.calls("reportPlayback")]
    assert reports[:2] == [("s1", "starting"), ("s1", "playing")]
    assert ("s1", "stopped") in reports and ("s2", "starting") in reports
    assert reports[-1] == ("s2", "stopped")
    assert server.calls("scrobble") == []  # the server counts plays from the reports

"""Cast output with a fake device (never a real one): commands, statuses, switching outputs."""

import urllib.request
import uuid
from types import SimpleNamespace

import pytest
import shiboken6

pytest.importorskip("PySide6.QtMultimedia")
pytest.importorskip("pychromecast")  # CastOutput uses its constants and response helper

from fake_server import PASSWORD, USER  # noqa: E402
from kpod.backend import Song, SubsonicClient  # noqa: E402
from kpod.ui import cast  # noqa: E402
from kpod.ui.cast import CastDevice, CastOutput  # noqa: E402
from kpod.ui.models import DataclassListModel  # noqa: E402
from kpod.ui.player import Player  # noqa: E402


class FakeMediaController:
    def __init__(self):
        self.status = SimpleNamespace(media_session_id=None)
        self.listeners = []
        self.calls = []

    def register_status_listener(self, listener):
        self.listeners.append(listener)

    answer = {"type": "MEDIA_STATUS"}  # the device's answer to LOAD
    refused: tuple[str, ...] = ()  # MIME types answered with LOAD_FAILED

    def play_media(self, url, mime, callback_function=None, **kwargs):
        self.calls.append(("play_media", url, mime, kwargs))
        self.status.media_session_id = 1
        callback_function(True, {"type": "LOAD_FAILED"} if mime in self.refused else self.answer)

    def __getattr__(self, name):  # play, pause, stop, seek
        if name in ("play", "pause", "stop", "seek"):
            return lambda *args: self.calls.append((name, *args))
        raise AttributeError(name)

    def send(self, state, content_id, current_time=0.0, idle_reason=None, duration=1.0):
        """Fire a media status, as the device would (from another thread in reality)."""
        status = SimpleNamespace(player_state=state, idle_reason=idle_reason, current_time=current_time,
                                 duration=duration, content_id=content_id)
        for listener in self.listeners:
            listener.new_media_status(status)


class FakeCast:
    def __init__(self, fail=False):
        self.media_controller = FakeMediaController()
        self.status = SimpleNamespace(volume_level=0.4)
        self.fail = fail
        self.app_id = None  # nothing running: the device sleeps
        self.app_display_name = None
        self.calls = []
        self.listeners = []
        self.connection_listeners = []

    def wait(self, timeout=None):
        if self.fail:
            raise TimeoutError("no answer")

    def register_status_listener(self, listener):
        self.listeners.append(listener)

    def register_connection_listener(self, listener):
        self.connection_listeners.append(listener)

    def set_volume(self, level):
        self.calls.append(("set_volume", level))

    def start_app(self, app_id, timeout=None):
        self.calls.append(("start_app", app_id))
        self.app_id = app_id

    def quit_app(self):
        self.calls.append(("quit_app",))

    def disconnect(self, timeout=None):
        self.calls.append(("disconnect",))


INFO = SimpleNamespace(friendly_name="Fake Speaker", host="127.0.0.1", uuid=uuid.uuid4(), model_name="Fake")
SONG = Song("s1-0", "Song 0", "Artist 1", "Album 1", 1, 1, "al1", "flac", 900, 44100, 16)


@pytest.fixture
def client(server):
    return SubsonicClient(server.url, USER, PASSWORD, timeout=5)


@pytest.fixture
def device(qapp):
    return FakeCast()


@pytest.fixture
def output(qapp, client, device, wait):
    out = CastOutput(INFO, None, lambda: client, connect=lambda: device)
    wait(lambda: out._cast is device)
    yield out
    if shiboken6.isValid(out):
        out.close(wait=True)


def test_launches_the_media_receiver_once(output, device, wait):
    output.load(SONG)
    output.load(SONG)
    wait(lambda: len(device.media_controller.calls) == 2)
    assert device.calls == [("start_app", "CC1AD845")]


def test_refused_song(output, device, wait):
    failed = []
    output.failed.connect(failed.append)
    device.media_controller.answer = {"type": "LOAD_FAILED"}
    output.load(SONG)
    wait(lambda: failed)
    assert failed == ["Fake Speaker: the device refused the song (LOAD_FAILED)"]
    mc = device.media_controller
    assert [c[2] for c in mc.calls] == ["audio/flac", "audio/mpeg"]  # tried transcoded, once


def test_refused_original_is_transcoded(output, device, server, wait):
    failed = []
    output.failed.connect(failed.append)
    mc = device.media_controller
    mc.refused = ("audio/flac",)
    output.load(SONG, 2000)
    wait(lambda: len(mc.calls) == 2)
    (_, _, first, _), (_, url, mime, kwargs) = mc.calls
    assert (first, mime, kwargs["current_time"]) == ("audio/flac", "audio/mpeg", 2.0)
    with urllib.request.urlopen(url, timeout=5):
        pass
    assert {k: server.calls("stream")[-1][k] for k in ("format", "maxBitRate")} == {
        "format": "mp3", "maxBitRate": "320"}
    mc.send("PLAYING", url, current_time=0.5)  # the transcoded song's statuses are followed
    wait(lambda: output.position >= 500)
    assert output.state == "Playing" and failed == []


def test_undecodable_original_is_transcoded(output, device, wait):
    failed, states = [], []
    output.failed.connect(failed.append)
    output.stateChanged.connect(lambda: states.append(output.state))
    output.load(SONG)
    mc = device.media_controller
    wait(lambda: mc.calls)
    url = mc.calls[0][1]
    mc.send("PLAYING", url, current_time=0.5)
    mc.send("IDLE", url, current_time=0.5, idle_reason="ERROR")
    mc.send("IDLE", url, current_time=0.5, idle_reason="ERROR")  # repeated: still one retry
    wait(lambda: len(mc.calls) == 2)
    _, retry, mime, kwargs = mc.calls[1]
    assert mime == "audio/mpeg" and kwargs["current_time"] == 0.5 and kwargs["autoplay"]
    assert failed == [] and "Stopped" not in states

    mc.send("IDLE", retry, idle_reason="ERROR")  # transcoded fails too: reported
    wait(lambda: failed)
    assert failed == ["Fake Speaker couldn't play this song"] and len(mc.calls) == 2


def test_position_ticks_while_playing(output, device, qapp, wait):
    ticks = []
    output.positionChanged.connect(lambda: ticks.append(output.position))
    output.load(SONG)
    wait(lambda: len(ticks) >= 3, timeout=3)  # the 500 ms timer, not only statuses


def test_late_callbacks_after_close(qapp, client, device, wait):
    out = CastOutput(INFO, None, lambda: client, connect=lambda: device)
    wait(lambda: out._cast is device)
    out.close(wait=True)
    qapp.processEvents()  # deleteLater
    for listener in device.listeners:  # pychromecast's thread may still report
        listener.new_cast_status(SimpleNamespace(volume_level=0.1))
    for listener in device.connection_listeners:
        listener.new_connection_status(SimpleNamespace(status="DISCONNECTED"))


def test_load_plays_through_the_proxy(output, device, server, wait):
    wait(lambda: output.volume == pytest.approx(0.4))  # from the device, through a queued signal
    output.load(SONG, 1500, autoplay=True)
    assert output.state == "Playing" and output.duration == 1000
    mc = device.media_controller
    wait(lambda: mc.calls)
    name, url, mime, kwargs = mc.calls[0]
    assert mime == "audio/flac" and kwargs["current_time"] == 1.5 and kwargs["autoplay"]
    assert kwargs["stream_type"] == "BUFFERED"
    assert kwargs["metadata"]["title"] == "Song 0" and kwargs["metadata"]["metadataType"] == 3
    assert url.startswith("http://127.0.0.1:") and "t=" not in url
    cover = kwargs["metadata"]["images"][0]["url"]
    with urllib.request.urlopen(url, timeout=5) as r:  # the device fetches the song...
        assert r.read() == server.wav
    with urllib.request.urlopen(cover, timeout=5) as r:  # ...and the cover, from Kpod
        assert r.headers["Content-Type"] == "image/png"
    assert server.calls("stream")[-1]["format"] == "raw"


def test_statuses(output, device, wait):
    ended, failed = [], []
    output.ended.connect(lambda: ended.append(True))
    output.failed.connect(failed.append)
    output.load(SONG)
    mc = device.media_controller
    wait(lambda: mc.calls)
    url = mc.calls[0][1]
    mc.send("IDLE", "http://old/song", idle_reason="FINISHED")  # the previous song: ignored
    mc.send("PLAYING", url, current_time=0.25)
    wait(lambda: output.position >= 250)
    mc.send("PAUSED", url, current_time=0.5)
    wait(lambda: output.state == "Paused")
    assert output.position == 500
    mc.send("IDLE", url, idle_reason="FINISHED")
    wait(lambda: ended)
    mc.send("IDLE", url, idle_reason="FINISHED")  # repeated status: one `ended` only
    wait(lambda: output.state == "Stopped")
    assert ended == [True] and failed == []


def test_commands(output, device, wait):
    output.load(SONG)
    mc = device.media_controller
    wait(lambda: mc.calls)
    output.pause()
    output.seek(700)  # paused: kept for play(), a Cast seek would resume playback
    output.play()
    output.volume = 0.9
    wait(lambda: len(mc.calls) == 3 and len(device.calls) == 2)
    assert [c[0] for c in mc.calls[1:]] == ["pause", "seek"] and mc.calls[2][1] == 0.7
    assert device.calls == [("start_app", "CC1AD845"), ("set_volume", 0.9)]
    output.seek(100)  # playing: sent at once
    output.stop()
    output.play()  # stopped: loads the song again
    wait(lambda: [c[0] for c in mc.calls][-3:] == ["seek", "stop", "play_media"])


def test_close_ends_the_session(qapp, client, device, wait):
    out = CastOutput(INFO, None, lambda: client, connect=lambda: device)
    wait(lambda: out._cast is device)
    destroyed = []
    out.destroyed.connect(lambda: destroyed.append(True))
    out.close(wait=True)
    assert device.calls == [("quit_app",), ("disconnect",)]
    wait(lambda: destroyed)  # deleted once released


class FakeDevices:
    def __init__(self, qapp):
        self.model = DataclassListModel(CastDevice)
        self.model.set_items([CastDevice(str(INFO.uuid), INFO.friendly_name, "Fake")])
        self.zconf = None

    def info(self, device_id):
        return INFO if device_id == str(INFO.uuid) else None


@pytest.fixture
def player(qapp, client, monkeypatch):
    devices = {}

    def connect(info, zconf, **kwargs):
        devices["cast"] = FakeCast(fail=devices.get("fail", False))
        return devices["cast"]

    monkeypatch.setattr(cast, "pychromecast", SimpleNamespace(get_chromecast_from_cast_info=connect))
    p = Player(lambda: client)
    p.volume = 0.0
    p.set_cast_devices(FakeDevices(qapp))
    p.devices = devices
    yield p
    p.stop()
    p.shutdown()


def test_switch_output_keeps_the_song_and_position(player, wait):
    songs = DataclassListModel(Song)
    songs.set_items([SONG, Song("s1-1", "Song 1", "Artist 1", "Album 1", 2, 1, "al1", "mp3", 320, 44100, 0)])
    player.playList(songs, 0)
    wait(lambda: player.playing)
    assert player.castAvailable and player.outputs.count == 1 and player.output == ""
    player.setOutput(str(INFO.uuid))
    assert player.output == str(INFO.uuid) and player.outputName == "Fake Speaker" and player.playing
    mc = lambda: player.devices["cast"].media_controller  # noqa: E731
    wait(lambda: "cast" in player.devices and mc().calls)
    assert mc().calls[0][3]["autoplay"]
    url = mc().calls[0][1]
    mc().send("IDLE", url, idle_reason="FINISHED")  # end of the song on the device: next one
    wait(lambda: player.currentId == "s1-1" and len(mc().calls) == 2)
    assert mc().calls[1][2] == "audio/mpeg"
    player.setOutput("")  # back to this computer, still playing
    assert player.output == "" and player.currentId == "s1-1"
    wait(lambda: ("quit_app",) in player.devices["cast"].calls)
    wait(lambda: player.playing)


def test_volume_steps_on_the_device(player, wait):
    songs = DataclassListModel(Song)
    songs.set_items([SONG])
    player.playList(songs, 0)
    player.setOutput(str(INFO.uuid))
    assert player.volumeAdjustable
    wait(lambda: player.volume == pytest.approx(0.4))  # the device's level
    player.volumeUp()
    player.volumeUp()
    assert player.volume == pytest.approx(0.42)
    wait(lambda: ("set_volume", 0.42) in player.devices["cast"].calls)
    for _ in range(50):
        player.volumeDown()
    assert player.volume == 0.0
    player.setOutput("")
    assert not player.volumeAdjustable and player.volume == 1.0


def test_unreachable_device_falls_back_paused(player, wait):
    errors = []
    player.errorOccurred.connect(errors.append)
    player.devices["fail"] = True
    songs = DataclassListModel(Song)
    songs.set_items([SONG])
    player.playList(songs, 0)
    player.setOutput(str(INFO.uuid))
    wait(lambda: player.output == "")
    assert errors == ["Couldn't connect to Fake Speaker"] and not player.playing
    player.setOutput("gone")  # not discovered (any more)
    assert player.output == "" and errors[-1] == "This device is no longer available"

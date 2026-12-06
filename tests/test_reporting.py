"""PlaybackReporter: what is reported to the server, and when (fake clock, synchronous calls)."""

import pytest

from kpod.backend import PlaybackReporter, Song
from kpod.backend import reporting

SONG = Song("s1", "Song", "Artist", "Album", 1, 300, "", "flac", 900, 44100, 16)  # 5 min
SHORT = Song("s2", "Jingle", "Artist", "Album", 2, 20, "", "flac", 900, 44100, 16)


class FakeClient:
    url = "http://server"

    def __init__(self, playback_report: bool):
        self.playback_report = playback_report
        self.calls: list[tuple] = []

    def supports(self, extension):
        return extension == "playbackReport" and self.playback_report

    def report_playback(self, song_id, position_ms, state):
        self.calls.append(("report", song_id, position_ms, state))

    def scrobble(self, song_id, submission, time_ms=None):
        self.calls.append(("scrobble", song_id, submission, time_ms))


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


def make(clock, playback_report: bool):
    client = FakeClient(playback_report)
    reporter = PlaybackReporter(lambda: client, clock=clock, wall=lambda: 1_700_000_000.0, run=lambda job: job())
    return reporter, client


def play_for(reporter, clock, seconds, start=0):
    """Play `seconds` from `start` (s), ticking every 5 s like the Player."""
    reporter.state(True, start * 1000)
    for t in range(5, seconds + 1, 5):
        clock.now += 5
        reporter.tick((start + t) * 1000)


def test_playback_report(clock):
    reporter, client = make(clock, playback_report=True)
    reporter.song(SONG)
    play_for(reporter, clock, 65)
    reporter.state(False, 65_000)
    reporter.seek(120_000)
    reporter.song(None)
    assert client.calls == [
        ("report", "s1", 0, "starting"),
        ("report", "s1", 0, "playing"),
        ("report", "s1", 30_000, "playing"),  # heartbeats
        ("report", "s1", 60_000, "playing"),
        ("report", "s1", 65_000, "paused"),
        ("report", "s1", 120_000, "paused"),
        ("report", "s1", 120_000, "stopped"),
    ]  # no scrobble: the server counts the play itself


def test_end_of_song_and_next(clock):
    reporter, client = make(clock, playback_report=True)
    reporter.song(SONG)
    reporter.state(True, 0)
    clock.now += 300
    reporter.finished()
    reporter.song(SHORT)
    reporter.finished()  # once stopped, nothing more for this play
    reporter.state(False, 0)
    assert client.calls[2:] == [("report", "s1", 300_000, "stopped"), ("report", "s2", 0, "starting"),
                                ("report", "s2", 20_000, "stopped")]


def test_scrobble_once_listened_long_enough(clock):
    reporter, client = make(clock, playback_report=False)
    reporter.song(SONG)
    play_for(reporter, clock, 145)
    assert client.calls == [("scrobble", "s1", False, None)]  # now playing
    play_for(reporter, clock, 10, start=145)  # half of the song: counted
    play_for(reporter, clock, 100, start=155)
    reporter.song(None)
    assert client.calls == [("scrobble", "s1", False, None), ("scrobble", "s1", True, 1_700_000_000_000)]


def test_seeking_is_not_listening(clock):
    reporter, client = make(clock, playback_report=False)
    reporter.song(SONG)
    play_for(reporter, clock, 10)
    reporter.seek(290_000)
    clock.now += 5
    reporter.finished()
    assert [c for c in client.calls if c[2] is True] == []


def test_pauses_are_not_listening(clock):
    reporter, client = make(clock, playback_report=False)
    reporter.song(SONG)
    play_for(reporter, clock, 100)
    reporter.state(False, 100_000)
    clock.now += 3600
    reporter.tick(100_000)
    assert len(client.calls) == 1
    play_for(reporter, clock, 50, start=100)  # resumed: now playing again, then counted
    assert [c[2] for c in client.calls] == [False, False, True]


def test_four_minutes_count_and_short_songs_never(clock):
    reporter, client = make(clock, playback_report=False)
    long = Song("s3", "Long", "Artist", "Album", 3, 3600, "", "flac", 900, 44100, 16)
    reporter.song(long)
    play_for(reporter, clock, 240)
    assert client.calls[-1][:3] == ("scrobble", "s3", True)
    reporter.song(SHORT)
    play_for(reporter, clock, 20)
    reporter.finished()
    assert client.calls[-1] == ("scrobble", "s2", False, None)


def test_logged_out_and_failures(clock, caplog):
    reporter = PlaybackReporter(lambda: None, clock=clock, run=lambda job: job())
    reporter.song(SONG)
    reporter.state(True, 0)  # nothing to report to
    client = FakeClient(True)

    def fail(*args):
        raise reporting.SubsonicError("offline")

    client.report_playback = fail
    reporter = PlaybackReporter(lambda: client, clock=clock, run=lambda job: job())
    reporter.song(SONG)
    assert "Could not report" in caplog.text


def test_worker_thread_keeps_order(server):
    from kpod.backend import SubsonicClient
    from fake_server import PASSWORD, USER

    client = SubsonicClient(server.url, USER, PASSWORD, timeout=5)
    reporter = PlaybackReporter(lambda: client)
    reporter.song(SONG)
    reporter.state(True, 0)
    reporter.state(False, 1000)
    reporter.shutdown()
    assert [q["state"] for q in server.calls("reportPlayback")] == ["starting", "playing", "paused", "stopped"]
    assert server.calls("reportPlayback")[0]["mediaType"] == "song"
    assert len(server.calls("getOpenSubsonicExtensions")) == 1

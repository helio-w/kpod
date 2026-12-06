"""Tells the server what is playing: Navidrome's Now Playing, play counts and scrobbles.

Two ways, depending on the server:
- OpenSubsonic `playbackReport` (Navidrome 0.62+, what its web UI uses): `reportPlayback` with the
  state (starting, playing, paused, stopped) and position, on every change and every
  HEARTBEAT seconds while playing. The server counts the play itself: no `scrobble` then, or
  plays would count twice.
- Otherwise, the classic `scrobble`: `submission=false` ("now playing") when a song starts or
  resumes, `submission=true` (counts the play, forwarded to Last.fm/ListenBrainz) once listened
  to long enough (the usual rule: songs over 30 s, half of it or 4 minutes), once per play.

Listened time is measured with a clock while playing, not from the position: seeking forward
doesn't count as listening. Calls run in order on one worker thread; failures are logged only
(a flaky network must not flood the user with errors).

Not Qt: the player calls `song()`, `state()`, `seek()`, `tick()`, `finished()` and `shutdown()`.
"""

import logging
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from .subsonic import Song, SubsonicClient, SubsonicError

log = logging.getLogger(__name__)

HEARTBEAT = 30.0  # seconds between two "playing" reports (playbackReport)
MIN_DURATION = 30  # seconds: shorter songs are never scrobbled
MAX_THRESHOLD = 240.0  # seconds listened that always count (else half the song)


@dataclass
class _Play:
    """One play of a song, from load to stop."""
    song: Song
    client: SubsonicClient
    started: float  # wall clock (s), for the scrobble's `time`
    position: int = 0  # last known position (ms)
    playing: bool = False
    listened: float = 0.0  # seconds, while playing
    since: float | None = None  # monotonic clock when playing started, None if not playing
    last_report: float = 0.0  # monotonic clock of the last report
    counted: bool = False  # listened to long enough (scrobbled with the classic API)
    stopped: bool = False

    @property
    def threshold(self) -> float:
        return min(self.song.duration / 2, MAX_THRESHOLD)


class PlaybackReporter:
    def __init__(self, client: Callable[[], SubsonicClient | None],
                 clock: Callable[[], float] = time.monotonic, wall: Callable[[], float] = time.time,
                 run: Callable[[Callable[[], None]], None] | None = None):
        """`client`: the current server client; `run(job)`: how to run a server call (default: in
        order on a worker thread; tests pass a synchronous one)."""
        self._client = client
        self._clock, self._wall = clock, wall
        self._play: _Play | None = None
        self._modes: dict[str, bool] = {}  # server URL -> supports playbackReport (worker thread)
        self._queue: queue.Queue | None = None
        self._thread: threading.Thread | None = None
        self._run = run or self._enqueue

    # -- events (GUI thread) -----------------------------------------------------------

    def song(self, song: Song | None) -> None:
        """A song was loaded (None: nothing plays any more). Ends the previous play."""
        self._stop()
        client = self._client()
        if song is None or client is None:
            self._play = None
            return
        self._play = play = _Play(song, client, self._wall(), last_report=self._clock())
        self._send(play, "starting")

    def state(self, playing: bool, position: int) -> None:
        """The output started or stopped playing (pause, buffering, end)."""
        play = self._play
        if play is None or play.stopped or playing == play.playing:
            return
        self._update(play, position)
        play.playing = playing
        play.since = self._clock() if playing else None
        self._send(play, "playing" if playing else "paused")

    def seek(self, position: int) -> None:
        if (play := self._play) is not None and not play.stopped:
            self._update(play, position)
            play.position = position
            self._send(play, "playing" if play.playing else "paused")

    def tick(self, position: int) -> None:
        """Called every few seconds: counts the play once listened enough, keeps the server's
        position fresh while playing."""
        play = self._play
        if play is None or play.stopped:
            return
        self._update(play, position)
        if play.playing and self._clock() - play.last_report >= HEARTBEAT:
            self._send(play, "playing", heartbeat=True)

    def finished(self) -> None:
        """The song played to its end (the next one, if any, is loaded after)."""
        if (play := self._play) is not None and not play.stopped:
            self._update(play, play.song.duration * 1000)
            self._stop()

    def shutdown(self, timeout: float = 3.0) -> None:
        """Report the current play stopped and wait (a little) for pending calls."""
        self._stop()
        self._play = None
        if self._thread is not None:
            self._queue.put(None)
            self._thread.join(timeout)
            self._thread = None

    # -- internals -------------------------------------------------------------------

    def _update(self, play: _Play, position: int) -> None:
        """Account the time listened since the last event, and count the play when due."""
        play.position = position
        now = self._clock()
        if play.since is not None:
            play.listened += now - play.since
            play.since = now
        if not play.counted and play.song.duration > MIN_DURATION and play.listened >= play.threshold:
            play.counted = True
            self._send(play, "count")

    def _stop(self) -> None:
        play = self._play
        if play is None or play.stopped:
            return
        self._update(play, play.position)
        play.stopped, play.playing, play.since = True, False, None
        self._send(play, "stopped")

    def _send(self, play: _Play, event: str, heartbeat: bool = False) -> None:
        """Queue the server call(s) for an event: starting, playing, paused, stopped or count."""
        play.last_report = self._clock()
        client, song, position, started = play.client, play.song, play.position, play.started
        self._run(lambda: self._call(client, song, event, position, started, heartbeat))

    def _call(self, client: SubsonicClient, song: Song, event: str, position: int, started: float,
              heartbeat: bool) -> None:
        """Worker thread: the actual call(s), depending on what the server supports."""
        what = f'"{song.title}" by {song.artist}'
        try:
            if client.url not in self._modes:
                self._modes[client.url] = client.supports("playbackReport")
                log.info("Playback reports to %s: %s", client.url,
                         "reportPlayback" if self._modes[client.url] else "scrobble")
            if self._modes[client.url]:
                if event != "count":  # the server counts the play itself
                    client.report_playback(song.id, position, event)
                    (log.debug if heartbeat else log.info)("Reported %s %s at %s", what, event,
                                                           _time(position))
            elif event == "playing":
                if not heartbeat:
                    client.scrobble(song.id, submission=False)
                    log.info("Reported %s now playing", what)
            elif event == "count":
                client.scrobble(song.id, submission=True, time_ms=int(started * 1000))
                log.info("Scrobbled %s", what)
        except SubsonicError as e:
            log.warning("Could not report %s %s: %s", what, event, e)

    def _enqueue(self, job: Callable[[], None]) -> None:
        if self._thread is None:
            self._queue = queue.Queue()
            self._thread = threading.Thread(target=self._work, args=(self._queue,), daemon=True)
            self._thread.start()
        self._queue.put(job)

    @staticmethod
    def _work(jobs: queue.Queue) -> None:
        while (job := jobs.get()) is not None:
            job()


def _time(ms: int) -> str:
    seconds = ms // 1000
    return f"{seconds // 60}:{seconds % 60:02d}"

"""Audio playback of a PlayQueue of songs, on this computer or a Cast device, exposed to QML.

What plays is reported to the server (Now Playing, play counts, scrobbles: see
backend/reporting.py), whatever the output, and the computer is kept awake while playing
(also on a Cast device: it streams through Kpod).
"""

import logging
from collections.abc import Callable

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from kpod.backend import PlaybackReporter, PlayQueue, Song, SubsonicClient

from . import cast
from .inhibit import SleepInhibitor
from .models import DataclassListModel
from .outputs import LocalOutput, Output

VOLUME_STEP = 0.01  # of a Cast device's volume, per click of -/+
REPORT_TICK = 5000  # ms between two checks of the listened time (see PlaybackReporter.tick)

log = logging.getLogger(__name__)


class Player(QObject):
    trackChanged = Signal()
    playingChanged = Signal()
    positionChanged = Signal()
    durationChanged = Signal()
    volumeChanged = Signal()
    shuffleChanged = Signal()
    outputChanged = Signal()
    seeked = Signal(int)  # new position (ms), after an explicit seek
    errorOccurred = Signal(str)

    def __init__(self, client: Callable[[], SubsonicClient | None], parent=None):
        super().__init__(parent)
        self._client = client
        self._queue: PlayQueue[Song] = PlayQueue()
        self._queue_model = DataclassListModel(Song, self)  # the queue in play order
        self._devices: cast.CastDevices | None = None
        self._empty_devices = DataclassListModel(cast.CastDevice, self)
        self._output_id = ""  # Cast device id, "" for this computer
        self._local = LocalOutput(client, self)
        self._out: Output = self._local
        self._attach(self._local)
        self._reporter = PlaybackReporter(client)
        self.playingChanged.connect(lambda: self._reporter.state(self.playing, self._out.position))
        self._inhibitor = SleepInhibitor(self)
        self.playingChanged.connect(lambda: self._inhibitor.set_active(self.playing))
        self._report_timer = QTimer(self, interval=REPORT_TICK,
                                    timeout=lambda: self._reporter.tick(self._out.position))
        self._report_timer.start()

    # -- internals -----------------------------------------------------------

    def _attach(self, out: Output) -> None:
        current = lambda: out is self._out  # noqa: E731 - outputs replaced later stay silent
        out.stateChanged.connect(lambda: current() and self.playingChanged.emit())
        out.positionChanged.connect(lambda: current() and self.positionChanged.emit())
        out.durationChanged.connect(lambda: current() and self.durationChanged.emit())
        out.volumeChanged.connect(lambda: current() and self.volumeChanged.emit())
        out.ended.connect(lambda: current() and self._on_ended())
        out.failed.connect(lambda message: current() and self.errorOccurred.emit(message))
        out.lost.connect(lambda message: current() and self._on_lost(message))

    def _load(self, song: Song | None, start_ms: int = 0, autoplay: bool = True) -> None:
        if song is not None:
            log.info('Playing "%s" by %s (%s/%s in the queue, on %s)', song.title, song.artist,
                     self._queue.index + 1, len(self._queue.items), self._out.name)
        self._reporter.song(song)
        self._out.load(song, start_ms, autoplay)
        self.trackChanged.emit()

    def _start(self, songs: list[Song], start: int | None = 0) -> None:
        """Replace the queue and play."""
        song = self._queue.set(songs, start)
        self._queue_model.set_items(self._queue.items)
        self._load(song)

    def _on_ended(self):
        self._reporter.finished()
        if self._queue.has_next:
            self._load(self._queue.next())
        else:
            self._out.stop()
            self.playingChanged.emit()

    def _on_lost(self, message: str):
        self.errorOccurred.emit(message)
        self._switch("", keep_playing=False)  # back to this computer, paused

    def _song(self) -> Song | None:
        return self._queue.current

    @property
    def song(self) -> Song | None:
        """Current song (Python-side access, e.g. for MPRIS)."""
        return self._queue.current

    # -- properties ------------------------------------------------------------

    @Property(bool, notify=trackChanged)
    def hasTrack(self):
        return self._song() is not None

    @Property(str, notify=trackChanged)
    def currentId(self):
        return self._song().id if self._song() else ""

    @Property(str, notify=trackChanged)
    def title(self):
        return self._song().title if self._song() else ""

    @Property(str, notify=trackChanged)
    def artist(self):
        return self._song().artist if self._song() else ""

    @Property(str, notify=trackChanged)
    def album(self):
        return self._song().album if self._song() else ""

    @Property(str, notify=trackChanged)
    def coverArt(self):
        return self._song().cover_art if self._song() else ""

    @Property(QObject, constant=True)
    def queue(self):
        """The queue, in play order (a song list model)."""
        return self._queue_model

    @Property(int, notify=trackChanged)
    def queueIndex(self):
        """Row of the current song in `queue` (-1 if none)."""
        return self._queue.index

    @Property(bool, notify=shuffleChanged)
    def shuffle(self):
        return self._queue.shuffle

    @shuffle.setter
    def shuffle(self, on):
        if on == self._queue.shuffle:
            return
        log.info("Shuffle %s", "on" if on else "off")
        self._queue.shuffle = on
        self._queue_model.set_items(self._queue.items)
        self.shuffleChanged.emit()
        self.trackChanged.emit()  # same song, new position in the queue and next/previous

    @Property(bool, notify=trackChanged)
    def hasNext(self):
        return self._queue.has_next

    @Property(bool, notify=trackChanged)
    def hasPrevious(self):
        return self._queue.has_previous

    @Property(bool, notify=playingChanged)
    def playing(self):
        return self._out.state == "Playing"

    @Property(str, notify=playingChanged)
    def playbackStatus(self):
        """"Playing", "Paused" or "Stopped" (MPRIS vocabulary)."""
        return self._out.state

    @Property(int, notify=positionChanged)
    def position(self):
        return self._out.position

    @Property(int, notify=durationChanged)
    def duration(self):
        # Fall back to the duration known from the server while loading.
        return self._out.duration or (self._song().duration * 1000 if self._song() else 0)

    @Property(float, notify=volumeChanged)
    def volume(self):
        return self._out.volume

    @volume.setter
    def volume(self, value):
        self._out.volume = max(0.0, min(1.0, value))

    @Property(bool, notify=outputChanged)
    def volumeAdjustable(self):
        """False on this computer: the system volume applies (no volume control in Kpod)."""
        return self._out.adjustable

    @Slot()
    def volumeUp(self):
        self._step_volume(+1)

    @Slot()
    def volumeDown(self):
        self._step_volume(-1)

    def _step_volume(self, direction: int) -> None:
        if self._out.adjustable:
            # Fine steps: some devices (soundbars) are already loud at a few percent.
            self.volume = round(self._out.volume + direction * VOLUME_STEP, 2)

    # -- outputs ---------------------------------------------------------------

    def set_cast_devices(self, devices: "cast.CastDevices") -> None:
        """Offer these Cast devices as outputs (see app.py)."""
        self._devices = devices
        self.outputChanged.emit()

    @Property(bool, notify=outputChanged)
    def castAvailable(self):
        return self._devices is not None

    @Property(QObject, notify=outputChanged)
    def outputs(self):
        """Cast devices found on the network (a list model: itemId, name, model)."""
        return self._devices.model if self._devices else self._empty_devices

    @Property(str, notify=outputChanged)
    def output(self):
        """Id of the Cast device playing, "" for this computer."""
        return self._output_id

    @Property(str, notify=outputChanged)
    def outputName(self):
        return self._out.name

    @Slot(str)
    def setOutput(self, device_id):
        """Play on a Cast device ("" = this computer), carrying on the current song where it is."""
        self._switch(device_id, keep_playing=True)

    def _switch(self, device_id: str, keep_playing: bool) -> None:
        if device_id == self._output_id:
            return
        info = self._devices.info(device_id) if device_id and self._devices else None
        if device_id and info is None:
            self.errorOccurred.emit("This device is no longer available")
            return
        position, was_playing = self._out.position, self._out.state == "Playing"
        old = self._out
        if info is None:
            self._out, self._output_id = self._local, ""
        else:
            self._out = cast.CastOutput(info, self._devices.zconf, self._client, self)
            self._output_id = device_id
            self._attach(self._out)
        if old is not self._local:
            old.close()  # deletes itself once the device is released
        else:
            old.load(None)
        if (song := self._song()) is not None:
            self._out.load(song, position, was_playing and keep_playing)
        log.info("Output: %s", self._out.name)
        self.outputChanged.emit()
        self.playingChanged.emit()
        self.positionChanged.emit()
        self.durationChanged.emit()
        self.volumeChanged.emit()

    def shutdown(self) -> None:
        """Stop and release a Cast device (at exit), tell the server playback stopped, allow sleep."""
        self._report_timer.stop()
        self._reporter.shutdown()
        self._inhibitor.release()
        self._queue.clear()
        if self._out is not self._local:
            self._out.close(wait=True)
        self._local.close()

    # -- slots -----------------------------------------------------------------

    @Slot(QObject, int)
    def playList(self, model, row):
        """Play the songs of a list model (filtered or not), starting at row."""
        self._start(model.items(), row)

    @Slot(QObject, int)
    def playOne(self, model, row):
        """Play only the song at `row` of a list model."""
        items = model.items()
        if 0 <= row < len(items):
            self._start([items[row]])

    def play_songs(self, songs: list[Song]) -> None:
        """Replace the queue with `songs` and play the first (with shuffle: a random one)."""
        self._start(songs, None)

    @Slot(int)
    def playIndex(self, row):
        """Jump to a song of the queue."""
        if (song := self._queue.jump(row)) is not None:
            self._load(song)

    @Slot()
    def play(self):
        if self.hasTrack:
            self._out.play()

    @Slot()
    def pause(self):
        self._out.pause()

    @Slot()
    def stopPlayback(self):
        """Stop but keep the queue (MPRIS Stop)."""
        self._out.stop()

    @Slot()
    def togglePlay(self):
        if not self.hasTrack:
            return
        if self.playing:
            log.info("Pause")
            self._out.pause()
        else:
            log.info("Resume")
            self._out.play()

    @Slot()
    def next(self):
        if self._queue.has_next:
            self._load(self._queue.next())

    @Slot()
    def previous(self):
        # Like most players: restart the song unless it just started.
        if self._out.position > 3000 or not self._queue.has_previous:
            self.seek(0)
        else:
            self._load(self._queue.previous())

    @Slot(int)
    def seek(self, ms):
        ms = max(0, ms)
        self._reporter.seek(ms)
        self._out.seek(ms)
        self.seeked.emit(ms)

    @Slot()
    def stop(self):
        self._queue.clear()
        self._queue_model.set_items([])
        self._load(None)

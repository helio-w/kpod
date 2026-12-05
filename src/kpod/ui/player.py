"""Audio playback of a PlayQueue of songs, exposed to QML."""

from collections.abc import Callable

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

from kpod.backend import PlayQueue, Song, SubsonicClient

from .models import DataclassListModel


class Player(QObject):
    trackChanged = Signal()
    playingChanged = Signal()
    positionChanged = Signal()
    durationChanged = Signal()
    volumeChanged = Signal()
    shuffleChanged = Signal()
    seeked = Signal(int)  # new position (ms), after an explicit seek
    errorOccurred = Signal(str)

    def __init__(self, client: Callable[[], SubsonicClient | None], parent=None):
        super().__init__(parent)
        self._client = client
        self._queue: PlayQueue[Song] = PlayQueue()
        self._queue_model = DataclassListModel(Song, self)  # the queue in play order
        self._output = QAudioOutput(self)
        self._output.setVolume(0.8)
        self._player = QMediaPlayer(self)
        self._player.setAudioOutput(self._output)

        self._player.positionChanged.connect(self.positionChanged)
        self._player.durationChanged.connect(self.durationChanged)
        self._player.playbackStateChanged.connect(self.playingChanged)
        self._output.volumeChanged.connect(self.volumeChanged)
        self._player.mediaStatusChanged.connect(self._on_status)
        self._player.errorOccurred.connect(
            lambda _err, message: self.errorOccurred.emit(f"Playback error: {message}"))

    # -- internals -----------------------------------------------------------

    def _load(self, song: Song | None) -> None:
        client = self._client()
        if song is None or client is None:
            self._player.stop()
            self._player.setSource(QUrl())
        else:
            self._player.setSource(QUrl(client.stream_url(song.id)))
            self._player.play()
        self.trackChanged.emit()

    def _start(self, songs: list[Song], start: int | None = 0) -> None:
        """Replace the queue and play."""
        song = self._queue.set(songs, start)
        self._queue_model.set_items(self._queue.items)
        self._load(song)

    def _on_status(self, status):
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            if self._queue.has_next:
                self._load(self._queue.next())
            else:
                self._player.stop()
                self.playingChanged.emit()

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
        return self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState

    @Property(str, notify=playingChanged)
    def playbackStatus(self):
        """"Playing", "Paused" or "Stopped" (MPRIS vocabulary)."""
        state = self._player.playbackState()
        if state == QMediaPlayer.PlaybackState.PlayingState:
            return "Playing"
        if state == QMediaPlayer.PlaybackState.PausedState:
            return "Paused"
        return "Stopped"

    @Property(int, notify=positionChanged)
    def position(self):
        return self._player.position()

    @Property(int, notify=durationChanged)
    def duration(self):
        # Fall back to the duration known from the server while loading.
        return self._player.duration() or (self._song().duration * 1000 if self._song() else 0)

    @Property(float, notify=volumeChanged)
    def volume(self):
        return self._output.volume()

    @volume.setter
    def volume(self, value):
        self._output.setVolume(max(0.0, min(1.0, value)))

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
            self._player.play()

    @Slot()
    def pause(self):
        self._player.pause()

    @Slot()
    def stopPlayback(self):
        """Stop but keep the queue (MPRIS Stop)."""
        self._player.stop()

    @Slot()
    def togglePlay(self):
        if not self.hasTrack:
            return
        if self.playing:
            self._player.pause()
        else:
            self._player.play()

    @Slot()
    def next(self):
        if self._queue.has_next:
            self._load(self._queue.next())

    @Slot()
    def previous(self):
        # Like most players: restart the song unless it just started.
        if self._player.position() > 3000 or not self._queue.has_previous:
            self.seek(0)
        else:
            self._load(self._queue.previous())

    @Slot(int)
    def seek(self, ms):
        ms = max(0, ms)
        self._player.setPosition(ms)
        self.seeked.emit(ms)

    @Slot()
    def stop(self):
        self._queue.clear()
        self._queue_model.set_items([])
        self._load(None)

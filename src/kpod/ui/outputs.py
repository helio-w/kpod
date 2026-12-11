"""Where songs play: this computer (LocalOutput) or a Cast device (cast.CastOutput).

The Player keeps the queue and drives one output at a time; every output has the same
interface: load/play/pause/stop/seek, state ("Playing", "Paused", "Stopped"), position and
duration in ms, volume 0..1 (`adjustable`: whether Kpod sets it), and signals (`ended` when a song finished by itself, `failed`
for a song that can't play, `lost` when the output is gone and the Player must switch back).
"""

from collections.abc import Callable

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

from kpod.backend import Song, SubsonicClient


class Output(QObject):
    stateChanged = Signal()
    positionChanged = Signal()
    durationChanged = Signal()
    volumeChanged = Signal()
    ended = Signal()
    failed = Signal(str)
    lost = Signal(str)

    name = ""  # shown to the user ("" for this computer)
    adjustable = False  # volume set from Kpod (a Cast device); else left to the system mixer

    def load(self, song: Song | None, start_ms: int = 0, autoplay: bool = True) -> None: ...
    def play(self) -> None: ...
    def pause(self) -> None: ...
    def stop(self) -> None: ...
    def seek(self, ms: int) -> None: ...
    def close(self) -> None:
        """Release the output (stops playing on it)."""

    @property
    def state(self) -> str: return "Stopped"
    @property
    def position(self) -> int: return 0
    @property
    def duration(self) -> int: return 0
    @property
    def volume(self) -> float: return 1.0
    @volume.setter
    def volume(self, value: float) -> None: ...


class LocalOutput(Output):
    """QMediaPlayer streaming from Navidrome (in-process: the Subsonic URL never leaves Kpod).
    Always at full level: the system volume (Plasma, media keys) is the volume control."""

    def __init__(self, client: Callable[[], SubsonicClient | None], parent=None):
        super().__init__(parent)
        self._client = client
        self._start_ms = 0  # position to restore once the media is loaded
        self._audio = QAudioOutput(self)
        self._audio.setVolume(1.0)
        self._player = QMediaPlayer(self)
        self._player.setAudioOutput(self._audio)
        self._player.positionChanged.connect(self.positionChanged)
        self._player.durationChanged.connect(self.durationChanged)
        self._player.playbackStateChanged.connect(self.stateChanged)
        self._player.mediaStatusChanged.connect(self._on_status)
        self._player.errorOccurred.connect(
            lambda _err, message: self.failed.emit(f"Playback error: {message}"))

    def load(self, song, start_ms=0, autoplay=True):
        client = self._client()
        if song is None or client is None:
            self._player.stop()
            self._player.setSource(QUrl())
            return
        self._start_ms = start_ms
        self._player.setSource(QUrl(client.stream_url(song.id)))
        self.play() if autoplay else self.pause()

    def _on_status(self, status):
        Status = QMediaPlayer.MediaStatus
        if self._start_ms and status in (Status.LoadedMedia, Status.BufferedMedia):
            self._player.setPosition(self._start_ms)  # ignored before the media is loaded
            self._start_ms = 0
        elif status == Status.EndOfMedia:
            self.ended.emit()

    def _sound(self, on: bool) -> None:
        # A paused QMediaPlayer (FFmpeg backend, Qt 6.12) keeps its PulseAudio/PipeWire stream
        # running (uncorked, writing silence): Plasma shows Kpod as still playing. Detaching the
        # audio output closes the stream; the position is kept. (Sleep: see inhibit.py.)
        self._player.setAudioOutput(self._audio if on else None)

    def play(self):
        self._sound(True)
        self._player.play()

    def pause(self):
        self._player.pause()
        self._sound(False)

    def stop(self):
        self._player.stop()

    def seek(self, ms):
        self._player.setPosition(ms)

    def close(self):
        self.load(None)

    @property
    def state(self):
        return {QMediaPlayer.PlaybackState.PlayingState: "Playing",
                QMediaPlayer.PlaybackState.PausedState: "Paused"}.get(self._player.playbackState(), "Stopped")

    @property
    def position(self):
        return self._start_ms or self._player.position()

    @property
    def duration(self):
        return self._player.duration()

    @property
    def volume(self):
        return 1.0

    @volume.setter
    def volume(self, value):
        pass  # see the class docstring

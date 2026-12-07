"""Google Cast output (pychromecast, optional): device discovery and playback on a device.

pychromecast is blocking and runs its own threads. Here, every call to it goes through
one worker thread (in order, never on the GUI thread), and its status callbacks, which
arrive on its socket thread, are passed to the GUI thread with queued signals.
The device plays from a local proxy (backend.cast_proxy): Navidrome URLs never leave Kpod.
Songs go as they are when the device should play them (cast_stream), else transcoded by
Navidrome; if the device still refuses the original file, or fails to decode it, the song is
loaded again, transcoded.
"""

import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import shiboken6 as Shiboken
from PySide6.QtCore import QObject, QTimer, Signal

from kpod.backend import Song, SubsonicClient
from kpod.backend.cast_proxy import TRANSCODE, StreamProxy, cast_stream, lan_address

from .models import DataclassListModel
from .outputs import Output

try:
    import pychromecast
    from pychromecast.config import APP_MEDIA_RECEIVER
    from pychromecast.discovery import create_zeroconf
    from pychromecast.response_handler import WaitResponse
except ImportError:  # optional system package (python-pychromecast)
    pychromecast = None

log = logging.getLogger(__name__)

CONNECT_TIMEOUT = 15  # s, also the time a sleeping device gets to wake up
CLOSE_TIMEOUT = 5  # s, at exit
MUSIC_TRACK = 3  # Cast metadataType of MusicTrackMediaMetadata


def available() -> bool:
    return pychromecast is not None


@dataclass
class CastDevice:
    id: str  # uuid
    name: str  # friendly name, e.g. "JBL BAR 300"
    model: str


class CastDevices(QObject):
    """Cast devices on the LAN (mDNS `_googlecast._tcp`), as a list model; call start()."""

    _changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.model = DataclassListModel(CastDevice, self)
        self.zconf = None
        self._browser = None
        self._changed.connect(self._refresh)

    def start(self) -> None:
        if not available() or self._browser:
            return
        self.zconf = create_zeroconf()
        notify = lambda *args: self._changed.emit()  # noqa: E731 - zeroconf threads
        self._browser = pychromecast.CastBrowser(pychromecast.SimpleCastListener(notify, notify, notify),
                                                 self.zconf)
        self._browser.start_discovery()

    def stop(self) -> None:
        if self._browser:
            self._browser.stop_discovery()  # also closes zeroconf
            self._browser = None

    def info(self, device_id: str):
        """pychromecast CastInfo of a device, or None."""
        if not self._browser:
            return None
        return next((i for u, i in list(self._browser.devices.items()) if str(u) == device_id), None)

    def _refresh(self):
        infos = list(self._browser.devices.values()) if self._browser else []
        devices = sorted((CastDevice(str(i.uuid), i.friendly_name or i.host, i.model_name or "")
                          for i in infos), key=lambda d: d.name.casefold())
        if devices != self.model.items():
            self.model.set_items(devices)


@dataclass
class _MediaStatus:  # a copy of pychromecast's MediaStatus, taken on its thread
    state: str
    idle_reason: str | None
    current_time: float
    duration: float | None
    content_id: str | None


class CastOutput(Output):
    """Plays on one Cast device, through the Default Media Receiver."""

    adjustable = True

    _media = Signal(object)  # _MediaStatus
    _volume = Signal(float)
    _connection = Signal(str)
    _error = Signal(str)
    _closed = Signal()

    def __init__(self, info, zconf, client: Callable[[], SubsonicClient | None], parent=None,
                 connect: Callable | None = None):
        super().__init__(parent)
        self.name = info.friendly_name or info.host
        self._info, self._zconf, self._client = info, zconf, client
        self._connect_device = connect or (lambda: pychromecast.get_chromecast_from_cast_info(
            info, zconf, tries=3, retry_wait=2, timeout=CONNECT_TIMEOUT))
        self._pool = ThreadPoolExecutor(1, thread_name_prefix="kpod-cast")
        self._cast = None
        self._proxy: StreamProxy | None = None
        self._closing = False
        self._song: Song | None = None
        self._url = ""  # content id of the current song on the device
        self._original = False  # the device got the original file (else Navidrome transcodes)
        self._ended_url = ""
        self._state = "Stopped"
        self._time, self._at = 0.0, time.monotonic()  # last known position (s) and when
        self._duration_ms = 0
        self._pending_seek: float | None = None  # seek while paused: applied on play
        self._level = 1.0
        self._wanted_level: float | None = None

        self._media.connect(self._on_media)
        self._volume.connect(self._on_volume)
        self._connection.connect(self._on_connection)
        self._error.connect(self.failed)
        self._closed.connect(self.deleteLater)  # only once pychromecast has let go of the device
        self._timer = QTimer(self, interval=500)
        self._timer.timeout.connect(self.positionChanged.emit)
        self._submit(self._open)

    # -- worker thread -------------------------------------------------------------

    def _submit(self, work, *args):
        def run():
            try:
                work(*args)
            except _Silent:
                pass
            except Exception as e:  # noqa: BLE001 - network, device gone, timeouts
                log.warning("cast %s: %s", self.name, e)
                if not self._closing:
                    self._error.emit(f"{self.name}: {e}")
        return self._pool.submit(run)

    def _open(self):
        cast = None
        try:
            cast = self._connect_device()
            cast.wait(timeout=CONNECT_TIMEOUT)
            self._proxy = StreamProxy(lan_address(self._info.host))
        except Exception as e:  # noqa: BLE001 - asleep without network standby, gone...
            log.warning("cast %s: %s", self.name, e)
            if cast is not None:
                cast.disconnect(timeout=0)  # stop its reconnect attempts
            self._connection.emit(f"Couldn't connect to {self.name}")
            raise _Silent from e
        cast.media_controller.register_status_listener(_MediaListener(self))
        cast.register_status_listener(_ReceiverListener(self))
        cast.register_connection_listener(_ConnectionListener(self))
        self._cast = cast
        if cast.status:
            self._volume.emit(cast.status.volume_level)

    def _do_load(self, song: Song, start: float, autoplay: bool, transcode: bool = False):
        client = self._client()
        if self._cast is None or client is None:
            return
        fmt, kbps, mime = (*TRANSCODE, "audio/mpeg") if transcode else cast_stream(song)
        url = self._proxy.publish(client.stream_url(song.id, fmt, kbps), mime)
        metadata = {"metadataType": MUSIC_TRACK, "title": song.title, "artist": song.artist,
                    "albumName": song.album, "trackNumber": song.track}
        if song.cover_art:
            metadata["images"] = [{"url": self._proxy.publish(client.cover_art_url(song.cover_art, 600))}]
        # The media controller would send LOAD to whatever app runs on the device if it speaks
        # the media protocol (another sender's session); launch ours explicitly. Launching is also
        # what wakes a device in network standby.
        if self._cast.app_id != APP_MEDIA_RECEIVER:
            log.info("cast %s: launching the Default Media Receiver (running: %s)", self.name,
                     self._cast.app_display_name)
            self._cast.start_app(APP_MEDIA_RECEIVER, timeout=CONNECT_TIMEOUT)
        self._url, self._original = url, fmt == "raw"
        answer = WaitResponse(CONNECT_TIMEOUT, "load")
        self._cast.media_controller.play_media(url, mime, current_time=start, autoplay=autoplay,
                                               stream_type="BUFFERED", metadata=metadata,
                                               callback_function=answer.callback)
        answer.wait_response()  # raises on timeout or if the message couldn't be sent
        kind = (answer.response or {}).get("type", "")
        if kind in ("LOAD_FAILED", "LOAD_CANCELLED", "INVALID_REQUEST"):
            if self._original and kind == "LOAD_FAILED" and self._url == url:
                self._transcoded(song, start, autoplay, f"refused the original file ({mime})")
                return
            raise RuntimeError(f"the device refused the song ({kind})")
        log.debug("cast %s: playing %s (%s)", self.name, song.title, mime)

    def _transcoded(self, song: Song, start: float, autoplay: bool, why: str):
        log.info("cast %s: %s, asking the server for %s", self.name, why, TRANSCODE[0].upper())
        self._original = False  # once per load
        self._do_load(song, start, autoplay, transcode=True)

    def _retry(self, song: Song, start: float, autoplay: bool):
        if not self._url and self._song is song:  # no other song loaded meanwhile
            self._transcoded(song, start, autoplay, "couldn't play the original file")

    def _media_call(self, method: str, *args):
        if self._cast is not None and self._cast.media_controller.status.media_session_id is not None:
            getattr(self._cast.media_controller, method)(*args)

    def _apply_volume(self):
        while self._cast is not None and (level := self._wanted_level) is not None:
            self._wanted_level = None
            self._cast.set_volume(level)

    def _shutdown(self):
        cast, self._cast = self._cast, None
        if cast is not None:
            try:
                cast.quit_app()  # ends the session: the device goes back to idle
            finally:
                cast.disconnect(timeout=CLOSE_TIMEOUT)
        if self._proxy:
            self._proxy.close()
        self._closed.emit()

    # -- GUI thread ----------------------------------------------------------------

    def _set_state(self, state: str):
        if state != self._state:
            self._state = state
            self._timer.start() if state == "Playing" else self._timer.stop()
            self.stateChanged.emit()

    def _mark(self, seconds: float):
        self._time, self._at = seconds, time.monotonic()
        self.positionChanged.emit()

    def _on_media(self, s: _MediaStatus):
        if s.content_id != self._url or not self._url:
            return  # the previous song, or another app's
        if s.duration:
            duration = round(s.duration * 1000)
            if duration != self._duration_ms:
                self._duration_ms = duration
                self.durationChanged.emit()
        if s.state in ("PLAYING", "BUFFERING", "PAUSED"):
            self._mark(s.current_time)
            self._set_state("Paused" if s.state == "PAUSED" else "Playing")
        elif s.state == "IDLE" and s.idle_reason == "ERROR" and self._original and self._song is not None:
            # The device couldn't decode the original file: once per load, try it transcoded.
            self._original, self._url = False, ""  # ignore the failed load's other statuses
            self._submit(self._retry, self._song, s.current_time, self._state == "Playing")
        elif s.state == "IDLE":
            self._set_state("Stopped")
            if s.idle_reason == "FINISHED" and self._ended_url != self._url:
                self._ended_url = self._url
                self.ended.emit()
            elif s.idle_reason == "ERROR":
                self.failed.emit(f"{self.name} couldn't play this song")

    def _on_volume(self, level: float):
        if self._wanted_level is None and abs(level - self._level) > 1e-3:
            self._level = level
            self.volumeChanged.emit()

    def _on_connection(self, message: str):
        if not self._closing:
            self._set_state("Stopped")
            self.lost.emit(message)

    def load(self, song, start_ms=0, autoplay=True):
        if song is None:
            self._song = None
            self.stop()
            return
        self._song = song
        self._url = ""  # ignore the previous song's statuses from now on
        self._pending_seek = None
        self._duration_ms = song.duration * 1000
        self.durationChanged.emit()
        self._mark(start_ms / 1000)
        self._set_state("Playing" if autoplay else "Paused")
        self._submit(self._do_load, song, start_ms / 1000, autoplay)

    def play(self):
        if self._state == "Playing":
            return
        if self._state == "Stopped":  # nothing loaded on the device any more
            if self._song is not None:
                self.load(self._song)
            return
        self._set_state("Playing")
        self._at = time.monotonic()
        seek, self._pending_seek = self._pending_seek, None
        # A seek resumes playback on Cast ("PLAYBACK_START"): one command does both.
        self._submit(self._media_call, *(("seek", seek) if seek is not None else ("play",)))

    def pause(self):
        if self._state != "Playing":
            return
        self._mark(self.position / 1000)
        self._set_state("Paused")
        self._submit(self._media_call, "pause")

    def stop(self):
        self._set_state("Stopped")
        self._url = ""
        self._submit(self._media_call, "stop")

    def seek(self, ms):
        self._mark(ms / 1000)
        if self._state == "Playing":
            self._submit(self._media_call, "seek", ms / 1000)
        else:  # seeking would start playback: wait for play()
            self._pending_seek = ms / 1000

    def close(self, wait: bool = False):
        self._closing = True
        self._timer.stop()
        future = self._submit(self._shutdown)
        self._pool.shutdown(wait=False)
        if wait:
            try:
                future.result(timeout=CLOSE_TIMEOUT + 2)
            except TimeoutError:
                log.warning("cast %s: no answer while closing", self.name)

    @property
    def state(self):
        return self._state

    @property
    def position(self):
        seconds = self._time + (time.monotonic() - self._at if self._state == "Playing" else 0)
        ms = round(seconds * 1000)
        return min(ms, self._duration_ms) if self._duration_ms else ms

    @property
    def duration(self):
        return self._duration_ms

    @property
    def volume(self):
        return self._level

    @volume.setter
    def volume(self, value):
        self._level = value
        self.volumeChanged.emit()
        pending = self._wanted_level is not None
        self._wanted_level = value
        if not pending:  # a slider drag sends the latest level, not every step
            self._submit(self._apply_volume)


class _Silent(Exception):
    """Already reported (through `lost`)."""


# pychromecast listeners: called on its socket thread, they only copy and signal.


def _alive(output: CastOutput) -> bool:
    """False once the output is closing (or its Qt object deleted): late calls are dropped."""
    try:
        return not output._closing and Shiboken.isValid(output)
    except RuntimeError:
        return False


class _MediaListener:
    def __init__(self, output: CastOutput):
        self.output = output

    def new_media_status(self, status):
        if not _alive(self.output):
            return
        self.output._media.emit(_MediaStatus(status.player_state, status.idle_reason,
                                             status.current_time or 0.0, status.duration, status.content_id))

    def load_media_failed(self, queue_item_id, error_code):
        # Also answers the LOAD request: CastOutput._do_load handles it (transcodes or reports).
        log.debug("cast %s: load failed (error %s)", self.output.name, error_code)


class _ReceiverListener:
    def __init__(self, output: CastOutput):
        self.output = output

    def new_cast_status(self, status):
        if _alive(self.output):
            self.output._volume.emit(status.volume_level)


class _ConnectionListener:
    def __init__(self, output: CastOutput):
        self.output = output

    def new_connection_status(self, status):
        if status.status in ("FAILED", "FAILED_RESOLVE", "DISCONNECTED") and _alive(self.output):
            self.output._connection.emit(f"Lost the connection to {self.output.name}")

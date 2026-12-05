"""MPRIS2 D-Bus service: lets media keys and Plasma's media controls drive the
player. Uses dbus-python on the GLib main loop, which Qt also runs on Linux.

Optional: if dbus-python is unavailable, `start_mpris` returns None.
"""

import logging
import os
import threading
from collections.abc import Callable

from PySide6.QtCore import QObject, Signal

from kpod.backend import CoverCache, SubsonicClient, SubsonicError

from .player import Player

try:
    import dbus
    import dbus.service
    from dbus.mainloop.glib import DBusGMainLoop
except ImportError:  # pragma: no cover - depends on system packages
    dbus = None

log = logging.getLogger(__name__)

BUS_NAME = "org.mpris.MediaPlayer2.kpod"
OBJECT_PATH = "/org/mpris/MediaPlayer2"
ROOT_IFACE = "org.mpris.MediaPlayer2"
PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"
PROPS_IFACE = "org.freedesktop.DBus.Properties"
NO_TRACK = "/org/mpris/MediaPlayer2/TrackList/NoTrack"


class Mpris(QObject):
    """Qt-side glue: tracks the player and owns the D-Bus object."""

    raiseRequested = Signal()
    quitRequested = Signal()
    _coverReady = Signal(str, str)  # cover id, file URL (from a worker thread)

    def __init__(self, player: Player, client: Callable[[], SubsonicClient | None], parent=None):
        super().__init__(parent)
        self.player = player
        self._client = client
        self._covers: dict[str, str] = {}  # cover id -> file URL
        self._service = _Service(self)

        player.trackChanged.connect(self._on_track)
        player.playingChanged.connect(
            lambda: self._service.changed(PLAYER_IFACE, "PlaybackStatus"))
        player.volumeChanged.connect(lambda: self._service.changed(PLAYER_IFACE, "Volume"))
        player.shuffleChanged.connect(lambda: self._service.changed(PLAYER_IFACE, "Shuffle"))
        player.seeked.connect(lambda ms: self._service.Seeked(dbus.Int64(ms * 1000)))
        self._coverReady.connect(self._on_cover)

    # -- player state as MPRIS values ------------------------------------------

    def trackid(self) -> str:
        song = self.player.song
        # Object paths only allow [A-Za-z0-9_]: hex-encode the server id.
        return f"/org/kde/kpod/track/t{song.id.encode().hex()}" if song else NO_TRACK

    def metadata(self) -> dict:
        song = self.player.song
        if song is None:
            return {"mpris:trackid": dbus.ObjectPath(NO_TRACK)}
        meta = {
            "mpris:trackid": dbus.ObjectPath(self.trackid()),
            "mpris:length": dbus.Int64(song.duration * 1_000_000),
            "xesam:title": song.title,
            "xesam:artist": dbus.Array([song.artist] if song.artist else [], signature="s"),
            "xesam:album": song.album,
            "xesam:trackNumber": dbus.Int32(song.track),
        }
        if url := self._covers.get(song.cover_art):
            meta["mpris:artUrl"] = url
        return meta

    def properties(self, interface: str) -> dict:
        p = self.player
        if interface == ROOT_IFACE:
            return {
                "CanQuit": True,
                "CanRaise": True,
                "HasTrackList": False,
                "Identity": "Kpod",
                "DesktopEntry": "org.kde.kpod",
                "SupportedUriSchemes": dbus.Array([], signature="s"),
                "SupportedMimeTypes": dbus.Array([], signature="s"),
            }
        if interface == PLAYER_IFACE:
            return {
                "PlaybackStatus": p.playbackStatus,
                "Rate": dbus.Double(1.0),
                "MinimumRate": dbus.Double(1.0),
                "MaximumRate": dbus.Double(1.0),
                "Metadata": dbus.Dictionary(self.metadata(), signature="sv"),
                "Volume": dbus.Double(p.volume),
                "Shuffle": dbus.Boolean(p.shuffle),
                "Position": dbus.Int64(p.position * 1000),
                "CanGoNext": p.hasNext,
                "CanGoPrevious": p.hasTrack,
                "CanPlay": p.hasTrack,
                "CanPause": p.hasTrack,
                "CanSeek": p.hasTrack,
                "CanControl": True,
            }
        raise dbus.exceptions.DBusException(
            f"No such interface {interface}", name="org.freedesktop.DBus.Error.UnknownInterface")

    # -- updates -------------------------------------------------------------------

    def _on_track(self):
        self._service.changed(PLAYER_IFACE, "Metadata", "CanGoNext", "CanGoPrevious",
                              "CanPlay", "CanPause", "CanSeek")
        song, client = self.player.song, self._client()
        if song and song.cover_art and song.cover_art not in self._covers and client:
            threading.Thread(target=self._fetch_cover, args=(client, song.cover_art),
                             daemon=True).start()

    def _fetch_cover(self, client: SubsonicClient, cover_id: str):  # worker thread
        try:
            path = CoverCache(client).path(cover_id)
        except (SubsonicError, OSError) as e:
            log.debug("cover %s unavailable: %s", cover_id, e)
            return
        if path:
            self._coverReady.emit(cover_id, path.as_uri())

    def _on_cover(self, cover_id: str, url: str):
        self._covers[cover_id] = url
        if self.player.song and self.player.song.cover_art == cover_id:
            self._service.changed(PLAYER_IFACE, "Metadata")


if dbus is not None:

    class _Service(dbus.service.Object):
        def __init__(self, mpris: Mpris):
            DBusGMainLoop(set_as_default=True)
            bus = dbus.SessionBus()
            # Not `_name`: dbus.service.Object uses that attribute internally,
            # and losing the BusName reference releases the name.
            try:
                self._bus_name = dbus.service.BusName(BUS_NAME, bus, do_not_queue=True)
            except dbus.exceptions.NameExistsException:
                # Another instance: the spec allows a unique suffix.
                self._bus_name = dbus.service.BusName(f"{BUS_NAME}.instance{os.getpid()}", bus)
            super().__init__(bus, OBJECT_PATH)
            self.mpris = mpris

        @property
        def player(self) -> Player:
            return self.mpris.player

        def changed(self, interface: str, *names: str):
            props = self.mpris.properties(interface)
            self.PropertiesChanged(interface, {n: props[n] for n in names}, [])

        # org.mpris.MediaPlayer2
        @dbus.service.method(ROOT_IFACE)
        def Raise(self):
            self.mpris.raiseRequested.emit()

        @dbus.service.method(ROOT_IFACE)
        def Quit(self):
            self.mpris.quitRequested.emit()

        # org.mpris.MediaPlayer2.Player
        @dbus.service.method(PLAYER_IFACE)
        def Next(self):
            self.player.next()

        @dbus.service.method(PLAYER_IFACE)
        def Previous(self):
            self.player.previous()

        @dbus.service.method(PLAYER_IFACE)
        def Pause(self):
            self.player.pause()

        @dbus.service.method(PLAYER_IFACE)
        def PlayPause(self):
            self.player.togglePlay()

        @dbus.service.method(PLAYER_IFACE)
        def Stop(self):
            self.player.stopPlayback()

        @dbus.service.method(PLAYER_IFACE)
        def Play(self):
            self.player.play()

        @dbus.service.method(PLAYER_IFACE, in_signature="x")
        def Seek(self, offset_us):
            target = self.player.position + offset_us // 1000
            if target > self.player.duration:
                self.player.next()
            else:
                self.player.seek(max(0, target))

        @dbus.service.method(PLAYER_IFACE, in_signature="ox")
        def SetPosition(self, track_id, position_us):
            if track_id == self.mpris.trackid() and 0 <= position_us // 1000 <= self.player.duration:
                self.player.seek(position_us // 1000)

        @dbus.service.method(PLAYER_IFACE, in_signature="s")
        def OpenUri(self, uri):
            pass  # no URI schemes supported

        @dbus.service.signal(PLAYER_IFACE, signature="x")
        def Seeked(self, position_us):
            pass

        # org.freedesktop.DBus.Properties
        @dbus.service.method(PROPS_IFACE, in_signature="ss", out_signature="v")
        def Get(self, interface, name):
            props = self.mpris.properties(interface)
            if name not in props:
                raise dbus.exceptions.DBusException(
                    f"No such property {name}", name="org.freedesktop.DBus.Error.UnknownProperty")
            return props[name]

        @dbus.service.method(PROPS_IFACE, in_signature="s", out_signature="a{sv}")
        def GetAll(self, interface):
            return self.mpris.properties(interface)

        @dbus.service.method(PROPS_IFACE, in_signature="ssv")
        def Set(self, interface, name, value):
            if interface == PLAYER_IFACE and name == "Volume":
                self.player.volume = float(value)
            elif interface == PLAYER_IFACE and name == "Shuffle":
                self.player.shuffle = bool(value)
            else:
                raise dbus.exceptions.DBusException(
                    f"Property {name} is read-only", name="org.freedesktop.DBus.Error.PropertyReadOnly")

        @dbus.service.signal(PROPS_IFACE, signature="sa{sv}as")
        def PropertiesChanged(self, interface, changed, invalidated):
            pass


def start_mpris(player: Player, client: Callable[[], SubsonicClient | None]) -> Mpris | None:
    """Register the MPRIS service; None if D-Bus is unavailable."""
    if dbus is None:
        log.warning("dbus-python not available: media keys (MPRIS) disabled")
        return None
    try:
        return Mpris(player, client)
    except dbus.exceptions.DBusException as e:
        log.warning("MPRIS disabled: %s", e)
        return None

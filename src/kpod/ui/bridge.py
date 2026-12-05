"""QObject exposing the backend to QML. Network calls run on worker threads."""

import threading
from collections.abc import Callable

from PySide6.QtCore import Property, QObject, Signal, Slot

from kpod.backend import (
    Album, Artist, Config, Pin, PinStore, Playlist, Song, SubsonicClient,
    clear_config, load_config, save_config,
)

from .models import DataclassListModel
from .player import Player


class Backend(QObject):
    configuredChanged = Signal()
    busyChanged = Signal()
    librariesChanged = Signal()
    libraryIdChanged = Signal()
    pinsChanged = Signal()
    errorOccurred = Signal(str)

    # Internal: marshal worker results back to the GUI thread.
    _result = Signal(int, object, object)
    _failed = Signal(int, str)
    _done = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._client: SubsonicClient | None = None
        self._generation = 0  # bumped to discard results from stale requests
        self._pending = 0
        self._libraries: list[dict] = []
        self._library_id = ""

        self._artists = DataclassListModel(Artist, self)
        self._albums = DataclassListModel(Album, self)
        self._songs = DataclassListModel(Song, self)
        self._playlists = DataclassListModel(Playlist, self)
        self._detail_albums = DataclassListModel(Album, self)
        self._detail_songs = DataclassListModel(Song, self)
        self._pins = DataclassListModel(Pin, self)
        self._pin_store: PinStore | None = None

        self._player = Player(self.client, self)
        self._player.errorOccurred.connect(self.errorOccurred)

        self._result.connect(self._on_result)
        self._failed.connect(self._on_failed)
        self._done.connect(self._on_done)

        if config := load_config():
            self._client = SubsonicClient(config.url, config.username, config.password)
            self._load_pins()
            self.refresh()

    # -- threading helpers ---------------------------------------------------

    def _run(self, work: Callable, on_result: Callable, stream: bool = False) -> None:
        """Run `work` in a thread; deliver result(s) to `on_result` on the GUI thread.

        With stream=True, `work` returns an iterator and each item is delivered.
        """
        gen = self._generation
        self._pending += 1
        if self._pending == 1:
            self.busyChanged.emit()

        def target():
            try:
                for value in (work() if stream else [work()]):
                    self._result.emit(gen, on_result, value)
            except Exception as e:  # noqa: BLE001 - surface any failure to the UI
                self._failed.emit(gen, str(e))
            finally:
                self._done.emit()

        threading.Thread(target=target, daemon=True).start()

    def _on_result(self, gen, callback, value):
        if gen == self._generation:
            callback(value)

    def _on_failed(self, gen, message):
        if gen == self._generation:
            self.errorOccurred.emit(message)

    def _on_done(self):
        self._pending -= 1
        if self._pending == 0:
            self.busyChanged.emit()

    def client(self) -> SubsonicClient | None:
        """Current server client (None when logged out)."""
        return self._client

    @property
    def _lib(self) -> str | None:
        return self._library_id or None

    # -- properties ----------------------------------------------------------

    @Property(bool, notify=configuredChanged)
    def configured(self):
        return self._client is not None

    @Property(bool, notify=busyChanged)
    def busy(self):
        return self._pending > 0

    @Property("QVariantList", notify=librariesChanged)
    def libraries(self):
        return self._libraries

    @Property(str, notify=libraryIdChanged)
    def libraryId(self):
        return self._library_id

    artists = Property(QObject, lambda self: self._artists, constant=True)
    albums = Property(QObject, lambda self: self._albums, constant=True)
    songs = Property(QObject, lambda self: self._songs, constant=True)
    playlists = Property(QObject, lambda self: self._playlists, constant=True)
    detailAlbums = Property(QObject, lambda self: self._detail_albums, constant=True)
    detailSongs = Property(QObject, lambda self: self._detail_songs, constant=True)
    pins = Property(QObject, lambda self: self._pins, constant=True)
    player = Property(QObject, lambda self: self._player, constant=True)

    @Property("QVariantList", notify=pinsChanged)
    def pinnedKeys(self):
        """["kind:id", ...], to bind pin states in QML."""
        return [p.key for p in self._pin_store.pins] if self._pin_store else []

    def _load_pins(self):
        self._pin_store = PinStore(f"{self._client.username}@{self._client.url}")
        self._pins.set_items(self._pin_store.pins)
        self.pinsChanged.emit()

    # -- slots -----------------------------------------------------------------

    @Slot(str, str, str)
    def login(self, url, username, password):
        client = SubsonicClient(url.strip(), username.strip(), password)

        def connect():  # runs on a worker thread: network + wallet access
            client.ping()
            save_config(Config(client.url, client.username, password))

        def connected(_):
            self._client = client
            self._load_pins()
            self.configuredChanged.emit()
            self.refresh()

        self._generation += 1
        self._run(connect, connected)

    @Slot()
    def logout(self):
        self._player.stop()
        self._run(clear_config, lambda _: None)
        self._client = None
        self._generation += 1
        self._libraries, self._library_id = [], ""
        for model in (self._artists, self._albums, self._songs, self._playlists,
                      self._detail_albums, self._detail_songs):
            model.set_items([])
        self._pin_store = None  # pins stay on disk for the next login
        self._pins.set_items([])
        self.pinsChanged.emit()
        self.librariesChanged.emit()
        self.libraryIdChanged.emit()
        self.configuredChanged.emit()

    @Slot(str)
    def setLibrary(self, library_id):
        if library_id != self._library_id:
            self._library_id = library_id
            self.libraryIdChanged.emit()
            self.refresh()

    @Slot()
    def refresh(self):
        if not self._client:
            return
        c, lib = self._client, self._lib
        self._generation += 1
        for model in (self._artists, self._albums, self._songs, self._playlists):
            model.set_items([])

        def set_libraries(libs):
            self._libraries = [{"id": l.id, "name": l.name} for l in libs]
            self.librariesChanged.emit()

        self._run(c.libraries, set_libraries)
        self._run(lambda: c.artists(lib), self._artists.set_items)
        self._run(lambda: c.albums(lib), self._albums.append_items, stream=True)
        self._run(lambda: c.songs(lib), self._songs.append_items, stream=True)
        self._run(c.playlists, self._playlists.set_items)

    @Slot(str)
    def loadArtistAlbums(self, artist_id):
        self._detail_albums.set_items([])
        self._run(lambda: self._client.artist_albums(artist_id), self._detail_albums.set_items)

    @Slot(str)
    def loadAlbumSongs(self, album_id):
        self._detail_songs.set_items([])
        self._run(lambda: self._client.album_songs(album_id), self._detail_songs.set_items)

    @Slot(str)
    def loadPlaylistSongs(self, playlist_id):
        self._detail_songs.set_items([])
        self._run(lambda: self._client.playlist_songs(playlist_id), self._detail_songs.set_items)

    @Slot(str, str, str, str)
    def togglePin(self, kind, item_id, name, cover_art):
        if not self._pin_store:
            return
        try:
            self._pin_store.toggle(Pin(kind, item_id, name, cover_art))
        except (OSError, ValueError) as e:
            self.errorOccurred.emit(f"Could not save pins: {e}")
        self._pins.set_items(self._pin_store.pins)
        self.pinsChanged.emit()

    @Slot(str, result=str)
    def coverUrl(self, cover_id):
        return self._client.cover_art_url(cover_id) if self._client else ""

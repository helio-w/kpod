"""QObject exposing the backend to QML. Network calls run on worker threads.

User actions (login, likes, playlist edits, pins, sync...) are logged on the "kpod" logger,
which `app.py` prints on stdout.
"""

import logging
import threading
from collections.abc import Callable

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from kpod.backend import (
    FORMATS, MAX_PARALLEL, Album, Artist, Config, Device, DeviceStore, Pin, PinStore, Playlist, Result, Song,
    Starred, SubsonicClient, clear_config, expand, find_devices, formats_for, load_config, make_plan,
    save_config, sync_device,
)

from .models import DataclassListModel
from .player import Player

log = logging.getLogger(__name__)


class Backend(QObject):
    configuredChanged = Signal()
    busyChanged = Signal()
    librariesChanged = Signal()
    libraryIdChanged = Signal()
    pinsChanged = Signal()
    likedChanged = Signal()
    playlistsChanged = Signal()  # ownPlaylistIds
    playlistDeleted = Signal(str)  # id: pages showing it close
    errorOccurred = Signal(str)
    notification = Signal(str)  # a done action worth telling (e.g. songs added to a playlist)
    deviceSettingsChanged = Signal()
    syncChanged = Signal()  # syncing, syncDeviceId, syncProgress, syncText
    syncPlanReady = Signal(str, str)  # device id, summary ("" if nothing to do)
    syncFinished = Signal(str)  # summary

    # Internal: marshal worker results back to the GUI thread.
    _result = Signal(int, object, object)
    _failed = Signal(int, object, str)  # generation, on_error (or None), message
    _done = Signal()
    _syncProgress = Signal(int, int, str)
    _syncDone = Signal(object)  # Result, or an error message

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
        self._own_playlists = DataclassListModel(Playlist, self)  # the ones we may edit
        self._liked_artists = DataclassListModel(Artist, self)
        self._liked_albums = DataclassListModel(Album, self)
        self._liked_songs = DataclassListModel(Song, self)
        self._liked: set[str] = set()  # "kind:id" of liked items
        self._like_pending = 0  # like/unlike requests in flight (see toggleLike)
        self._detail_playlist_id = ""  # playlist shown by detailSongs, if any
        self._detail_albums = DataclassListModel(Album, self)
        self._detail_songs = DataclassListModel(Song, self)
        self._pins = DataclassListModel(Pin, self)
        self._pin_store: PinStore | None = None
        self._devices = DataclassListModel(Device, self)
        self._device_store: DeviceStore | None = None
        self._sync_thread: threading.Thread | None = None
        self._sync_cancel = threading.Event()
        self._sync_device_id = ""
        self._sync_progress = 0.0
        self._sync_text = ""

        self._player = Player(self.client, self)
        self._player.errorOccurred.connect(self.errorOccurred)
        self.errorOccurred.connect(lambda message: log.warning("%s", message))

        self._result.connect(self._on_result)
        self._failed.connect(self._on_failed)
        self._done.connect(self._on_done)
        self._syncProgress.connect(self._on_sync_progress)
        self._syncDone.connect(self._on_sync_done)

        # Removable drives: polling mountinfo is cheap and needs no udisks D-Bus client.
        self._device_timer = QTimer(self, interval=3000, timeout=self._scan_devices)
        self._device_timer.start()
        self._scan_devices()

        if config := load_config():
            self._client = SubsonicClient(config.url, config.username, config.password)
            self._load_pins()
            self.refresh()

    # -- threading helpers ---------------------------------------------------

    def _run(self, work: Callable, on_result: Callable, stream: bool = False,
             on_error: Callable[[str], None] | None = None) -> None:
        """Run `work` in a thread; deliver result(s) to `on_result` on the GUI thread.

        With stream=True, `work` returns an iterator and each item is delivered.
        Failures go to `on_error` if given, to errorOccurred otherwise.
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
                self._failed.emit(gen, on_error, str(e))
            finally:
                self._done.emit()

        threading.Thread(target=target, daemon=True).start()

    def _on_result(self, gen, callback, value):
        if gen == self._generation:
            callback(value)

    def _on_failed(self, gen, on_error, message):
        if gen == self._generation:
            (on_error or self.errorOccurred.emit)(message)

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
    ownPlaylists = Property(QObject, lambda self: self._own_playlists, constant=True)
    likedArtists = Property(QObject, lambda self: self._liked_artists, constant=True)
    likedAlbums = Property(QObject, lambda self: self._liked_albums, constant=True)
    likedSongs = Property(QObject, lambda self: self._liked_songs, constant=True)
    detailAlbums = Property(QObject, lambda self: self._detail_albums, constant=True)
    detailSongs = Property(QObject, lambda self: self._detail_songs, constant=True)
    pins = Property(QObject, lambda self: self._pins, constant=True)
    devices = Property(QObject, lambda self: self._devices, constant=True)
    player = Property(QObject, lambda self: self._player, constant=True)

    @Property("QVariantList", notify=pinsChanged)
    def pinnedKeys(self):
        """["kind:id", ...], to bind pin states in QML."""
        return [p.key for p in self._pin_store.pins] if self._pin_store else []

    @Property("QVariantList", notify=playlistsChanged)
    def ownPlaylistIds(self):
        """Ids of the playlists the user may edit (their own)."""
        return [p.id for p in self._own_playlists.items()]

    def _describe(self, kind: str, item_id: str) -> str:
        """'album "Name"' from the loaded lists, for the log ('album <id>' if not loaded)."""
        models = {"song": (self._songs, self._detail_songs, self._liked_songs),
                  "album": (self._albums, self._detail_albums, self._liked_albums),
                  "artist": (self._artists, self._liked_artists),
                  "playlist": (self._playlists,)}.get(kind, ())
        item = next((i for m in models if (i := m.find(item_id))), None)
        return f'{kind} "{getattr(item, "title", None) or item.name}"' if item else f"{kind} {item_id}"

    @Property("QVariantMap", notify=likedChanged)
    def likedKeys(self):
        """{"kind:id": true} of liked items: a map, as song lists check it on every row."""
        return dict.fromkeys(self._liked, True)

    def _load_pins(self):
        account = f"{self._client.username}@{self._client.url}"
        self._pin_store = PinStore(account)
        self._pins.set_items(self._pin_store.pins)
        self._device_store = DeviceStore(account)
        self.pinsChanged.emit()
        self.deviceSettingsChanged.emit()

    # -- devices & sync ------------------------------------------------------------

    def _scan_devices(self):
        devices = find_devices()
        if devices != self._devices.items():
            self._devices.set_items(devices)
            self.deviceSettingsChanged.emit()  # syncKeys covers plugged devices only

    def _device(self, device_id: str) -> Device | None:
        return next((d for d in self._devices.items() if d.id == device_id), None)

    @Property("QVariantMap", notify=deviceSettingsChanged)
    def syncKeys(self):
        """{device id: ["kind:id", ...]} of picked items, for plugged devices."""
        if not self._device_store:
            return {}
        return {d.id: [p.key for p in self._device_store.settings(d).items] for d in self._devices.items()}

    @Slot(str, result="QVariantMap")
    def deviceInfo(self, device_id):
        """Name, kind, format, available formats and picked items of a device."""
        device = self._device(device_id)
        if device is None or self._device_store is None:
            return {}
        settings = self._device_store.settings(device)
        # Content: "picked" (the items), or "library:<id>" for a whole library ("" = all).
        contents = [{"id": "picked", "label": "Picked items"},
                    {"id": "library:", "label": "Whole library (all libraries)"}]
        if len(self._libraries) > 1:
            contents += [{"id": f"library:{lib['id']}", "label": f"Whole library: {lib['name']}"}
                         for lib in self._libraries]
        content = "picked" if settings.library is None else f"library:{settings.library}"
        return {
            "name": device.name,
            "kind": device.kind,
            "format": settings.format,
            "formats": [{"id": f, "label": FORMATS[f]} for f in formats_for(device.kind)],
            "content": content,
            "contents": contents,
            "parallel": settings.parallel,
            "maxParallel": MAX_PARALLEL,
            "items": [{"kind": p.kind, "itemId": p.id, "name": p.name, "cover": p.cover_art}
                      for p in settings.items],
        }

    @Slot(str, str, str, str, str)
    def toggleSyncItem(self, device_id, kind, item_id, name, cover_art):
        device = self._device(device_id)
        if device and self._device_store:
            try:
                picked = self._device_store.toggle_item(device, Pin(kind, item_id, name, cover_art))
                log.info('%s %s "%s" for %s', "Picked" if picked else "Unpicked", kind, name, device.name)
            except (OSError, ValueError) as e:
                self.errorOccurred.emit(f"Could not save sync settings: {e}")
            self.deviceSettingsChanged.emit()

    @Slot(str, str)
    def setDeviceFormat(self, device_id, fmt):
        device = self._device(device_id)
        if device and self._device_store:
            try:
                self._device_store.set_format(device, fmt)
                log.info("Format of %s: %s", device.name, fmt)
            except (OSError, ValueError) as e:
                self.errorOccurred.emit(f"Could not save sync settings: {e}")
            self.deviceSettingsChanged.emit()

    @Slot(str, str)
    def setDeviceContent(self, device_id, content):
        """"picked", or "library:<id>" to sync a whole library ("library:" = all)."""
        device = self._device(device_id)
        if device and self._device_store:
            library = content.removeprefix("library:") if content.startswith("library:") else None
            try:
                self._device_store.set_library(device, library)
                log.info("Content of %s: %s", device.name, content)
            except OSError as e:
                self.errorOccurred.emit(f"Could not save sync settings: {e}")
            self.deviceSettingsChanged.emit()

    @Slot(str, int)
    def setDeviceParallel(self, device_id, parallel):
        device = self._device(device_id)
        if device and self._device_store:
            try:
                self._device_store.set_parallel(device, parallel)
                log.info("Parallel downloads for %s: %s", device.name, parallel)
            except OSError as e:
                self.errorOccurred.emit(f"Could not save sync settings: {e}")
            self.deviceSettingsChanged.emit()

    @Slot(str)
    def planSync(self, device_id):
        """Compute what a sync would do; answered with syncPlanReady."""
        device, client = self._device(device_id), self._client
        if not device or not client or not self._device_store:
            return
        settings = self._device_store.settings(device)

        def summary(plan):
            parts = []
            if plan.add:
                parts.append(f"copy {len(plan.add)} song(s)")
            if plan.remove or plan.stray:
                parts.append(f"remove {len(plan.remove) + plan.stray} song(s)")
            if plan.covers:
                parts.append(f"add covers to {len(plan.covers)} song(s)")
            if plan.repair:
                parts.append("repair the music database")
            self.syncPlanReady.emit(device_id, ", ".join(parts).capitalize())

        self._run(lambda: make_plan(device, client, settings), summary)

    @Slot(str)
    def syncDevice(self, device_id):
        device, client = self._device(device_id), self._client
        if not device or not client or not self._device_store or self.syncing:
            return
        settings = self._device_store.settings(device)
        log.info("Syncing %s (%s)", device.name, device.mount)
        self._sync_cancel = cancel = threading.Event()
        self._sync_device_id, self._sync_progress, self._sync_text = device_id, 0.0, "Preparing…"
        self.syncChanged.emit()

        def work():  # worker thread
            try:
                result = sync_device(device, client, settings,
                                     lambda done, total, text: self._syncProgress.emit(done, total, text),
                                     cancel)
            except Exception as e:  # noqa: BLE001 - device unplugged, full, libgpod error...
                result = str(e)
            self._syncDone.emit(result)

        self._sync_thread = threading.Thread(target=work, daemon=True)
        self._sync_thread.start()

    @Slot()
    def cancelSync(self):
        if self.syncing:
            log.info("Cancelling the sync")
        self._sync_cancel.set()

    def shutdown(self, timeout: float = 10) -> None:
        """Cancel a running sync and wait for it to save the device state."""
        self._device_timer.stop()
        self._sync_cancel.set()
        if self._sync_thread:
            self._sync_thread.join(timeout)

    def _on_sync_progress(self, done, total, text):
        self._sync_progress = done / total if total else 1.0
        self._sync_text = text
        self.syncChanged.emit()

    def _on_sync_done(self, result):
        self._sync_thread = None
        self._sync_device_id, self._sync_progress, self._sync_text = "", 0.0, ""
        self.syncChanged.emit()
        if isinstance(result, Result):
            message = f"{'Sync cancelled' if result.cancelled else 'Sync done'}: " \
                      f"{result.added} copied, {result.removed} removed"
            if result.covers:
                message += f", {result.covers} cover(s) added"
            if result.failed:
                message += f", {len(result.failed)} failed ({result.failed[0]})"
        else:
            message = f"Sync failed: {result}"
        log.info("%s", message)
        self.syncFinished.emit(message)

    @Property(bool, notify=syncChanged)
    def syncing(self):
        return self._sync_thread is not None

    @Property(str, notify=syncChanged)
    def syncDeviceId(self):
        return self._sync_device_id

    @Property(float, notify=syncChanged)
    def syncProgress(self):
        return self._sync_progress

    @Property(str, notify=syncChanged)
    def syncText(self):
        return self._sync_text

    # -- slots -----------------------------------------------------------------

    @Slot(str, str, str)
    def login(self, url, username, password):
        client = SubsonicClient(url.strip(), username.strip(), password)

        def connect():  # runs on a worker thread: network + wallet access
            client.ping()
            save_config(Config(client.url, client.username, password))

        def connected(_):
            log.info("Logged in as %s on %s", client.username, client.url)
            self._client = client
            self._load_pins()
            self.configuredChanged.emit()
            self.refresh()

        self._generation += 1
        self._run(connect, connected)

    @Slot()
    def logout(self):
        log.info("Logged out")
        self._player.stop()
        self._sync_cancel.set()
        self._device_store = None
        self.deviceSettingsChanged.emit()
        self._run(clear_config, lambda _: None)
        self._client = None
        self._generation += 1
        self._libraries, self._library_id = [], ""
        for model in (self._artists, self._albums, self._songs, self._playlists, self._own_playlists,
                      self._detail_albums, self._detail_songs, self._liked_artists, self._liked_albums,
                      self._liked_songs):
            model.set_items([])
        self._liked, self._like_pending, self._detail_playlist_id = set(), 0, ""
        self.likedChanged.emit()
        self._pin_store = None  # pins stay on disk for the next login
        self._pins.set_items([])
        self.pinsChanged.emit()
        self.librariesChanged.emit()
        self.libraryIdChanged.emit()
        self.configuredChanged.emit()

    @Slot(str)
    def setLibrary(self, library_id):
        if library_id != self._library_id:
            name = next((lib["name"] for lib in self._libraries if lib["id"] == library_id), "all libraries")
            log.info("Library: %s", name)
            self._library_id = library_id
            self.libraryIdChanged.emit()
            self.refresh()

    @Slot()
    def refresh(self):
        if not self._client:
            return
        c, lib = self._client, self._lib
        log.info("Loading the library from %s", c.url)
        self._generation += 1
        self._like_pending = 0  # their results are dropped with the generation
        for model in (self._artists, self._albums, self._songs, self._playlists, self._own_playlists,
                      self._liked_artists, self._liked_albums, self._liked_songs):
            model.set_items([])

        def set_libraries(libs):
            self._libraries = [{"id": l.id, "name": l.name} for l in libs]
            self.librariesChanged.emit()
            self.deviceSettingsChanged.emit()  # deviceInfo lists the libraries

        self._run(c.libraries, set_libraries)
        self._run(lambda: c.artists(lib), self._artists.set_items)
        self._run(lambda: c.albums(lib), self._albums.append_items, stream=True)
        self._run(lambda: c.songs(lib), self._songs.append_items, stream=True)
        self._run(c.playlists, self._set_playlists)
        self._run(lambda: c.starred(lib), self._set_starred)

    def _set_playlists(self, playlists: list[Playlist]) -> None:
        self._playlists.set_items(playlists)
        self._own_playlists.set_items([p for p in playlists if p.owner == self._client.username])
        self.playlistsChanged.emit()

    @Slot(str)
    def loadArtistAlbums(self, artist_id):
        self._detail_albums.set_items([])
        self._run(lambda: self._client.artist_albums(artist_id), self._detail_albums.set_items)

    @Slot(str)
    def loadAlbumSongs(self, album_id):
        self._detail_playlist_id = ""
        self._detail_songs.set_items([])
        self._run(lambda: self._client.album_songs(album_id), self._detail_songs.set_items)

    @Slot(str)
    def loadPlaylistSongs(self, playlist_id):
        self._detail_playlist_id = playlist_id
        self._detail_songs.set_items([])
        self._run(lambda: self._client.playlist_songs(playlist_id), self._detail_songs.set_items)

    @Slot(str, str)
    def playItem(self, kind, item_id):
        """Replace the play queue with the songs of an artist, album or playlist."""
        if not self._client:
            return
        client, pick = self._client, Pin(kind, item_id, "", "")
        log.info("Play %s", self._describe(kind, item_id))
        self._run(lambda: expand([pick], client)[0], self._player.play_songs)

    # -- liked items -------------------------------------------------------------------

    def _set_starred(self, starred: Starred) -> None:
        if self._like_pending:  # a newer state is on its way (see toggleLike)
            return
        self._liked_artists.set_items(starred.artists)
        self._liked_albums.set_items(starred.albums)
        self._liked_songs.set_items(starred.songs)
        self._liked = ({f"artist:{a.id}" for a in starred.artists} | {f"album:{a.id}" for a in starred.albums}
                       | {f"song:{s.id}" for s in starred.songs})
        self.likedChanged.emit()

    @Slot(str, str)
    def toggleLike(self, kind, item_id):
        """Like or unlike a song, album or artist.

        The heart changes at once; the liked lists are reloaded once no request is left in
        flight (an earlier reload could otherwise land last and miss a later change).
        """
        if not self._client or kind not in ("song", "album", "artist"):
            return
        client, key = self._client, f"{kind}:{item_id}"
        on = key not in self._liked
        what = self._describe(kind, item_id)
        self._liked ^= {key}
        self.likedChanged.emit()
        self._like_pending += 1

        def done(_):
            log.info("%s %s", "Liked" if on else "Unliked", what)
            finished()

        def finished():
            self._like_pending -= 1
            if not self._like_pending:
                lib = self._lib
                self._run(lambda: client.starred(lib), self._set_starred)

        def failed(message):
            self._liked ^= {key}
            self.likedChanged.emit()
            self.errorOccurred.emit(f"Could not {'like' if on else 'unlike'} {what}: {message}")
            finished()

        self._run(lambda: client.star(kind, item_id, on), done, on_error=failed)

    # -- playlist edits ------------------------------------------------------------------

    def _song_ids(self, client: SubsonicClient, kind: str, item_id: str) -> list[str]:
        """Songs of a song, album, artist or playlist (blocking: runs on a worker thread)."""
        if kind == "song":
            return [item_id]
        return [s.id for s in expand([Pin(kind, item_id, "", "")], client)[0]]

    def _playlist_edited(self, playlist_id: str, message: str) -> None:
        """Reload the playlists (counts changed) and the edited one if it's shown."""
        self.notification.emit(message)
        self._run(self._client.playlists, self._set_playlists)
        if self._detail_playlist_id == playlist_id:
            self.loadPlaylistSongs(playlist_id)

    @Slot(str, str, str)
    def addToPlaylist(self, playlist_id, kind, item_id):
        """Add a song, or the songs of an album, artist or playlist (those already there are skipped)."""
        if not self._client:
            return
        client = self._client
        name = next((p.name for p in self._playlists.items() if p.id == playlist_id), "the playlist")
        what = self._describe(kind, item_id)

        def added(count):
            songs = "1 song" if count == 1 else f"{count} songs"
            text = f"{songs} added to {name}" if count else f"Already in {name}"
            log.info('Added %s of %s to playlist "%s"', songs, what, name)
            self._playlist_edited(playlist_id, text)

        self._run(lambda: client.add_to_playlist(playlist_id, self._song_ids(client, kind, item_id)), added)

    @Slot(str, str, str)
    def addToNewPlaylist(self, name, kind, item_id):
        """Create a playlist holding a song, or the songs of an album, artist or playlist."""
        name = name.strip()
        if not self._client or not name:
            return
        client, what = self._client, self._describe(kind, item_id)

        def created(playlist_id):
            log.info('Created playlist "%s" (%s) with %s', name, playlist_id, what)
            self._playlist_edited(playlist_id, f"Playlist {name} created")

        self._run(lambda: client.create_playlist(name, self._song_ids(client, kind, item_id)), created)

    @Slot(str, int, str)
    def removeFromPlaylist(self, playlist_id, index, song_id):
        """Remove the playlist's entry at `index` (`song_id`, checked on the server side)."""
        if not self._client:
            return
        client = self._client
        what, playlist = self._describe("song", song_id), self._describe("playlist", playlist_id)

        def removed(_):
            log.info("Removed %s (position %s) from %s", what, index, playlist)
            self._playlist_edited(playlist_id, "Removed from the playlist")

        self._run(lambda: client.remove_from_playlist(playlist_id, index, song_id), removed)

    @Slot(str)
    def deletePlaylist(self, playlist_id):
        """Delete a playlist on the server; unpin it and unpick it on every device."""
        if not self._client:
            return
        client = self._client
        name = next((p.name for p in self._playlists.items() if p.id == playlist_id), playlist_id)

        def deleted(_):
            log.info('Deleted playlist "%s" (%s)', name, playlist_id)
            try:
                if self._pin_store and self._pin_store.remove("playlist", playlist_id):
                    self._pins.set_items(self._pin_store.pins)
                    self.pinsChanged.emit()
                if self._device_store and (count := self._device_store.forget_item("playlist", playlist_id)):
                    log.info("Unpicked it on %s device(s)", count)
                    self.deviceSettingsChanged.emit()
            except OSError as e:
                self.errorOccurred.emit(f"Could not save settings: {e}")
            if self._detail_playlist_id == playlist_id:
                self._detail_playlist_id = ""
                self._detail_songs.set_items([])
            self.playlistDeleted.emit(playlist_id)
            self.notification.emit(f"Playlist {name} deleted")
            self._run(client.playlists, self._set_playlists)

        self._run(lambda: client.delete_playlist(playlist_id), deleted)

    @Slot(str, str, str, str)
    def togglePin(self, kind, item_id, name, cover_art):
        if not self._pin_store:
            return
        try:
            pinned = self._pin_store.toggle(Pin(kind, item_id, name, cover_art))
            log.info('%s %s "%s"', "Pinned" if pinned else "Unpinned", kind, name)
        except (OSError, ValueError) as e:
            self.errorOccurred.emit(f"Could not save pins: {e}")
        self._pins.set_items(self._pin_store.pins)
        self.pinsChanged.emit()

    @Slot(str, result=str)
    def coverUrl(self, cover_id):
        return self._client.cover_art_url(cover_id) if self._client else ""

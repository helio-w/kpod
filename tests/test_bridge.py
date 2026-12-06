"""Backend (QML bridge): login, loading, libraries, pins, logout."""

import shutil
from pathlib import Path

import pytest

pytest.importorskip("PySide6.QtCore")

from fake_server import PASSWORD, USER  # noqa: E402
from kpod.backend import Config, Pin, load_config, save_config  # noqa: E402
from kpod.ui.bridge import Backend  # noqa: E402


@pytest.fixture(autouse=True)
def no_real_devices(monkeypatch):
    monkeypatch.setattr("kpod.ui.bridge.find_devices", lambda: [])


@pytest.fixture
def make_backend(qapp, wait):
    created = []

    def make():
        backend = Backend()
        created.append(backend)
        return backend

    yield make
    for backend in created:  # let workers finish before the objects go away
        wait(lambda: not backend.busy)
        backend.player.stop()


def loaded(backend) -> bool:
    return not backend.busy and backend.songs.count > 0


def test_starts_logged_out(make_backend):
    backend = make_backend()
    assert not backend.configured and backend.libraries == []


def test_login_loads_everything(make_backend, server, wait):
    backend = make_backend()
    errors = []
    backend.errorOccurred.connect(errors.append)
    backend.login(server.url + "/", f" {USER} ", PASSWORD)
    wait(lambda: backend.configured)
    wait(lambda: loaded(backend))
    assert errors == []
    assert load_config() == Config(server.url, USER, PASSWORD)
    assert [lib["name"] for lib in backend.libraries] == ["Main", "Podcasts"]
    assert (backend.artists.count, backend.albums.count, backend.playlists.count) == (2, 2, 1)
    assert backend.songs.count == 1203  # streamed in pages
    assert backend.coverUrl("al1").startswith(server.url) and backend.coverUrl("") == ""


def test_login_failure(make_backend, server, wait):
    backend = make_backend()
    errors = []
    backend.errorOccurred.connect(errors.append)
    backend.login(server.url, USER, "wrong")
    wait(lambda: errors)
    assert "Wrong username or password" in errors[0]
    assert not backend.configured and load_config() is None


def test_restores_session_and_switches_library(make_backend, server, wait):
    save_config(Config(server.url, USER, PASSWORD))
    backend = make_backend()
    assert backend.configured
    wait(lambda: loaded(backend))
    backend.setLibrary("2")
    assert backend.libraryId == "2"
    wait(lambda: loaded(backend))
    assert backend.songs.count == 3 and [a.id for a in backend.artists.items()] == ["ar2"]
    assert server.calls("search3")[-1]["musicFolderId"] == "2"


def test_stale_results_are_dropped(make_backend, server, wait):
    save_config(Config(server.url, USER, PASSWORD))
    backend = make_backend()
    backend.setLibrary("2")  # before the "all libraries" load has delivered anything
    wait(lambda: loaded(backend))
    assert backend.songs.count == 3


def test_details(make_backend, server, wait):
    save_config(Config(server.url, USER, PASSWORD))
    backend = make_backend()
    backend.loadArtistAlbums("ar2")
    wait(lambda: backend.detailAlbums.count == 1)
    backend.loadAlbumSongs("al2")
    wait(lambda: backend.detailSongs.count == 3)
    backend.loadPlaylistSongs("p1")
    wait(lambda: not backend.busy)
    assert [s.id for s in backend.detailSongs.items()] == ["s2-0", "s2-1", "s2-2"]


def test_pins_survive_logout(make_backend, server, wait):
    save_config(Config(server.url, USER, PASSWORD))
    backend = make_backend()
    backend.togglePin("album", "al1", "Album 1", "al1")
    assert backend.pinnedKeys == ["album:al1"] and backend.pins.count == 1

    backend.logout()
    wait(lambda: not backend.busy)
    assert not backend.configured and backend.pinnedKeys == [] and backend.songs.count == 0
    assert load_config() is None

    backend.login(server.url, USER, PASSWORD)
    wait(lambda: backend.configured)
    assert backend.pinnedKeys == ["album:al1"]


def test_bad_pin_reports_an_error(make_backend, server):
    save_config(Config(server.url, USER, PASSWORD))
    backend = make_backend()
    errors = []
    backend.errorOccurred.connect(errors.append)
    backend.togglePin("song", "s1", "Song", "")
    assert errors and backend.pinnedKeys == []


# -- liked items & playlist edits ------------------------------------------------------


@pytest.fixture
def logged_in(make_backend, server, wait):
    save_config(Config(server.url, USER, PASSWORD))
    backend = make_backend()
    wait(lambda: loaded(backend))
    return backend


def test_like_and_unlike(logged_in, server, wait):
    backend = logged_in
    server.starred["album"].add("al1")
    backend.refresh()
    wait(lambda: backend.likedAlbums.count == 1)
    assert backend.likedKeys == {"album:al1": True}

    backend.toggleLike("song", "s2-1")
    backend.toggleLike("artist", "ar2")
    backend.toggleLike("album", "al1")
    assert set(backend.likedKeys) == {"song:s2-1", "artist:ar2"}  # at once, before the server answers
    wait(lambda: not backend.busy)
    assert server.starred == {"song": {"s2-1"}, "artist": {"ar2"}, "album": set()}
    assert [s.id for s in backend.likedSongs.items()] == ["s2-1"]
    assert [a.id for a in backend.likedArtists.items()] == ["ar2"] and backend.likedAlbums.count == 0


def test_failed_like_is_undone(logged_in, server, wait):
    backend = logged_in
    errors = []
    backend.errorOccurred.connect(errors.append)
    server.failing.add("star")
    backend.toggleLike("song", "s2-1")
    assert backend.likedKeys == {"song:s2-1": True}
    wait(lambda: errors)
    assert "star failed" in errors[0] and backend.likedKeys == {}


def test_liked_items_are_per_library_and_cleared_at_logout(logged_in, server, wait):
    backend = logged_in
    server.starred["song"] |= {"s1-0", "s2-0"}
    backend.setLibrary("2")
    wait(lambda: loaded(backend) and backend.likedSongs.count)
    assert [s.id for s in backend.likedSongs.items()] == ["s2-0"]
    backend.logout()
    assert backend.likedKeys == {} and backend.likedSongs.count == 0


def test_own_playlists(logged_in, server, wait):
    backend = logged_in
    server.playlists["p9"] = {"name": "Theirs", "owner": "someone", "songs": []}
    backend.refresh()
    wait(lambda: loaded(backend) and backend.playlists.count == 2)
    assert [p.id for p in backend.ownPlaylists.items()] == ["p1"]
    assert backend.ownPlaylistIds == ["p1"]


def test_add_to_playlists(logged_in, server, wait):
    backend = logged_in
    messages = []
    backend.notification.connect(messages.append)
    backend.loadPlaylistSongs("p1")
    backend.addToPlaylist("p1", "song", "s1-5")
    wait(lambda: backend.detailSongs.count == 4)  # the shown playlist is reloaded
    assert server.playlists["p1"]["songs"][-1] == "s1-5" and messages == ["1 song added to Faves"]
    wait(lambda: backend.playlists.items()[0].song_count == 4)

    backend.addToPlaylist("p1", "album", "al2")  # all already there
    wait(lambda: len(messages) == 2)
    assert messages[1] == "Already in Faves" and len(server.playlists["p1"]["songs"]) == 4

    backend.addToNewPlaylist(" Mix ", "artist", "ar2")
    wait(lambda: backend.playlists.count == 2)
    assert server.playlists["p2"] == {"name": "Mix", "owner": USER, "songs": ["s2-0", "s2-1", "s2-2"]}
    assert messages[2] == "Playlist Mix created" and backend.ownPlaylists.count == 2


def test_remove_from_playlist(logged_in, server, wait):
    backend = logged_in
    backend.loadPlaylistSongs("p1")
    wait(lambda: backend.detailSongs.count == 3)
    backend.removeFromPlaylist("p1", 1, "s2-1")
    wait(lambda: backend.detailSongs.count == 2)
    assert server.playlists["p1"]["songs"] == ["s2-0", "s2-2"]


def test_delete_playlist(stick, logged_in, server, wait):  # stick first: plugged at start
    from kpod.backend import DeviceStore

    backend = logged_in
    backend.togglePin("playlist", "p1", "Faves", "")
    backend.toggleSyncItem("stick-uuid", "playlist", "p1", "Faves", "")
    backend.toggleSyncItem("stick-uuid", "album", "al1", "Album 1", "al1")
    unplugged = type(stick)("old-uuid", "Old", "/nowhere", "usb")  # picked it, not plugged in now
    DeviceStore(f"{USER}@{server.url}").toggle_item(unplugged, Pin("playlist", "p1", "Faves", ""))
    backend._load_pins()  # the stores as the app would read them
    backend.loadPlaylistSongs("p1")
    wait(lambda: backend.detailSongs.count == 3)
    deleted = []
    backend.playlistDeleted.connect(deleted.append)

    backend.deletePlaylist("p1")
    wait(lambda: deleted == ["p1"] and not backend.busy)
    assert server.playlists == {} and backend.playlists.count == 0 and backend.ownPlaylistIds == []
    assert backend.pinnedKeys == [] and backend.detailSongs.count == 0
    assert backend.syncKeys == {"stick-uuid": ["album:al1"]}
    assert DeviceStore(f"{USER}@{server.url}").settings(unplugged).items == []


def test_actions_are_logged(logged_in, server, wait, caplog):
    backend = logged_in
    caplog.set_level("INFO", logger="kpod")
    backend.toggleLike("album", "al2")
    backend.addToPlaylist("p1", "song", "s1-3")
    wait(lambda: not backend.busy and len(server.playlists["p1"]["songs"]) == 4)
    server.failing.add("star")
    backend.toggleLike("song", "s1-3")
    wait(lambda: not backend.busy and backend.likedKeys == {"album:al2": True})
    lines = [r.getMessage() for r in caplog.records if r.name.startswith("kpod")]
    assert 'Liked album "Album 2"' in lines
    assert 'Added 1 song of song "Song 3" to playlist "Faves"' in lines
    assert any(line.startswith('Could not like song "Song 3"') for line in lines)


# -- devices & sync --------------------------------------------------------------------


@pytest.fixture
def stick(tmp_path, monkeypatch):
    """A fake plugged USB drive; the real /run/media is never scanned."""
    from kpod.backend import Device

    (tmp_path / "stick").mkdir()
    device = Device("stick-uuid", "Stick", str(tmp_path / "stick"), "usb")
    monkeypatch.setattr("kpod.ui.bridge.find_devices", lambda: [device])
    return device


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_sync_a_device(make_backend, server, stick, wait):
    save_config(Config(server.url, USER, PASSWORD))
    backend = make_backend()
    assert backend.devices.count == 1
    info = backend.deviceInfo("stick-uuid")
    assert (info["name"], info["format"], info["items"]) == ("Stick", "original", [])
    assert [f["id"] for f in info["formats"]] == ["original", "alac", "aac256", "mp3_320"]

    backend.toggleSyncItem("stick-uuid", "album", "al2", "Album 2", "al2")
    backend.setDeviceFormat("stick-uuid", "mp3_320")
    assert backend.syncKeys == {"stick-uuid": ["album:al2"]}
    assert backend.deviceInfo("stick-uuid")["format"] == "mp3_320"

    plans, finished = [], []
    backend.syncPlanReady.connect(lambda device_id, summary: plans.append(summary))
    backend.syncFinished.connect(finished.append)
    backend.planSync("stick-uuid")
    wait(lambda: plans)
    assert plans == ["Copy 3 song(s)"]

    backend.syncDevice("stick-uuid")
    assert backend.syncing and backend.syncDeviceId == "stick-uuid"
    wait(lambda: finished, timeout=20)
    assert finished == ["Sync done: 3 copied, 0 removed"] and not backend.syncing
    assert len(list(Path(stick.mount, "Music").rglob("*.*"))) == 3

    backend.planSync("stick-uuid")
    wait(lambda: len(plans) == 2)
    assert plans[1] == ""  # up to date

    backend.setDeviceContent("stick-uuid", "library:2")
    backend.setDeviceParallel("stick-uuid", 2)
    info = backend.deviceInfo("stick-uuid")
    assert (info["content"], info["parallel"]) == ("library:2", 2)
    assert [c["id"] for c in info["contents"]] == ["picked", "library:", "library:1", "library:2"]
    backend.planSync("stick-uuid")
    wait(lambda: len(plans) == 3)
    assert plans[2] == ""  # library 2 = Album 2: already there
    backend.setDeviceContent("stick-uuid", "picked")
    assert backend.deviceInfo("stick-uuid")["content"] == "picked"


def test_device_settings_need_login(make_backend, stick):
    backend = make_backend()
    assert backend.deviceInfo("stick-uuid") == {} and backend.syncKeys == {}
    backend.syncDevice("stick-uuid")
    assert not backend.syncing


def test_play_item(make_backend, server, wait):
    save_config(Config(server.url, USER, PASSWORD))
    backend = make_backend()
    backend.player.volume = 0.0
    for kind, item_id in [("album", "al2"), ("artist", "ar2"), ("playlist", "p1")]:
        backend.player.stop()
        backend.playItem(kind, item_id)
        wait(lambda: backend.player.queue.count == 3)
        assert backend.player.currentId == "s2-0" and backend.player.queueIndex == 0

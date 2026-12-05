"""Backend (QML bridge): login, loading, libraries, pins, logout."""

import pytest

pytest.importorskip("PySide6.QtCore")

from fake_server import PASSWORD, USER  # noqa: E402
from kpod.backend import Config, load_config, save_config  # noqa: E402
from kpod.ui.bridge import Backend  # noqa: E402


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

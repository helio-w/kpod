"""Shared fixtures: isolated XDG dirs and keyring, fake server, Qt application."""

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import keyring  # noqa: E402
import pytest  # noqa: E402
from keyring.backend import KeyringBackend  # noqa: E402

from fake_server import PASSWORD, USER, FakeSubsonic  # noqa: E402


class MemoryKeyring(KeyringBackend):
    priority = 1

    def __init__(self):
        super().__init__()
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service, username):
        return self.store.get((service, username))

    def set_password(self, service, username, password):
        self.store[(service, username)] = password

    def delete_password(self, service, username):
        self.store.pop((service, username))


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Never touch the user's config, cache or wallet."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    previous = keyring.get_keyring()
    keyring.set_keyring(MemoryKeyring())
    yield
    keyring.set_keyring(previous)


@pytest.fixture(autouse=True)
def no_sleep_inhibition(monkeypatch):
    """Never keep the user's computer awake: inhibitions go to a bus name nobody owns."""
    try:
        import kpod.ui.inhibit
    except ImportError:  # no PySide6: backend tests only
        return
    monkeypatch.setattr(kpod.ui.inhibit, "SERVICE", "org.kpod.Test.NoPowerManagement")


@pytest.fixture
def wallet() -> MemoryKeyring:
    return keyring.get_keyring()


@pytest.fixture
def server():
    fake = FakeSubsonic().start()
    yield fake
    fake.stop()


@pytest.fixture
def client(server):
    from kpod.backend import SubsonicClient

    return SubsonicClient(server.url, USER, PASSWORD, timeout=5)


@pytest.fixture(scope="session")
def qapp():
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def wait(qapp):
    """wait(predicate, timeout=5): process Qt events until predicate() is true."""

    def wait_until(predicate, timeout: float = 5.0):
        deadline = time.monotonic() + timeout
        while not predicate():
            if time.monotonic() > deadline:
                raise AssertionError("timed out waiting for condition")
            qapp.processEvents()
            time.sleep(0.01)

    return wait_until

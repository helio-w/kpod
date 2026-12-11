"""SleepInhibitor against a fake power manager registered on the session bus."""

import os
import time

import pytest

pytest.importorskip("PySide6.QtDBus")

from PySide6.QtCore import ClassInfo, QObject, Slot  # noqa: E402
from PySide6.QtDBus import QDBusConnection  # noqa: E402

from kpod.ui import inhibit  # noqa: E402
from kpod.ui.inhibit import SleepInhibitor  # noqa: E402


@ClassInfo({"D-Bus Interface": inhibit.INTERFACE})
class FakePowerManagement(QObject):
    def __init__(self):
        super().__init__()
        self.calls: list[tuple[str, str]] = []

    @Slot(str, str, result=int)
    def Inhibit(self, app, reason):
        self.calls.append((app, reason))
        return len(self.calls)


@pytest.fixture(autouse=True)
def short_delay(monkeypatch):
    monkeypatch.setattr(inhibit, "RELEASE_DELAY", 50)


@pytest.fixture
def power(qapp, monkeypatch):
    bus = QDBusConnection.sessionBus()
    if not bus.isConnected():
        pytest.skip("no session bus")
    service = f"org.kpod.Test.Power{os.getpid()}"
    fake = FakePowerManagement()
    assert bus.registerService(service)
    assert bus.registerObject(inhibit.PATH, fake, QDBusConnection.RegisterOption.ExportAllSlots)
    monkeypatch.setattr(inhibit, "SERVICE", service)
    yield fake
    bus.unregisterObject(inhibit.PATH)
    bus.unregisterService(service)


def test_inhibits_once_and_releases_by_closing_its_connection(power, wait):
    inhibitor = SleepInhibitor()
    inhibitor.set_active(True)
    inhibitor.set_active(True)  # already asking: no second inhibition
    wait(lambda: inhibitor.held)
    inhibitor.set_active(True)
    assert power.calls == [("Kpod", "Playing music")]
    name = inhibitor._held
    assert QDBusConnection(name).isConnected()

    inhibitor.set_active(False)
    assert inhibitor.held  # not yet: see test_kept_through_a_song_change
    wait(lambda: not inhibitor.held)
    assert not QDBusConnection(name).isConnected()


def test_kept_through_a_song_change(power, wait, qapp):
    inhibitor = SleepInhibitor()
    inhibitor.set_active(True)
    wait(lambda: inhibitor.held)
    name = inhibitor._held
    inhibitor.set_active(False)  # the player stops for a moment between songs
    inhibitor.set_active(True)
    for _ in range(10):  # longer than RELEASE_DELAY
        qapp.processEvents()
        time.sleep(0.01)
    assert inhibitor._held == name and len(power.calls) == 1
    inhibitor.release()
    assert not inhibitor.held and not QDBusConnection(name).isConnected()


def test_released_before_the_answer(power, wait, qapp):
    inhibitor = SleepInhibitor()
    inhibitor.set_active(True)
    inhibitor.set_active(False)  # paused right away
    wait(lambda: power.calls and not inhibitor._asking)
    wait(lambda: not inhibitor.held)

    inhibitor.set_active(True)
    inhibitor.release()  # at exit, answer still in flight
    for _ in range(20):
        qapp.processEvents()
    assert not inhibitor.held and not inhibitor._asking


def test_no_power_manager(qapp, wait):
    inhibitor = SleepInhibitor()  # SERVICE points to a name nobody owns (conftest)
    inhibitor.set_active(True)
    wait(lambda: not inhibitor._asking)
    assert not inhibitor.held


def test_player_keeps_the_computer_awake_while_playing(power, server, wait):
    pytest.importorskip("PySide6.QtMultimedia")
    from fake_server import PASSWORD, USER
    from kpod.backend import Song, SubsonicClient
    from kpod.ui.player import Player

    client = SubsonicClient(server.url, USER, PASSWORD)
    player = Player(lambda: client)
    player.play_songs([Song("s1", "Song 1", "Artist", "Album", 1, 1, "al1", "wav", 128, 8000, 16)])
    wait(lambda: player.playing and player._inhibitor.held)
    player.pause()
    wait(lambda: not player.playing)
    wait(lambda: not player._inhibitor.held)
    player.shutdown()  # waits for the last playback reports, before the server goes

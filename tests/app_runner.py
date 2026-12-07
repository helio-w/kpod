"""Runs the real kpod.ui.app.main() for test_app.py (in a subprocess).

Uses an in-memory keyring holding KPOD_TEST_PASSWORD, drives the UI with QML
expressions, then closes the window like a user would.
"""

import os
import sys

import keyring
from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlEngine, QQmlExpression
from PySide6.QtWidgets import QApplication

sys.path.insert(0, os.path.dirname(__file__))
from conftest import MemoryKeyring  # noqa: E402

import kpod.ui.app as app  # noqa: E402
import kpod.ui.bridge  # noqa: E402
import kpod.ui.inhibit  # noqa: E402
from kpod.backend import Device  # noqa: E402
from kpod.ui.cast import CastDevice  # noqa: E402

# A fake USB drive instead of the real /run/media.
DEVICE = Device("test-device", "Test Stick", os.environ["KPOD_TEST_DEVICE"], "usb")
kpod.ui.bridge.find_devices = lambda: [DEVICE]
kpod.ui.inhibit.SERVICE = "org.kpod.Test.NoPowerManagement"  # never keep the computer awake


class NoNetworkCastDevices(app.CastDevices):
    """A listed Cast device, without mDNS on the real network (and nothing to connect to)."""

    def start(self):
        self.model.set_items([CastDevice("fake-cast", "Fake Speaker", "Fake")])

    def stop(self):
        pass


app.CastDevices = NoNetworkCastDevices
app.cast_available = lambda: True

wallet = MemoryKeyring()
wallet.set_password("kpod", os.environ["KPOD_TEST_ACCOUNT"], os.environ["KPOD_TEST_PASSWORD"])
keyring.set_keyring(wallet)

STEPS = [
    "root.showSection(songsPage)",
    "pageStack.items[0].flickable.itemAtIndex(0).clicked()",  # plays the first song
    "root.openSongMenu(pageStack.items[0].filterModel, 1, pageStack.items[0], 10, 10)",
    "songMenu.close()",
    "playerBar.queuePopup.open()",
    "backend.player.shuffle = true",
    "playerBar.queuePopup.close()",
    "playerBar.outputMenu.popup(playerBar, 0, 0)",
    "playerBar.outputMenu.close()",
    "root.showSection(albumsPage)",
    "pageStack.items[0].flickable.itemAtIndex(0).clicked()",  # album detail pane
    "root.openPinMenu('album', 'al2', 'Album 2', 'al2', pageStack.items[0], 10, 10)",
    "pinMenu.close()",
    "backend.playItem('album', 'al2')",
    "playerBar.queuePopup.open()",
    "playerBar.queuePopup.close()",
    "backend.toggleSyncItem('test-device', 'album', 'al2', 'Album 2', 'al2')",
    "root.openDevice('test-device')",
    "backend.planSync('test-device')",  # opens the confirmation dialog
    "pageStack.items[0].children.find(c => c.title === 'Sync Test Stick?')?.close()",
    "backend.syncDevice('test-device')",
    "backend.toggleLike('song', 's1-1')",
    "backend.toggleLike('album', 'al2')",
    "root.showSection(likedSongsPage)",
    "root.openSongMenu(pageStack.items[0].filterModel, 0, pageStack.items[0], 10, 10, '')",
    "songMenu.close()",
    "root.showSection(likedAlbumsPage)",
    "root.showSection(likedArtistsPage)",
    "root.newPlaylist('album', 'al2')",
    "newPlaylistDialog.close()",
    "backend.addToPlaylist('p1', 'song', 's1-1')",
    "root.openPin('playlist', 'p1', 'Faves', '')",
    "root.openSongMenu(pageStack.items[0].filterModel, 0, pageStack.items[0], 10, 10, 'p1')",
    "songMenu.close()",
    "root.openPinMenu('playlist', 'p1', 'Faves', '', pageStack.items[0], 10, 10)",
    "pinMenu.close()",
    "root.deletePlaylist('p1', 'Faves')",
    "deletePlaylistDialog.close()",
    "backend.deletePlaylist('p1')",  # closes the open playlist
    "root.showSection(artistsPage)",
]
exec_ = QApplication.exec


def run(self):
    window = QGuiApplication.topLevelWindows()[0]
    context = QQmlEngine.contextForObject(window)

    def step(code):
        expr = QQmlExpression(context, window, code)
        expr.evaluate()
        if expr.hasError():
            print(f"STEP FAILED {code}: {expr.error().toString()}", file=sys.stderr)

    def evaluate(code):
        return QQmlExpression(context, window, code).evaluate()[0]

    # Steps start once the library is loaded (fixed delays failed on a busy machine), then run
    # 400 ms apart; the window closes once the sync is done (or after 20 s).
    def start(tries=[0]):
        tries[0] += 1
        if not evaluate("backend.configured && !backend.busy") and tries[0] < 150:
            QTimer.singleShot(100, start)
            return
        for i, code in enumerate(STEPS):
            QTimer.singleShot(400 * (i + 1), lambda c=code: step(c))
        QTimer.singleShot(400 * len(STEPS) + 900, close_when_done)

    def close_when_done(tries=[0]):
        tries[0] += 1
        if backend_syncing() and tries[0] < 100:
            QTimer.singleShot(200, close_when_done)
        else:
            window.close()

    def backend_syncing():
        return evaluate("backend.syncing")

    QTimer.singleShot(500, start)
    return exec_()


QApplication.exec = run
raise SystemExit(app.main())

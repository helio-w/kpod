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

wallet = MemoryKeyring()
wallet.set_password("kpod", os.environ["KPOD_TEST_ACCOUNT"], os.environ["KPOD_TEST_PASSWORD"])
keyring.set_keyring(wallet)

STEPS = [
    "root.showSection(songsPage)",
    "pageStack.items[0].flickable.itemAtIndex(0).clicked()",  # plays the first song
    "root.showSection(albumsPage)",
    "pageStack.items[0].flickable.itemAtIndex(0).clicked()",  # album detail pane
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

    for i, code in enumerate(STEPS):
        QTimer.singleShot(1500 + 400 * i, lambda c=code: step(c))
    QTimer.singleShot(1500 + 400 * len(STEPS) + 500, window.close)
    return exec_()


QApplication.exec = run
raise SystemExit(app.main())

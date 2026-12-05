import gc
import logging
import os
import signal
import sys
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QIcon
from PySide6.QtQml import QQmlApplicationEngine, qmlRegisterType
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtWidgets import QApplication

from .bridge import Backend
from .cast import CastDevices, available as cast_available
from .models import FilterModel
from .mpris import start_mpris


def main() -> int:
    if not os.environ.get("QT_QUICK_CONTROLS_STYLE"):
        QQuickStyle.setStyle("org.kde.desktop")
    # QApplication, not QGuiApplication: the desktop style draws with a widget
    # style (QStyle). With KDE's Union style, a QGuiApplication aborts at exit
    # ("corrupted size vs. prev_size while consolidating" in a static destructor
    # of UnionWidgetsStyle.so); test exit with widgetStyle=Union in kdeglobals.
    app = QApplication(sys.argv)
    app.setApplicationName("kpod")
    app.setApplicationDisplayName("Kpod")
    app.setOrganizationDomain("kde.org")
    app.setDesktopFileName("org.kde.kpod")
    app.setWindowIcon(QIcon.fromTheme("audio-headphones"))
    signal.signal(signal.SIGINT, signal.SIG_DFL)  # Ctrl+C in a terminal quits
    if os.environ.get("KPOD_DEBUG"):  # e.g. what pychromecast sends to and gets from a device
        logging.basicConfig(level=logging.DEBUG, format="%(asctime)s %(name)s: %(message)s")

    qmlRegisterType(FilterModel, "org.kde.kpod", 1, 0, "FilterModel")
    backend = Backend()
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("backend", backend)
    engine.load(QUrl.fromLocalFile(str(Path(__file__).parent / "qml" / "Main.qml")))
    if not engine.rootObjects():
        return 1

    window = engine.rootObjects()[0]
    devices = CastDevices()
    if cast_available():
        devices.start()  # mDNS discovery threads
        backend.player.set_cast_devices(devices)
    mpris = start_mpris(backend.player, backend.client)
    if mpris:
        mpris.raiseRequested.connect(lambda: (window.show(), window.raise_(), window.requestActivate()))
        mpris.quitRequested.connect(app.quit)

    code = app.exec()

    # Tear down explicitly, in dependency order, rather than leaving it to
    # Python's garbage collection at interpreter exit: stop playback and sync, then the
    # QML engine (its bindings use `backend`), then MPRIS and the backend, and
    # the QApplication last, so Qt is fully cleaned up before plugins (e.g. the
    # KDE style) run their own static destructors.
    backend.player.stop()
    backend.player.shutdown()  # releases a Cast device (its session ends)
    devices.stop()
    backend.shutdown()  # cancel a running sync, wait for it to save the device state
    del window, engine
    gc.collect()
    del mpris, backend, devices
    gc.collect()
    app.shutdown()
    return code

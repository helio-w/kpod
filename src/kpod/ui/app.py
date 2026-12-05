import os
import sys
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtQml import QQmlApplicationEngine, qmlRegisterType
from PySide6.QtQuickControls2 import QQuickStyle

from .bridge import Backend
from .models import FilterModel


def main() -> int:
    app = QGuiApplication(sys.argv)
    app.setApplicationName("kpod")
    app.setApplicationDisplayName("Kpod")
    app.setOrganizationDomain("kde.org")
    app.setDesktopFileName("org.kde.kpod")
    app.setWindowIcon(QIcon.fromTheme("audio-headphones"))
    if not os.environ.get("QT_QUICK_CONTROLS_STYLE"):
        QQuickStyle.setStyle("org.kde.desktop")

    qmlRegisterType(FilterModel, "org.kde.kpod", 1, 0, "FilterModel")
    backend = Backend()
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("backend", backend)
    engine.load(QUrl.fromLocalFile(str(Path(__file__).parent / "qml" / "Main.qml")))
    if not engine.rootObjects():
        return 1
    code = app.exec()
    # Tear down QML while `backend` is still alive, otherwise bindings get
    # re-evaluated against a null context property during shutdown.
    del engine
    return code

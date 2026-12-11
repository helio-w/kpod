"""Keep the computer awake while music plays (org.freedesktop.PowerManagement.Inhibit).

KDE's PowerDevil (and Xfce's power manager) implement this interface: an inhibition blocks
automatic suspend but lets the screen turn off. The power manager drops an inhibition when the
bus connection that asked for it closes, which is how it is released here: each inhibition is
held on its own private session bus connection, closed to let the computer sleep again.
(`UnInhibit` takes a uint32 cookie, and PySide6 sends Python ints as int32: the call is refused.)
Released RELEASE_DELAY after playback stops, not at once: a song change stops playback for a
moment, and a new inhibition only applies after a few seconds (PowerDevil), so releasing
between songs would leave a gap. Calls are asynchronous: the GUI never waits on D-Bus.
Without a session bus or the service, nothing happens (logged at DEBUG).
"""

import itertools
import logging

from PySide6.QtCore import QObject, QTimer
from PySide6.QtDBus import QDBusConnection, QDBusMessage, QDBusPendingCallWatcher

log = logging.getLogger(__name__)

SERVICE = "org.freedesktop.PowerManagement"
PATH = "/org/freedesktop/PowerManagement/Inhibit"
INTERFACE = "org.freedesktop.PowerManagement.Inhibit"
APP = "Kpod"
REASON = "Playing music"
RELEASE_DELAY = 10_000  # ms, see the module docstring

_names = itertools.count(1)


class SleepInhibitor(QObject):
    """set_active(True) while playing: at most one inhibition held, released RELEASE_DELAY after
    set_active(False) unless set active again meanwhile."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._active = False  # wanted: playing, or stopped less than RELEASE_DELAY ago
        self._release_timer = QTimer(self, singleShot=True, timeout=self._expire)
        self._held = ""  # name of the connection holding the inhibition
        self._asking = ""  # name of the connection with an Inhibit call in flight
        # Last call's watcher. Unparented and never deleteLater(): PySide deleted it twice when the
        # inhibitor went first (segfault). Python frees it on the next call or with the inhibitor.
        self._watcher: QDBusPendingCallWatcher | None = None

    @property
    def held(self) -> bool:
        return bool(self._held)

    def set_active(self, on: bool) -> None:
        if on:
            self._release_timer.stop()
            self._active = True
            self._sync()
        elif self._active and not self._release_timer.isActive():
            self._release_timer.start(RELEASE_DELAY)

    def _expire(self) -> None:
        self._active = False
        self._sync()

    def release(self) -> None:
        """Let the computer sleep (at exit): closes the connections, an answer in flight included."""
        self._active = False
        self._release_timer.stop()
        for name in (self._held, self._asking):
            if name:
                QDBusConnection.disconnectFromBus(name)
        self._held = self._asking = ""

    def _sync(self) -> None:
        if self._asking:
            return  # _on_answer syncs again
        if self._active and not self._held:
            self._ask()
        elif not self._active and self._held:
            QDBusConnection.disconnectFromBus(self._held)
            self._held = ""
            log.debug("Sleep allowed again")

    def _ask(self) -> None:
        # The connection stays local: no reference may outlive disconnectFromBus(). A plain message,
        # not a QDBusInterface: that one introspects the service first, blocking the GUI thread.
        name = f"kpod-inhibit-{next(_names)}"
        bus = QDBusConnection.connectToBus(QDBusConnection.BusType.SessionBus, name)
        if not bus.isConnected():
            QDBusConnection.disconnectFromBus(name)
            log.debug("No session bus: can't keep the computer awake")
            self._active = False
            return
        message = QDBusMessage.createMethodCall(SERVICE, PATH, INTERFACE, "Inhibit")
        message.setArguments([APP, REASON])
        call = bus.asyncCall(message)
        self._asking = name
        self._watcher = QDBusPendingCallWatcher(call)
        self._watcher.finished.connect(lambda w: self._on_answer(w, name))

    def _on_answer(self, watcher: QDBusPendingCallWatcher, name: str) -> None:
        if name != self._asking:
            return  # released meanwhile (its connection is closed)
        self._asking = ""
        if watcher.isError():
            QDBusConnection.disconnectFromBus(name)
            log.debug("Couldn't keep the computer awake: %s", watcher.error().message())
            self._active = False  # tried: no retry until the next set_active(True)
            return
        self._held = name
        log.debug("Keeping the computer awake")
        self._sync()  # released meanwhile?

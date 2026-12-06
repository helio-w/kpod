"""Items pinned to the sidebar, persisted per server account as JSON."""

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

KINDS = ("artist", "album", "playlist")


@dataclass(frozen=True)
class Pin:
    kind: str  # one of KINDS
    id: str
    name: str
    cover_art: str

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.id}"


def _path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "kpod" / "pins.json"


class PinStore:
    """Pins of one account ("user@server"); other accounts' pins are kept."""

    def __init__(self, account: str):
        self.account = account
        self._all = self._read()
        self.pins: list[Pin] = [
            Pin(**p) for p in self._all.get(account, []) if p.get("kind") in KINDS
        ]

    @staticmethod
    def _read() -> dict:
        try:
            data = json.loads(_path().read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        self._all[self.account] = [asdict(p) for p in self.pins]
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._all, indent=2))
        tmp.replace(path)

    def is_pinned(self, kind: str, item_id: str) -> bool:
        return any(p.kind == kind and p.id == item_id for p in self.pins)

    def remove(self, kind: str, item_id: str) -> bool:
        """Unpin an item if pinned (e.g. a deleted playlist); True if it was."""
        if not self.is_pinned(kind, item_id):
            return False
        self.pins = [p for p in self.pins if not (p.kind == kind and p.id == item_id)]
        self._save()
        return True

    def toggle(self, pin: Pin) -> bool:
        """Pin or unpin; returns True if the item is now pinned."""
        if self.is_pinned(pin.kind, pin.id):
            self.pins = [p for p in self.pins if p.key != pin.key]
            pinned = False
        else:
            if pin.kind not in KINDS:
                raise ValueError(f"cannot pin {pin.kind!r}")
            self.pins.append(pin)
            pinned = True
        self._save()
        return pinned

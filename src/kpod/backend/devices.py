"""Removable devices to sync music to, and their per-account sync settings."""

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .pins import KINDS, Pin

FORMATS = {  # id -> label
    "original": "Original files",
    "alac": "Apple Lossless (lossy files copied)",
    "aac256": "AAC 256 kbps (MP3/AAC copied)",
    "mp3_320": "MP3 320 kbps (MP3 copied)",
}
IPOD_FORMATS = ("alac", "aac256", "mp3_320")  # stock iPods can't play FLAC/Opus/...
MAX_PARALLEL = 8


@dataclass(frozen=True)
class Device:
    id: str  # filesystem UUID
    name: str
    mount: str
    kind: str  # "ipod" or "usb"
    usb_product: str = ""  # USB product id of Apple devices, e.g. "1261" (iPod Classic)
    usb_serial: str = ""  # an iPod's USB serial number is its FireWire GUID


def formats_for(kind: str) -> list[str]:
    return list(IPOD_FORMATS) if kind == "ipod" else list(FORMATS)


def default_format(kind: str) -> str:
    return "alac" if kind == "ipod" else "original"


def _unescape(path: str) -> str:
    """mountinfo escapes spaces etc. as octal: "\\040"."""
    return path.encode().decode("unicode_escape").encode("latin-1").decode()


def _apple_usb(source: str, sysfs: Path) -> tuple[str, str] | None:
    """(product id, serial) if the block device sits on an Apple USB device (an iPod, even
    freshly formatted), else None."""
    node = sysfs / "class" / "block" / Path(source).name
    try:
        node = node.resolve()
    except OSError:
        return None
    for parent in node.parents:
        if (parent / "idVendor").exists():
            if (parent / "idVendor").read_text().strip() != "05ac":
                return None
            read = lambda name: (parent / name).read_text().strip() if (parent / name).exists() else ""
            return read("idProduct"), read("serial")
    return None


def find_devices(mountinfo: Path = Path("/proc/self/mountinfo"), media: Path | None = None,
                 by_uuid: Path = Path("/dev/disk/by-uuid"), sysfs: Path = Path("/sys")) -> list[Device]:
    """Mounted removable drives (those udisks mounts under /run/media/$USER)."""
    media = media or Path("/run/media") / os.environ.get("USER", "")
    uuids = {}
    try:
        for link in by_uuid.iterdir():
            uuids[str((by_uuid / os.readlink(link)).resolve())] = link.name
    except OSError:
        pass
    devices = []
    try:
        lines = mountinfo.read_text().splitlines()
    except OSError:
        return []
    for line in lines:
        before, _, after = line.partition(" - ")
        mount = Path(_unescape(before.split()[4]))
        source = after.split()[1] if len(after.split()) > 1 else ""
        if mount.parent != media or source not in uuids:
            continue
        apple = _apple_usb(source, sysfs)
        ipod = apple is not None or (mount / "iPod_Control").is_dir()
        product, serial = apple or ("", "")
        kind = "ipod" if ipod else "usb"
        devices.append(Device(uuids[source], mount.name, str(mount), kind, product, serial))
    return sorted(devices, key=lambda d: d.name.casefold())


@dataclass
class DeviceSettings:
    format: str
    items: list[Pin] = field(default_factory=list)  # picked artists, albums and playlists
    library: str | None = None  # sync a whole library ("" = all libraries) instead of the picks
    parallel: int = 4  # songs downloaded/converted at once

    def has(self, kind: str, item_id: str) -> bool:
        return any(p.kind == kind and p.id == item_id for p in self.items)


def _path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "kpod" / "devices.json"


class DeviceStore:
    """Sync settings of one account ("user@server"), per device id."""

    def __init__(self, account: str):
        self.account = account
        try:
            self._all = json.loads(_path().read_text())
            if not isinstance(self._all, dict):
                self._all = {}
        except (OSError, ValueError):
            self._all = {}

    def settings(self, device: Device) -> DeviceSettings:
        data = self._all.get(self.account, {}).get(device.id, {})
        fmt, library, parallel = data.get("format"), data.get("library"), data.get("parallel")
        return DeviceSettings(
            fmt if fmt in formats_for(device.kind) else default_format(device.kind),
            [Pin(**p) for p in data.get("items", []) if p.get("kind") in KINDS],
            library if isinstance(library, str) else None,
            parallel if isinstance(parallel, int) and 1 <= parallel <= MAX_PARALLEL else 4,
        )

    def save(self, device: Device, settings: DeviceSettings) -> None:
        self._all.setdefault(self.account, {})[device.id] = {
            "name": device.name, "format": settings.format, "items": [asdict(p) for p in settings.items],
            "library": settings.library, "parallel": settings.parallel}
        self._write()

    def _write(self) -> None:
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._all, indent=2))
        tmp.replace(path)

    def toggle_item(self, device: Device, pin: Pin) -> bool:
        """Pick or unpick an item for the device; True if now picked."""
        if pin.kind not in KINDS:
            raise ValueError(f"cannot sync {pin.kind!r}")
        settings = self.settings(device)
        picked = not settings.has(pin.kind, pin.id)
        if picked:
            settings.items.append(pin)
        else:
            settings.items = [p for p in settings.items if p.key != pin.key]
        self.save(device, settings)
        return picked

    def forget_item(self, kind: str, item_id: str) -> int:
        """Unpick an item on every device of the account, plugged or not (e.g. a deleted
        playlist); returns on how many."""
        count = 0
        for data in self._all.get(self.account, {}).values():
            items = data.get("items", [])
            kept = [p for p in items if not (p.get("kind") == kind and p.get("id") == item_id)]
            if len(kept) != len(items):
                data["items"], count = kept, count + 1
        if count:
            self._write()
        return count

    def set_format(self, device: Device, fmt: str) -> None:
        if fmt not in formats_for(device.kind):
            raise ValueError(f"format {fmt!r} not supported on this device")
        settings = self.settings(device)
        settings.format = fmt
        self.save(device, settings)

    def set_library(self, device: Device, library: str | None) -> None:
        """Sync a whole library ("" = all), or None to sync the picked items."""
        settings = self.settings(device)
        settings.library = library
        self.save(device, settings)

    def set_parallel(self, device: Device, parallel: int) -> None:
        settings = self.settings(device)
        settings.parallel = max(1, min(MAX_PARALLEL, parallel))
        self.save(device, settings)

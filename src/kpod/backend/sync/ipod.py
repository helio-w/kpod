"""Stock-firmware iPods: songs live in the iTunesDB (through libgpod, see backend.gpod).

The firmware only plays what the iTunesDB lists, and recent iPods (Classic) ignore a
database without a hash58 signature. libgpod signs it only when iPod_Control/Device/SysInfo
gives a model it knows and the FireWire GUID; a reformatted iPod has an empty SysInfo, so
`repair_sysinfo` fills it in from the USB device (the GUID is the iPod's USB serial).

Kpod owns the iPod: tracks it didn't add are removed, and so are files under
iPod_Control/Music that no track references (left by an interrupted sync).
"""

import re
from dataclasses import dataclass
from pathlib import Path

from ..devices import Device
from ..gpod import IpodDatabase
from ..subsonic import Song
from .formats import BITRATES, IPOD_MAX_RATE, SyncError

# USB product id -> a model number libgpod knows. The model only selects the signature
# scheme here (and artwork formats): any model of the family will do.
SIGNED_MODELS = {"1261": "xB029"}  # iPod Classic


def _db_path(device: Device) -> Path:
    return Path(device.mount) / "iPod_Control" / "iTunes" / "iTunesDB"


def has_database(device: Device) -> bool:
    return _db_path(device).exists()


def is_signed(mount: str | Path) -> bool:
    """True if the iTunesDB carries a hash58 signature (bytes 0x58-0x6b of its header)."""
    with open(Path(mount) / "iPod_Control" / "iTunes" / "iTunesDB", "rb") as f:
        return any(f.read(0x6C)[0x58:])


def repair_sysinfo(device: Device) -> None:
    """Add the FireWire GUID (= USB serial) and a model number to SysInfo if missing."""
    path = Path(device.mount) / "iPod_Control" / "Device" / "SysInfo"
    try:
        text = path.read_text(errors="replace")
    except OSError:
        text = ""
    missing = []
    if "FirewireGuid:" not in text and re.fullmatch(r"[0-9A-Fa-f]{16}", device.usb_serial):
        missing.append(f"FirewireGuid: 0x{device.usb_serial}")
    if "ModelNumStr:" not in text and device.usb_product in SIGNED_MODELS:
        missing.append(f"ModelNumStr: {SIGNED_MODELS[device.usb_product]}")
    if missing:
        path.parent.mkdir(parents=True, exist_ok=True)
        separator = "\n" if text and not text.endswith("\n") else ""
        path.write_text(text + separator + "\n".join(missing) + "\n")


@dataclass
class IpodState:
    paths: set[str]  # ipod_path of every track
    without_artwork: set[str]  # ...of tracks without a cover
    needs_signature: bool  # the database is not signed but must be


def read_state(device: Device) -> IpodState:
    """Read-only view of an existing database, for planning."""
    with IpodDatabase(device.mount) as db:
        tracks = {db.ipod_path(t): t for t in db.tracks()}
        bare = {path for path, t in tracks.items() if not db.has_artwork(t)}
    return IpodState(set(tracks), bare, device.usb_product in SIGNED_MODELS and not is_signed(device.mount))


class IpodTarget:
    def __init__(self, device: Device):
        self.device = device
        repair_sysinfo(device)
        self.db = IpodDatabase(device.mount)  # initialises an empty iPod
        self.tracks = {self.db.ipod_path(t): t for t in self.db.tracks()}  # ipod_path -> track

    def prune(self, owned: set[str]) -> int:
        stray = [path for path in self.tracks if path not in owned]
        for path in stray:
            self.db.remove_track(self.tracks.pop(path))
        self._remove_orphan_files()
        return len(stray)

    def _remove_orphan_files(self) -> None:
        """Music files no track references (copied, but the database write never happened)."""
        mount = Path(self.device.mount)
        referenced = {str(mount / p.lstrip(":").replace(":", "/")).casefold() for p in self.tracks}
        for file in (mount / "iPod_Control" / "Music").glob("F*/*"):
            if file.is_file() and str(file).casefold() not in referenced:
                file.unlink()

    def remove(self, path: str) -> None:
        if track := self.tracks.pop(path, None):
            self.db.remove_track(track)  # also deletes the file

    def add(self, song: Song, file: Path, codec: str | None, cover: bytes | None) -> str:
        track = self.db.add_track(
            file, title=song.title, artist=song.artist, album=song.album, track_nr=song.track,
            length_ms=song.duration * 1000, bitrate=BITRATES.get(codec, song.bit_rate),
            samplerate=min(song.sampling_rate or 44100, IPOD_MAX_RATE), codec=codec or song.suffix,
            artwork=cover)
        path = self.db.ipod_path(track)
        self.tracks[path] = track
        return path

    def set_cover(self, path: str, cover: bytes) -> bool:
        track = self.tracks.get(path)
        return track is not None and self.db.set_artwork(track, cover)

    def set_playlists(self, playlists: dict[str, list[str]], previous: list[str]) -> list[str]:
        self.db.set_playlists(playlists)  # replaces every playlist but the master one
        return []  # nothing to remember: they live in the database

    def commit(self) -> None:
        self.db.write()
        if self.device.usb_product in SIGNED_MODELS and not is_signed(self.device.mount):
            raise SyncError(f"{self.device.name}: the music database could not be signed, "
                            "the iPod would not show the songs")

    def close(self) -> None:
        self.db.close()

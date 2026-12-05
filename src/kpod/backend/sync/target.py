"""What the sync engine needs from a device (see usb.UsbTarget and ipod.IpodTarget).

Every call runs on the sync thread, one at a time (libgpod isn't thread-safe).
Paths are the ones stored in the manifest.
"""

from pathlib import Path
from typing import Protocol

from ..subsonic import Song


class Target(Protocol):
    def prune(self, owned: set[str]) -> int:
        """Remove what Kpod doesn't own (an iPod's other tracks, orphan files).
        Returns the number of songs removed."""

    def remove(self, path: str) -> None:
        """Remove a song Kpod wrote."""

    def add(self, song: Song, file: Path, codec: str | None, cover: bytes | None) -> str:
        """Copy a prepared file to the device; returns its path for the manifest."""

    def set_cover(self, path: str, cover: bytes) -> bool:
        """Attach a cover to a song already on the device (False if not supported)."""

    def set_playlists(self, playlists: dict[str, list[str]], previous: list[str]) -> list[str]:
        """Replace the playlists Kpod wrote ({name: [paths]}); returns what to remember."""

    def commit(self) -> None:
        """Make the changes durable (write the iPod's database)."""

    def close(self) -> None:
        """Release resources; called once, after the last commit."""

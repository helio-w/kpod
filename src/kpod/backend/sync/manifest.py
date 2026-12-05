"""The manifest: what Kpod wrote on a device, kept on the device itself (`.kpod/manifest.json`).

    {"songs": {song_id: {"path": ..., "format": "alac:m4a", "no_cover": true}},
     "playlists": [playlist file names (USB)]}

`path` is relative to the mount point on a USB drive, and the iTunesDB path
(":iPod_Control:Music:F01:libgpod123.m4a") on an iPod. `no_cover` marks songs
whose album has no cover on the server, so covers are not requested again.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

PATH = Path(".kpod") / "manifest.json"


@dataclass
class Manifest:
    mount: Path
    songs: dict[str, dict] = field(default_factory=dict)
    playlists: list[str] = field(default_factory=list)

    @classmethod
    def load(cls, mount: str | Path) -> "Manifest":
        """The device's manifest; empty if missing or unreadable."""
        mount = Path(mount)
        try:
            data = json.loads((mount / PATH).read_text())
        except (OSError, ValueError):
            return cls(mount)
        if not isinstance(data, dict) or not isinstance(data.get("songs"), dict):
            return cls(mount)
        playlists = data.get("playlists")
        return cls(mount, data["songs"], playlists if isinstance(playlists, list) else [])

    def save(self) -> None:
        path = self.mount / PATH
        path.parent.mkdir(exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"songs": self.songs, "playlists": self.playlists}, indent=1))
        tmp.replace(path)

    def paths(self) -> set[str]:
        return {entry["path"] for entry in self.songs.values()}

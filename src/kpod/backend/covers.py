"""On-disk cache of cover art, for consumers that need a local file
(e.g. MPRIS: server URLs embed auth tokens and must not be shared)."""

import hashlib
import os
from pathlib import Path

from .subsonic import SubsonicClient


def _cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(base) / "kpod" / "covers"


class CoverCache:
    def __init__(self, client: SubsonicClient, size: int = 512):
        self.client = client
        self.size = size

    def path(self, cover_id: str) -> Path | None:
        """Local file of the cover, downloading it if needed (blocking).

        Returns None if the item has no cover. Raises SubsonicError on failure.
        """
        if not cover_id:
            return None
        key = hashlib.sha1(f"{self.client.url}|{cover_id}|{self.size}".encode()).hexdigest()
        path = _cache_dir() / key
        if not path.exists():
            data = self.client.cover_art(cover_id, self.size)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(data)
            tmp.replace(path)
        return path

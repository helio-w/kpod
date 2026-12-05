"""Album covers for the iPod (USB files keep the covers the server embedded, if any)."""

import threading

from ..subsonic import NoCoverArt, SubsonicClient, SubsonicError


class CoverFetcher:
    """Cover images by cover id: fetched once, the last few kept (thread-safe).

    `missing` collects ids the server has no cover for (as opposed to a failed request,
    which is retried on the next sync).
    """

    SIZE = 600  # px; libgpod scales down to the iPod's formats (up to 320 px on a Classic)
    KEEP = 16  # songs come album by album: a small cache saves almost every download

    def __init__(self, client: SubsonicClient):
        self.client = client
        self.missing: set[str] = set()
        self._cache: dict[str, bytes | None] = {}
        self._lock = threading.Lock()

    def get(self, cover_id: str) -> bytes | None:
        if not cover_id:
            return None
        with self._lock:
            if cover_id in self._cache:
                return self._cache[cover_id]
        try:
            data = self.client.cover_art(cover_id, self.SIZE)
        except NoCoverArt:
            data = None
            with self._lock:
                self.missing.add(cover_id)
        except SubsonicError:
            return None  # not cached: try again for the next song
        with self._lock:
            self._cache[cover_id] = data
            while len(self._cache) > self.KEEP:
                del self._cache[next(iter(self._cache))]
        return data

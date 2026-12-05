"""CoverCache: local files, downloaded once."""

import os

from kpod.backend import CoverCache


def test_downloads_once(client, server):
    cache = CoverCache(client)
    path = cache.path("al1")
    assert path.read_bytes().startswith(b"\x89PNG")
    assert path.is_relative_to(os.environ["XDG_CACHE_HOME"])
    assert cache.path("al1") == path
    assert len(server.calls("getCoverArt")) == 1


def test_no_cover():
    assert CoverCache(client=None).path("") is None

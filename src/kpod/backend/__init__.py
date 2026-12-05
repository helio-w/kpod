"""GUI-agnostic Navidrome (Subsonic API) backend."""

from .config import Config, ConfigError, load_config, save_config, clear_config
from .covers import CoverCache
from .pins import Pin, PinStore
from .queue import PlayQueue
from .search import matches, query_terms, search_key
from .subsonic import (
    Album,
    Artist,
    Library,
    Playlist,
    Song,
    SubsonicClient,
    SubsonicError,
)

__all__ = [
    "Album", "Artist", "Config", "CoverCache", "ConfigError", "Pin", "PinStore", "PlayQueue", "Library", "Playlist", "Song",
    "SubsonicClient", "SubsonicError", "clear_config", "load_config", "matches",
    "query_terms", "save_config", "search_key",
]

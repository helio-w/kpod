"""GUI-agnostic Navidrome (Subsonic API) backend."""

from .config import Config, ConfigError, load_config, save_config, clear_config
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
    "Album", "Artist", "Config", "ConfigError", "Library", "Playlist", "Song",
    "SubsonicClient", "SubsonicError", "clear_config", "load_config", "save_config",
]

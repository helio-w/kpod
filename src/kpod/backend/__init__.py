"""GUI-agnostic Navidrome (Subsonic API) backend."""

from .config import Config, ConfigError, load_config, save_config, clear_config
from .covers import CoverCache
from .devices import FORMATS, MAX_PARALLEL, Device, DeviceSettings, DeviceStore, find_devices, formats_for
from .pins import Pin, PinStore
from .queue import PlayQueue
from .search import matches, query_terms, search_key
from .sync import Plan, Result, SyncError, expand, make_plan, sync_device
from .subsonic import (
    Album,
    Artist,
    Library,
    Playlist,
    NotFound,
    Song,
    Starred,
    SubsonicClient,
    SubsonicError,
)

__all__ = [
    "FORMATS", "MAX_PARALLEL", "Album", "Artist", "Config", "ConfigError", "CoverCache", "Device",
    "DeviceSettings", "DeviceStore", "Library", "Pin", "PinStore", "Plan", "PlayQueue", "Playlist",
    "NotFound", "Result", "Song", "Starred",
    "SubsonicClient", "SubsonicError", "SyncError", "clear_config", "expand", "find_devices",
    "formats_for",
    "load_config", "make_plan", "matches", "query_terms", "save_config", "search_key", "sync_device",
]

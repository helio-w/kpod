"""Minimal ctypes binding of libgpod: the iTunesDB of stock-firmware iPods.

Only what syncing needs: open (or initialise) an iPod, add/remove tracks and
playlists, write the database. libgpod signs the database (needed by recent
iPods) with the FireWire GUID found in iPod_Control/Device/SysInfo(Extended).

Structs are declared only up to the fields we use: libgpod allocates them, we
only access them through pointers. Layout from gpod-1.0/gpod/itdb.h (0.8.3,
frozen since 2011); tests/test_gpod.py checks the offsets against the header.
"""

import ctypes
import ctypes.util
from ctypes import POINTER, c_char_p, c_float, c_int, c_int16, c_int32, c_long, c_uint8, c_uint16
from ctypes import c_uint32, c_uint64, c_void_p
from pathlib import Path


class GpodError(Exception):
    pass


class _GList(ctypes.Structure):
    pass


_GList._fields_ = [("data", c_void_p), ("next", POINTER(_GList)), ("prev", POINTER(_GList))]


class _GError(ctypes.Structure):
    _fields_ = [("domain", c_uint32), ("code", c_int), ("message", c_char_p)]


class Database(ctypes.Structure):
    _fields_ = [("tracks", POINTER(_GList)), ("playlists", POINTER(_GList)), ("filename", c_char_p)]


class Playlist(ctypes.Structure):
    _fields_ = [("itdb", c_void_p), ("name", c_char_p), ("type", c_uint8), ("flag1", c_uint8),
                ("flag2", c_uint8), ("flag3", c_uint8), ("num", c_int), ("members", POINTER(_GList))]


_STRINGS = ("title", "ipod_path", "album", "artist", "genre", "filetype", "comment", "category",
            "composer", "grouping", "description", "podcasturl", "podcastrss")
_STRINGS2 = ("subtitle", "tvshow", "tvepisode", "tvnetwork", "albumartist", "keywords", "sort_artist",
             "sort_title", "sort_album", "sort_albumartist", "sort_composer", "sort_tvshow")


class Track(ctypes.Structure):
    _fields_ = (
        [("itdb", c_void_p)]
        + [(n, c_void_p) for n in _STRINGS]  # gchar*: written with g_strdup, see set_string
        + [("chapterdata", c_void_p)]
        + [(n, c_void_p) for n in _STRINGS2]
        + [("id", c_uint32), ("size", c_uint32), ("tracklen", c_int32), ("cd_nr", c_int32),
           ("cds", c_int32), ("track_nr", c_int32), ("tracks", c_int32), ("bitrate", c_int32),
           ("samplerate", c_uint16), ("samplerate_low", c_uint16), ("year", c_int32),
           ("volume", c_int32), ("soundcheck", c_uint32), ("time_added", c_long),
           ("time_modified", c_long), ("time_played", c_long), ("bookmark_time", c_uint32),
           ("rating", c_uint32), ("playcount", c_uint32), ("playcount2", c_uint32),
           ("recent_playcount", c_uint32), ("transferred", c_int), ("BPM", c_int16),
           ("app_rating", c_uint8), ("type1", c_uint8), ("type2", c_uint8), ("compilation", c_uint8),
           ("starttime", c_uint32), ("stoptime", c_uint32), ("checked", c_uint8), ("dbid", c_uint64),
           ("drm_userid", c_uint32), ("visible", c_uint32), ("filetype_marker", c_uint32),
           ("artwork_count", c_uint16), ("artwork_size", c_uint32), ("samplerate2", c_float),
           ("unk126", c_uint16), ("unk132", c_uint32), ("time_released", c_long),
           ("unk144", c_uint16), ("explicit_flag", c_uint16), ("unk148", c_uint32),
           ("unk152", c_uint32), ("skipcount", c_uint32), ("recent_skipcount", c_uint32),
           ("last_skipped", c_uint32), ("has_artwork", c_uint8), ("skip_when_shuffling", c_uint8),
           ("remember_playback_position", c_uint8), ("flag4", c_uint8), ("dbid2", c_uint64),
           ("lyrics_flag", c_uint8), ("movie_flag", c_uint8), ("mark_unplayed", c_uint8),
           ("unk179", c_uint8), ("unk180", c_uint32), ("pregap", c_uint32), ("samplecount", c_uint64),
           ("unk196", c_uint32), ("postgap", c_uint32), ("unk204", c_uint32), ("mediatype", c_uint32)]
    )


MEDIATYPE_AUDIO = 1
FILETYPES = {"mp3": "MPEG audio file", "m4a": "AAC audio file"}  # ALAC is also .m4a: see add_track


def _load():
    name = ctypes.util.find_library("gpod")
    if not name:
        return None, None
    lib, glib = ctypes.CDLL(name), ctypes.CDLL(ctypes.util.find_library("glib-2.0"))
    signatures = {
        "itdb_parse": (POINTER(Database), [c_char_p, POINTER(POINTER(_GError))]),
        "itdb_init_ipod": (c_int, [c_char_p, c_char_p, c_char_p, POINTER(POINTER(_GError))]),
        "itdb_write": (c_int, [POINTER(Database), POINTER(POINTER(_GError))]),
        "itdb_free": (None, [POINTER(Database)]),
        "itdb_track_new": (POINTER(Track), []),
        "itdb_track_add": (None, [POINTER(Database), POINTER(Track), c_int32]),
        "itdb_track_remove": (None, [POINTER(Track)]),
        "itdb_cp_track_to_ipod": (c_int, [POINTER(Track), c_char_p, POINTER(POINTER(_GError))]),
        "itdb_filename_on_ipod": (c_void_p, [POINTER(Track)]),
        "itdb_track_set_thumbnails_from_data": (c_int, [POINTER(Track), c_char_p, ctypes.c_size_t]),
        "itdb_playlist_mpl": (POINTER(Playlist), [POINTER(Database)]),
        "itdb_playlist_new": (POINTER(Playlist), [c_char_p, c_int]),
        "itdb_playlist_add": (None, [POINTER(Database), POINTER(Playlist), c_int32]),
        "itdb_playlist_remove": (None, [POINTER(Playlist)]),
        "itdb_playlist_is_mpl": (c_int, [POINTER(Playlist)]),
        "itdb_playlist_add_track": (None, [POINTER(Playlist), POINTER(Track), c_int32]),
        "itdb_playlist_remove_track": (None, [POINTER(Playlist), POINTER(Track)]),
        "itdb_playlist_contains_track": (c_int, [POINTER(Playlist), POINTER(Track)]),
    }
    for fn, (restype, argtypes) in signatures.items():
        getattr(lib, fn).restype, getattr(lib, fn).argtypes = restype, argtypes
    glib.g_strdup.restype, glib.g_strdup.argtypes = c_void_p, [c_char_p]
    glib.g_free.restype, glib.g_free.argtypes = None, [c_void_p]
    glib.g_error_free.restype, glib.g_error_free.argtypes = None, [POINTER(_GError)]
    return lib, glib


_lib, _glib = _load()


def available() -> bool:
    return _lib is not None


def _check(ok, error) -> None:
    if not ok:
        message = error.contents.message.decode() if error else "unknown libgpod error"
        if error:
            _glib.g_error_free(error)
        raise GpodError(message)


def _list(head: POINTER(_GList), kind) -> list:
    items = []
    while head:
        items.append(ctypes.cast(head.contents.data, POINTER(kind)))
        head = head.contents.next
    return items


def _string(ptr: int | None) -> str:
    return ctypes.string_at(ptr).decode() if ptr else ""


class IpodDatabase:
    """An iPod's iTunesDB, open for editing. Use as a context manager."""

    def __init__(self, mountpoint: str | Path, model: str | None = None):
        if not available():
            raise GpodError("libgpod is not installed")
        self.mountpoint = Path(mountpoint)
        mp = str(self.mountpoint).encode()
        if not (self.mountpoint / "iPod_Control" / "iTunes" / "iTunesDB").exists():
            error = POINTER(_GError)()
            _check(_lib.itdb_init_ipod(mp, model.encode() if model else None, b"iPod",
                                       ctypes.byref(error)), error)
        error = POINTER(_GError)()
        self._db = _lib.itdb_parse(mp, ctypes.byref(error))
        _check(bool(self._db), error)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self) -> None:
        if self._db:
            _lib.itdb_free(self._db)
            self._db = None

    # -- tracks ----------------------------------------------------------------

    def tracks(self) -> list:
        return _list(self._db.contents.tracks, Track)

    @staticmethod
    def ipod_path(track) -> str:
        """Path in the database, e.g. ":iPod_Control:Music:F01:ABCD.m4a"."""
        return _string(track.contents.ipod_path)

    def find(self, ipod_path: str):
        return next((t for t in self.tracks() if self.ipod_path(t) == ipod_path), None)

    def add_track(self, file: Path, *, title: str, artist: str, album: str, track_nr: int,
                  length_ms: int, bitrate: int, samplerate: int, codec: str, year: int = 0,
                  artwork: bytes | None = None) -> str:
        """Copy `file` to the iPod and add it to the database; returns its ipod_path.

        `artwork` is an image (JPEG/PNG...), scaled by libgpod to the iPod's formats on write().
        """
        track = _lib.itdb_track_new()
        t = track.contents
        for field, value in (("title", title), ("artist", artist), ("album", album),
                             ("albumartist", artist),
                             ("filetype", "Apple Lossless audio file" if codec == "alac"
                              else FILETYPES.get(file.suffix.lstrip("."), "AAC audio file"))):
            setattr(t, field, _glib.g_strdup(value.encode()))
        t.track_nr, t.tracklen, t.bitrate, t.year = track_nr, length_ms, bitrate, year
        t.samplerate, t.size, t.mediatype = samplerate, file.stat().st_size, MEDIATYPE_AUDIO
        _lib.itdb_track_add(self._db, track, -1)
        _lib.itdb_playlist_add_track(_lib.itdb_playlist_mpl(self._db), track, -1)
        if artwork:
            self.set_artwork(track, artwork)
        error = POINTER(_GError)()
        if not _lib.itdb_cp_track_to_ipod(track, str(file).encode(), ctypes.byref(error)):
            self._forget(track)
            _check(False, error)
        return self.ipod_path(track)

    @staticmethod
    def has_artwork(track) -> bool:
        return track.contents.has_artwork == 1  # 1: has artwork, 2 (or 0): none

    @staticmethod
    def set_artwork(track, image: bytes) -> bool:
        """Attach a cover image to the track (False if libgpod can't decode it)."""
        return bool(_lib.itdb_track_set_thumbnails_from_data(track, image, len(image)))

    def remove_track(self, track) -> None:
        """Remove from the database and playlists, and delete its file."""
        path = _lib.itdb_filename_on_ipod(track)
        self._forget(track)
        if path:
            Path(_string(path)).unlink(missing_ok=True)
            _glib.g_free(path)

    def _forget(self, track) -> None:
        for playlist in _list(self._db.contents.playlists, Playlist):
            if _lib.itdb_playlist_contains_track(playlist, track):
                _lib.itdb_playlist_remove_track(playlist, track)
        _lib.itdb_track_remove(track)  # also frees it

    # -- playlists -------------------------------------------------------------

    def set_playlists(self, playlists: dict[str, list[str]]) -> None:
        """Replace all playlists (but the master one) with {name: [ipod_path, ...]}."""
        for playlist in _list(self._db.contents.playlists, Playlist):
            if not _lib.itdb_playlist_is_mpl(playlist):
                _lib.itdb_playlist_remove(playlist)
        by_path = {self.ipod_path(t): t for t in self.tracks()}
        for name, paths in playlists.items():
            playlist = _lib.itdb_playlist_new(name.encode(), 0)
            _lib.itdb_playlist_add(self._db, playlist, -1)
            for path in paths:
                if path in by_path:
                    _lib.itdb_playlist_add_track(playlist, by_path[path], -1)

    def playlists(self) -> dict[str, list[str]]:
        """{name: [ipod_path, ...]} of all playlists but the master one."""
        return {
            p.contents.name.decode(): [self.ipod_path(t) for t in _list(p.contents.members, Track)]
            for p in _list(self._db.contents.playlists, Playlist)
            if not _lib.itdb_playlist_is_mpl(p)
        }

    def write(self) -> None:
        error = POINTER(_GError)()
        _check(_lib.itdb_write(self._db, ctypes.byref(error)), error)

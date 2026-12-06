"""Minimal synchronous Subsonic API client targeting Navidrome.

Pure Python (stdlib only), no GUI dependency. Each method performs blocking
HTTP calls; the UI layer is responsible for running them off the main thread.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import secrets
import shutil
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

API_VERSION = "1.16.1"
CLIENT_NAME = "kpod"
# Song ids per updatePlaylist/createPlaylist request: they all go in the URL.
PLAYLIST_BATCH = 100
# star/unstar parameter of each kind of item.
_STAR_PARAMS = {"song": "id", "album": "albumId", "artist": "artistId"}


class SubsonicError(Exception):
    pass


class ServerError(SubsonicError):
    """The server answered with an error (not a network or protocol failure)."""


class NotFound(ServerError):
    """The requested item doesn't exist (Subsonic error 70), e.g. a deleted playlist."""


class NoCoverArt(SubsonicError):
    """The server answered, but has no cover image for this id."""


@dataclass(frozen=True)
class Library:
    id: str
    name: str


@dataclass(frozen=True)
class Artist:
    id: str
    name: str
    album_count: int


@dataclass(frozen=True)
class Album:
    id: str
    name: str
    artist: str
    year: int
    song_count: int
    cover_art: str


@dataclass(frozen=True)
class Song:
    id: str
    title: str
    artist: str
    album: str
    track: int
    duration: int
    cover_art: str
    suffix: str  # file extension, e.g. "flac"
    bit_rate: int  # kbps
    sampling_rate: int  # Hz (OpenSubsonic, 0 if unknown)
    bit_depth: int  # (OpenSubsonic, 0 if unknown)


@dataclass(frozen=True)
class Playlist:
    id: str
    name: str
    owner: str
    song_count: int
    duration: int
    cover_art: str


@dataclass(frozen=True)
class Starred:
    """Liked ("starred") items."""
    artists: list[Artist]
    albums: list[Album]
    songs: list[Song]


def _artist(d: dict) -> Artist:
    return Artist(id=str(d["id"]), name=d.get("name", ""), album_count=d.get("albumCount", 0))


def _playlist(d: dict) -> Playlist:
    return Playlist(id=str(d["id"]), name=d.get("name", ""), owner=d.get("owner", ""),
                    song_count=d.get("songCount", 0), duration=d.get("duration", 0),
                    cover_art=d.get("coverArt", ""))


def _album(d: dict) -> Album:
    return Album(
        id=str(d["id"]),
        name=d.get("name") or d.get("title") or "",
        artist=d.get("artist", ""),
        year=d.get("year", 0),
        song_count=d.get("songCount", 0),
        cover_art=d.get("coverArt", ""),
    )


def _song(d: dict) -> Song:
    return Song(
        id=str(d["id"]),
        title=d.get("title", ""),
        artist=d.get("artist", ""),
        album=d.get("album", ""),
        track=d.get("track", 0),
        duration=d.get("duration", 0),
        cover_art=d.get("coverArt", ""),
        suffix=d.get("suffix", ""),
        bit_rate=d.get("bitRate", 0),
        sampling_rate=d.get("samplingRate", 0),
        bit_depth=d.get("bitDepth", 0),
    )


class SubsonicClient:
    def __init__(self, url: str, username: str, password: str, timeout: float = 30):
        self.url = url.rstrip("/")
        self.username = username
        self._password = password
        self.timeout = timeout
        # Fixed salt for media URLs so identical covers share a URL (cacheable).
        self._media_salt = secrets.token_hex(8)

    # -- low level ---------------------------------------------------------

    def _auth(self, salt: str | None = None) -> dict[str, str]:
        salt = salt or secrets.token_hex(8)
        token = hashlib.md5((self._password + salt).encode()).hexdigest()
        return {"u": self.username, "t": token, "s": salt,
                "v": API_VERSION, "c": CLIENT_NAME, "f": "json"}

    def _url(self, endpoint: str, params: dict, salt: str | None = None) -> str:
        params = {k: v for k, v in params.items() if v is not None}
        # doseq: a list value is a repeated parameter (songId=a&songId=b).
        query = urllib.parse.urlencode({**self._auth(salt), **params}, doseq=True)
        return f"{self.url}/rest/{endpoint}?{query}"

    def _get(self, endpoint: str, **params) -> dict:
        try:
            with urllib.request.urlopen(self._url(endpoint, params), timeout=self.timeout) as r:
                data = json.load(r)
        except urllib.error.URLError as e:
            raise SubsonicError(f"Connection failed: {e.reason}") from e
        except (OSError, ValueError, http.client.HTTPException) as e:
            raise SubsonicError(f"Invalid response: {e}") from e
        resp = data.get("subsonic-response", {})
        if resp.get("status") != "ok":
            error = resp.get("error", {})
            raise (NotFound if error.get("code") == 70 else ServerError)(
                error.get("message", "Unknown server error"))
        return resp

    # -- API ---------------------------------------------------------------

    def ping(self) -> None:
        self._get("ping")

    def libraries(self) -> list[Library]:
        folders = self._get("getMusicFolders").get("musicFolders", {}).get("musicFolder", [])
        return [Library(id=str(f["id"]), name=f.get("name", "")) for f in folders]

    def artists(self, library_id: str | None = None) -> list[Artist]:
        indexes = self._get("getArtists", musicFolderId=library_id).get("artists", {}).get("index", [])
        return [_artist(a) for idx in indexes for a in idx.get("artist", [])]

    def artist_albums(self, artist_id: str) -> list[Album]:
        albums = self._get("getArtist", id=artist_id).get("artist", {}).get("album", [])
        return sorted((_album(a) for a in albums), key=lambda a: (a.year, a.name))

    def albums(self, library_id: str | None = None, page_size: int = 500) -> Iterator[list[Album]]:
        """Yield all albums alphabetically, one page at a time."""
        offset = 0
        while True:
            page = self._get("getAlbumList2", type="alphabeticalByName", size=page_size,
                             offset=offset, musicFolderId=library_id)
            items = page.get("albumList2", {}).get("album", [])
            if items:
                yield [_album(a) for a in items]
            if len(items) < page_size:
                return
            offset += page_size

    def album_songs(self, album_id: str) -> list[Song]:
        return [_song(s) for s in self._get("getAlbum", id=album_id).get("album", {}).get("song", [])]

    def songs(self, library_id: str | None = None, page_size: int = 500) -> Iterator[list[Song]]:
        """Yield all songs, one page at a time (Navidrome accepts an empty search3 query)."""
        offset = 0
        while True:
            page = self._get("search3", query="", artistCount=0, albumCount=0,
                             songCount=page_size, songOffset=offset, musicFolderId=library_id)
            items = page.get("searchResult3", {}).get("song", [])
            if items:
                yield [_song(s) for s in items]
            if len(items) < page_size:
                return
            offset += page_size

    def playlists(self) -> list[Playlist]:
        items = self._get("getPlaylists").get("playlists", {}).get("playlist", [])
        return [_playlist(p) for p in items]

    def playlist_songs(self, playlist_id: str) -> list[Song]:
        entries = self._get("getPlaylist", id=playlist_id).get("playlist", {}).get("entry", [])
        return [_song(s) for s in entries]

    def create_playlist(self, name: str, song_ids: list[str]) -> str:
        """Create a playlist holding `song_ids`; returns its id."""
        playlist = self._get("createPlaylist", name=name, songId=song_ids[:PLAYLIST_BATCH]).get("playlist")
        if not playlist:  # answered since API 1.14 (Navidrome does)
            raise SubsonicError("The server did not return the new playlist")
        playlist_id = str(playlist["id"])
        self._add(playlist_id, song_ids[PLAYLIST_BATCH:])
        return playlist_id

    def add_to_playlist(self, playlist_id: str, song_ids: list[str]) -> int:
        """Append the songs not already in the playlist (in order, once); returns how many."""
        present = {s.id for s in self.playlist_songs(playlist_id)}
        new = [i for i in dict.fromkeys(song_ids) if i not in present]
        self._add(playlist_id, new)
        return len(new)

    def _add(self, playlist_id: str, song_ids: list[str]) -> None:
        for start in range(0, len(song_ids), PLAYLIST_BATCH):
            self._get("updatePlaylist", playlistId=playlist_id,
                      songIdToAdd=song_ids[start:start + PLAYLIST_BATCH])

    def remove_from_playlist(self, playlist_id: str, index: int, song_id: str) -> None:
        """Remove the entry at `index`, which should be `song_id`.

        The server removes by position: if the playlist changed since it was shown, the song's
        first occurrence is removed instead of whatever is now at `index`.
        """
        ids = [s.id for s in self.playlist_songs(playlist_id)]
        if not (0 <= index < len(ids) and ids[index] == song_id):
            if song_id not in ids:
                raise SubsonicError("The song is no longer in this playlist")
            index = ids.index(song_id)
        self._get("updatePlaylist", playlistId=playlist_id, songIndexToRemove=index)

    def delete_playlist(self, playlist_id: str) -> None:
        self._get("deletePlaylist", id=playlist_id)

    # -- playback reporting (see reporting.py) -----------------------------------------

    def supports(self, extension: str, version: int = 1) -> bool:
        """Whether the server has this OpenSubsonic extension (False on a plain Subsonic server)."""
        try:
            found = self._get("getOpenSubsonicExtensions").get("openSubsonicExtensions", [])
        except ServerError:  # unknown endpoint; a network failure raises: ask again next time
            return False
        return any(e.get("name") == extension and version in e.get("versions", []) for e in found)

    def report_playback(self, song_id: str, position_ms: int, state: str) -> None:
        """OpenSubsonic playbackReport: `state` is starting, playing, paused or stopped. The server
        shows it in Now Playing and counts the play itself."""
        self._get("reportPlayback", mediaId=song_id, mediaType="song", positionMs=position_ms, state=state)

    def scrobble(self, song_id: str, submission: bool, time_ms: int | None = None) -> None:
        """Classic reporting: "now playing" (submission=False), or a play listened to (counted,
        forwarded to Last.fm/ListenBrainz), started at `time_ms` (ms since the epoch)."""
        self._get("scrobble", id=song_id, submission=str(submission).lower(), time=time_ms)

    # -- liked ("starred") items -------------------------------------------------

    def starred(self, library_id: str | None = None) -> Starred:
        found = self._get("getStarred2", musicFolderId=library_id).get("starred2", {})
        return Starred(artists=[_artist(a) for a in found.get("artist", [])],
                       albums=[_album(a) for a in found.get("album", [])],
                       songs=[_song(s) for s in found.get("song", [])])

    def star(self, kind: str, item_id: str, on: bool = True) -> None:
        """Like (or unlike, with on=False) a song, album or artist."""
        self._get("star" if on else "unstar", **{_STAR_PARAMS[kind]: item_id})

    def stream_url(self, song_id: str, fmt: str | None = None, max_bit_rate: int | None = None) -> str:
        """URL of the song's audio stream: as configured on the server by default; `fmt="raw"` for
        the original file (seekable with Range requests), or a format to transcode to."""
        return self._url("stream", {"id": song_id, "format": fmt, "maxBitRate": max_bit_rate})

    def download(self, song_id: str, dest: Path) -> None:
        """Save the song's original file (not transcoded) to `dest`, in chunks."""
        try:
            with urllib.request.urlopen(self._url("download", {"id": song_id}), timeout=self.timeout) as r:
                if r.headers.get_content_type() in ("application/json", "text/xml"):
                    resp = json.load(r).get("subsonic-response", {})
                    raise SubsonicError(resp.get("error", {}).get("message", "Download failed"))
                with open(dest, "wb") as f:
                    shutil.copyfileobj(r, f, 1 << 20)
        except urllib.error.URLError as e:
            raise SubsonicError(f"Connection failed: {e.reason}") from e
        except (ValueError, http.client.HTTPException) as e:
            raise SubsonicError(f"Download failed: {e}") from e

    def cover_art(self, cover_id: str, size: int = 512) -> bytes:
        """Cover image bytes."""
        try:
            with urllib.request.urlopen(self.cover_art_url(cover_id, size), timeout=self.timeout) as r:
                if not r.headers.get_content_type().startswith("image/"):
                    raise NoCoverArt(f"No cover art for {cover_id}")
                return r.read()
        except urllib.error.URLError as e:
            raise SubsonicError(f"Connection failed: {e.reason}") from e
        except http.client.HTTPException as e:
            raise SubsonicError(f"Invalid response: {e}") from e

    def cover_art_url(self, cover_id: str, size: int = 128) -> str:
        if not cover_id:
            return ""
        return self._url("getCoverArt", {"id": cover_id, "size": size}, salt=self._media_salt)

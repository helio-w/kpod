"""A small fake Navidrome (Subsonic API) server for tests, run in a thread."""

import hashlib
import io
import json
import re
import threading
import time
import shutil
import struct
import subprocess
import wave
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

USER, PASSWORD = "me", "secret"


def _png(width: int = 4, height: int = 4) -> bytes:
    """A valid solid-colour RGB PNG."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    rows = b"".join(b"\x00" + b"\x3d\xae\xe9" * width for _ in range(height))
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows))
            + chunk(b"IEND", b""))


PNG = _png()
SUFFIXES_2 = ("flac", "mp3", "opus")  # library 2: one song per format
_audio: dict[str, bytes] = {}


def audio(suffix: str) -> bytes:
    """1 s of silence in the given format (generated with ffmpeg, cached)."""
    if suffix not in _audio:
        if not shutil.which("ffmpeg"):
            raise RuntimeError("ffmpeg is needed to serve downloads")
        _audio[suffix] = subprocess.run(
            ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
             "-t", "1", "-f", {"flac": "flac", "mp3": "mp3", "opus": "ogg"}[suffix], "-"],
            check=True, capture_output=True).stdout
    return _audio[suffix]


def _silent_wav(seconds: float = 1.0) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x00" * int(8000 * seconds))
    return buf.getvalue()


class FakeSubsonic:
    """Two libraries: "1" (Main, `songs_main` songs) and "2" (Podcasts, 3 songs)."""

    def __init__(self, songs_main: int = 1200):
        self.libraries = {"1": "Main", "2": "Podcasts"}
        self.songs = {
            lib: [
                {"id": f"s{lib}-{i}", "title": f"Song {i}", "artist": f"Artist {lib}",
                 "album": f"Album {lib}", "track": i + 1, "duration": 200 + i,
                 "coverArt": f"al{lib}", "suffix": "flac" if lib == "1" else SUFFIXES_2[i],
                 "bitRate": 900,
                 "samplingRate": 44100, "bitDepth": 16}
                for i in range(songs_main if lib == "1" else 3)
            ]
            for lib in self.libraries
        }
        self.requests: list[tuple[str, dict]] = []
        self.download_delay = 0.0  # seconds, to observe parallel downloads
        self.downloading = self.max_downloading = 0
        self._lock = threading.Lock()
        self.wav = _silent_wav()
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def start(self) -> "FakeSubsonic":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def calls(self, endpoint: str) -> list[dict]:
        return [q for e, q in self.requests if e == endpoint]

    # -- responses -------------------------------------------------------------

    def _album(self, lib: str) -> dict:
        return {"id": f"al{lib}", "name": f"Album {lib}", "artist": f"Artist {lib}", "year": 2020,
                "songCount": len(self.songs[lib]), "coverArt": f"al{lib}"}

    def respond(self, endpoint: str, q: dict) -> dict:
        libs = [q["musicFolderId"]] if q.get("musicFolderId") else list(self.libraries)
        r: dict = {}
        match endpoint:
            case "ping":
                pass
            case "getMusicFolders":
                r["musicFolders"] = {"musicFolder": [{"id": int(k), "name": v}
                                                     for k, v in self.libraries.items()]}
            case "getArtists":
                r["artists"] = {"index": [{"name": "A", "artist": [
                    {"id": f"ar{lib}", "name": f"Artist {lib}", "albumCount": 1} for lib in libs]}]}
            case "getArtist":
                r["artist"] = {"album": [self._album(q["id"].removeprefix("ar"))]}
            case "getAlbumList2":
                albums = [self._album(lib) for lib in libs]
                off, size = int(q["offset"]), int(q["size"])
                r["albumList2"] = {"album": albums[off:off + size]}
            case "getAlbum":
                r["album"] = {"song": self.songs[q["id"].removeprefix("al")]}
            case "search3":
                songs = [s for lib in libs for s in self.songs[lib]]
                off, size = int(q["songOffset"]), int(q["songCount"])
                r["searchResult3"] = {"song": songs[off:off + size]}
            case "getPlaylists":
                r["playlists"] = {"playlist": [{"id": "p1", "name": "Faves", "owner": USER,
                                                "songCount": 3, "duration": 600}]}
            case "getPlaylist":
                r["playlist"] = {"entry": self.songs["2"]}
            case _:
                return {"status": "failed", "error": {"code": 0, "message": f"Unknown {endpoint}"}}
        return {"status": "ok", "version": "1.16.1", **r}

    def _handler(self):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                url = urlparse(self.path)
                q = {k: v[0] for k, v in parse_qs(url.query, keep_blank_values=True).items()}
                endpoint = url.path.rsplit("/", 1)[-1]
                fake.requests.append((endpoint, q))
                token = hashlib.md5((PASSWORD + q.get("s", "")).encode()).hexdigest()
                if q.get("u") != USER or q.get("t") != token:
                    return self._json({"status": "failed",
                                       "error": {"code": 40, "message": "Wrong username or password"}})
                if endpoint == "getCoverArt" and q.get("id", "").startswith("al"):
                    return self._raw(PNG, "image/png")
                if endpoint == "stream":
                    return self._ranged(fake.wav, "audio/wav")
                if endpoint == "download":
                    song = next((s for songs in fake.songs.values() for s in songs if s["id"] == q["id"]),
                                None)
                    if song is None:
                        return self._json({"status": "failed", "error": {"code": 70, "message": "Not found"}})
                    with fake._lock:
                        fake.downloading += 1
                        fake.max_downloading = max(fake.max_downloading, fake.downloading)
                    try:
                        time.sleep(fake.download_delay)
                        return self._raw(audio(song["suffix"]), f"audio/{song['suffix']}")
                    finally:
                        with fake._lock:
                            fake.downloading -= 1
                return self._json(fake.respond(endpoint, q))

            def do_HEAD(self):
                self._head_only = True
                self.do_GET()

            def _ranged(self, data: bytes, content_type: str):
                """Like Navidrome for untranscoded files: honours "Range: bytes=a-b"."""
                match = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
                if not match:
                    return self._raw(data, content_type, extra={"Accept-Ranges": "bytes"})
                start = int(match[1])
                end = min(int(match[2] or len(data) - 1), len(data) - 1)
                headers = {"Accept-Ranges": "bytes", "Content-Range": f"bytes {start}-{end}/{len(data)}"}
                return self._raw(data[start:end + 1], content_type, 206, headers)

            def _json(self, body):
                self._raw(json.dumps({"subsonic-response": body}).encode(), "application/json")

            def _raw(self, data: bytes, content_type: str, status: int = 200, extra: dict | None = None):
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                for name, value in (extra or {}).items():
                    self.send_header(name, value)
                self.end_headers()
                if getattr(self, "_head_only", False):
                    return
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def log_message(self, *args):
                pass

        return Handler

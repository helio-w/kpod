"""Serve songs and covers to a Cast device on the LAN, without handing it Navidrome URLs.

Navidrome URLs carry the auth token, and the server may not even be reachable from the
device (VPN). The Cast device instead gets `http://<LAN address>:<port>/s/<random token>`;
the proxy forwards each request to Navidrome, `Range` included (the device seeks with it),
and relays the answer. Only the last few published URLs are served.
"""

import http.client
import logging
import secrets
import shutil
import socket
import threading
import urllib.error
import urllib.request
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .subsonic import Song

log = logging.getLogger(__name__)

# What the Default Media Receiver plays: suffix -> MIME type.
CAST_TYPES = {"mp3": "audio/mpeg", "flac": "audio/flac", "m4a": "audio/mp4", "aac": "audio/aac",
              "mp4": "audio/mp4", "ogg": "audio/ogg", "oga": "audio/ogg", "opus": "audio/ogg",
              "wav": "audio/wav", "webm": "audio/webm"}
CAST_MAX_RATE = 96000  # Hz (FLAC up to 96 kHz / 24 bit)
ALAC_MIN_KBPS = 400  # an m4a above this is lossless (ALAC), which Cast doesn't decode
TRANSCODE = ("mp3", 320)  # format and kbps asked from Navidrome for anything else
PORT = 45770  # fixed, so a firewall can allow it (falls back to a random port if taken)
RELAYED = ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges", "Last-Modified")


def cast_stream(song: Song) -> tuple[str, int | None, str]:
    """(format for `stream_url`, max kbps or None, MIME type) of a song for a Cast device:
    the original file if the device plays it, else an MP3 transcoded by Navidrome."""
    suffix = song.suffix.lower()
    mime = CAST_TYPES.get(suffix)
    alac = suffix == "m4a" and song.bit_rate > ALAC_MIN_KBPS
    if mime and not alac and song.sampling_rate <= CAST_MAX_RATE:
        return "raw", None, mime
    return TRANSCODE[0], TRANSCODE[1], "audio/mpeg"


def lan_address(device_host: str, port: int = 8009) -> str:
    """The local address the device can reach us on: the one routing to it (no packet is sent)."""
    family = socket.AF_INET6 if ":" in device_host else socket.AF_INET
    with socket.socket(family, socket.SOCK_DGRAM) as s:
        s.connect((device_host, port))
        return s.getsockname()[0]


class StreamProxy:
    KEEP = 8  # published URLs still served (current song, its cover, a few previous ones)

    def __init__(self, host: str, port: int = PORT, timeout: float = 30):
        self.timeout = timeout
        self._routes: OrderedDict[str, tuple[str, str | None]] = OrderedDict()  # token -> (url, mime)
        self._lock = threading.Lock()
        try:
            self._server = ThreadingHTTPServer((host, port), self._handler())
        except OSError as e:  # in use (another Kpod?): a firewall rule for PORT won't cover this one
            log.warning("cast proxy: port %s unavailable (%s), using a random port", port, e)
            self._server = ThreadingHTTPServer((host, 0), self._handler())
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, name="kpod-cast-proxy",
                                        daemon=True)
        self._thread.start()

    @property
    def base_url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{f'[{host}]' if ':' in host else host}:{port}"

    def publish(self, upstream: str, mime: str | None = None) -> str:
        """A URL for the device that serves `upstream` (with `mime` as Content-Type if given)."""
        token = secrets.token_urlsafe(16)
        with self._lock:
            self._routes[token] = (upstream, mime)
            while len(self._routes) > self.KEEP:
                self._routes.popitem(last=False)
        return f"{self.base_url}/s/{token}"

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def _route(self, path: str) -> tuple[str, str | None] | None:
        token = path.removeprefix("/s/")
        with self._lock:
            return self._routes.get(token) if path.startswith("/s/") else None

    def _handler(self):
        proxy = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self):
                self._forward(body=True)

            def do_HEAD(self):
                self._forward(body=False)

            def _forward(self, body: bool):
                route = proxy._route(self.path.split("?", 1)[0])
                log.debug("cast proxy: %s %s Range=%s from %s%s", self.command, self.path[:12],
                          self.headers.get("Range"), self.client_address[0], "" if route else " (unknown)")
                if route is None:
                    return self._fail(404)
                upstream, mime = route
                request = urllib.request.Request(upstream, method="GET" if body else "HEAD")
                if rng := self.headers.get("Range"):
                    request.add_header("Range", rng)
                try:
                    response = urllib.request.urlopen(request, timeout=proxy.timeout)
                except urllib.error.HTTPError as e:  # e.g. 416 for a range past the end
                    return self._fail(e.code)
                except (urllib.error.URLError, http.client.HTTPException, OSError) as e:
                    log.warning("cast proxy: %s", e)
                    return self._fail(502)
                with response:
                    log.debug("cast proxy: -> %s %s, %s bytes", response.status,
                              response.headers.get("Content-Type"), response.headers.get("Content-Length"))
                    self.send_response(response.status)
                    for name in RELAYED:
                        if value := response.headers.get(name):
                            self.send_header(name, mime if name == "Content-Type" and mime else value)
                    self.send_header("Access-Control-Allow-Origin", "*")
                    if not response.headers.get("Content-Length"):
                        self.send_header("Connection", "close")
                        self.close_connection = True
                    self.end_headers()
                    if body:
                        try:
                            shutil.copyfileobj(response, self.wfile, 64 << 10)
                        except (OSError, http.client.HTTPException):
                            self.close_connection = True  # the device stopped reading (seek, next)

            def _fail(self, status: int):
                self.send_response(status)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args):
                pass

        return Handler

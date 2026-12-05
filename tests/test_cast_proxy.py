"""Cast proxy: tokenized URLs relaying Navidrome streams (Range included), format choice."""

import urllib.error
import urllib.request

import pytest

from kpod.backend import Song
from kpod.backend.cast_proxy import StreamProxy, cast_stream, lan_address


@pytest.fixture
def proxy():
    p = StreamProxy("127.0.0.1")
    yield p
    p.close()


def fetch(url: str, method: str = "GET", headers: dict | None = None):
    request = urllib.request.Request(url, method=method, headers=headers or {})
    with urllib.request.urlopen(request, timeout=5) as r:
        return r.status, dict(r.headers), r.read()


def song(suffix="flac", bit_rate=900, rate=44100) -> Song:
    return Song("s1", "T", "A", "B", 1, 1, "al1", suffix, bit_rate, rate, 16)


def test_full_and_ranged_get(client, server, proxy):
    upstream = client.stream_url("s1-0", "raw")
    url = proxy.publish(upstream, "audio/flac")
    assert url.startswith("http://127.0.0.1:") and "/s/" in url
    assert "t=" not in url and "u=" not in url  # no credentials for the device
    status, headers, data = fetch(url)
    assert status == 200 and headers["Content-Type"] == "audio/flac" and data == server.wav
    assert headers["Accept-Ranges"] == "bytes"
    status, headers, data = fetch(url, headers={"Range": "bytes=100-199"})
    assert status == 206 and data == server.wav[100:200]
    assert headers["Content-Range"] == f"bytes 100-199/{len(server.wav)}"
    status, headers, data = fetch(url, "HEAD")
    assert status == 200 and data == b"" and headers["Content-Length"] == str(len(server.wav))
    assert server.calls("stream")[-1]["format"] == "raw"


def test_unknown_and_expired_tokens(client, proxy):
    with pytest.raises(urllib.error.HTTPError) as e:
        fetch(proxy.base_url + "/s/nope")
    assert e.value.code == 404
    first = proxy.publish(client.stream_url("s1-0"))
    for _ in range(StreamProxy.KEEP):
        proxy.publish(client.stream_url("s1-1"))
    with pytest.raises(urllib.error.HTTPError):
        fetch(first)


def test_upstream_down(proxy):
    url = proxy.publish("http://127.0.0.1:9/rest/stream")
    with pytest.raises(urllib.error.HTTPError) as e:
        fetch(url)
    assert e.value.code == 502


def test_cast_stream_formats():
    assert cast_stream(song("flac")) == ("raw", None, "audio/flac")
    assert cast_stream(song("mp3", 320)) == ("raw", None, "audio/mpeg")
    assert cast_stream(song("m4a", 256)) == ("raw", None, "audio/mp4")  # AAC
    assert cast_stream(song("m4a", 900)) == ("mp3", 320, "audio/mpeg")  # ALAC
    assert cast_stream(song("flac", rate=192000)) == ("mp3", 320, "audio/mpeg")
    assert cast_stream(song("ape")) == ("mp3", 320, "audio/mpeg")
    assert cast_stream(song("opus", 128)) == ("raw", None, "audio/ogg")


def test_port_taken_falls_back_to_a_random_one():
    first = StreamProxy("127.0.0.1", port=0)
    taken = int(first.base_url.rsplit(":", 1)[1])
    second = StreamProxy("127.0.0.1", port=taken)
    try:
        assert first.base_url.endswith(f":{taken}") and not second.base_url.endswith(f":{taken}")
    finally:
        first.close()
        second.close()


def test_lan_address():
    assert lan_address("127.0.0.1") == "127.0.0.1"

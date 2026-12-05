"""SubsonicClient against the fake server: auth, parsing, paging, libraries."""

import hashlib
from urllib.parse import parse_qs, urlparse

import pytest

from fake_server import PASSWORD, USER
from kpod.backend import Album, Library, Song, SubsonicClient, SubsonicError


def test_ping_and_token_auth(client, server):
    client.ping()
    q = server.calls("ping")[0]
    assert q["u"] == USER and "p" not in q  # never the clear password
    assert q["t"] == hashlib.md5((PASSWORD + q["s"]).encode()).hexdigest()


def test_wrong_password(server):
    with pytest.raises(SubsonicError, match="Wrong username or password"):
        SubsonicClient(server.url, USER, "nope").ping()


def test_connection_failure():
    with pytest.raises(SubsonicError, match="Connection failed"):
        SubsonicClient("http://127.0.0.1:9", USER, PASSWORD, timeout=2).ping()


def test_trailing_slash_is_stripped(server):
    assert SubsonicClient(server.url + "/", USER, PASSWORD).url == server.url


def test_libraries(client):
    assert client.libraries() == [Library("1", "Main"), Library("2", "Podcasts")]


def test_artists_filtered_by_library(client, server):
    assert [a.name for a in client.artists()] == ["Artist 1", "Artist 2"]
    assert [a.id for a in client.artists("2")] == ["ar2"]
    assert server.calls("getArtists")[-1]["musicFolderId"] == "2"
    assert "musicFolderId" not in server.calls("getArtists")[0]  # None is not sent


def test_albums_and_details(client):
    pages = list(client.albums())
    assert [a.name for page in pages for a in page] == ["Album 1", "Album 2"]
    assert client.artist_albums("ar1") == [Album("al1", "Album 1", "Artist 1", 2020, 1200, "al1")]
    songs = client.album_songs("al2")
    assert len(songs) == 3 and isinstance(songs[0], Song)
    assert songs[0].suffix == "flac" and songs[0].bit_depth == 16


def test_songs_are_paged(client, server):
    pages = list(client.songs("1", page_size=500))
    assert [len(p) for p in pages] == [500, 500, 200]
    assert [q["songOffset"] for q in server.calls("search3")] == ["0", "500", "1000"]
    assert server.calls("search3")[0]["query"] == ""


def test_exact_multiple_page_size_stops_on_empty_page(client):
    assert [len(p) for p in client.songs("2", page_size=3)] == [3]


def test_playlists(client):
    (playlist,) = client.playlists()
    assert (playlist.id, playlist.name, playlist.owner, playlist.song_count) == ("p1", "Faves", USER, 3)
    assert [s.id for s in client.playlist_songs("p1")] == ["s2-0", "s2-1", "s2-2"]


def test_cover_urls_share_a_salt_but_api_calls_do_not(client, server):
    assert client.cover_art_url("al1") == client.cover_art_url("al1")
    assert client.cover_art_url("") == ""
    client.ping()
    client.ping()
    assert server.calls("ping")[0]["s"] != server.calls("ping")[1]["s"]


def test_cover_art(client):
    assert client.cover_art("al1").startswith(b"\x89PNG")
    with pytest.raises(SubsonicError):
        client.cover_art("unknown")  # JSON error, not an image


def test_stream_url(client):
    q = parse_qs(urlparse(client.stream_url("s1-0")).query)
    assert q["id"] == ["s1-0"] and q["u"] == [USER]

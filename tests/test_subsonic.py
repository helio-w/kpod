"""SubsonicClient against the fake server: auth, parsing, paging, libraries."""

import hashlib
from urllib.parse import parse_qs, urlparse

import pytest

from fake_server import PASSWORD, USER
from kpod.backend import Album, Library, NotFound, Song, Starred, SubsonicClient, SubsonicError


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


def test_create_playlist(client, server):
    playlist_id = client.create_playlist("New", ["s2-1", "s2-0"])
    assert server.playlists[playlist_id] == {"name": "New", "owner": USER, "songs": ["s2-1", "s2-0"]}
    assert [p.name for p in client.playlists()] == ["Faves", "New"]


def test_create_big_playlist_in_batches(client, server):
    ids = [f"s1-{i}" for i in range(250)]
    playlist_id = client.create_playlist("Big", ids)
    assert server.playlists[playlist_id]["songs"] == ids
    assert len(server.calls("createPlaylist")) == 1 and len(server.calls("updatePlaylist")) == 2


def test_add_to_playlist_skips_songs_already_there(client, server):
    assert client.add_to_playlist("p1", ["s2-1", "s1-0", "s1-0", "s1-1"]) == 2
    assert server.playlists["p1"]["songs"] == ["s2-0", "s2-1", "s2-2", "s1-0", "s1-1"]
    assert client.add_to_playlist("p1", ["s2-0"]) == 0


def test_remove_from_playlist_by_index(client, server):
    server.playlists["p1"]["songs"] = ["s2-0", "s2-1", "s2-0"]
    client.remove_from_playlist("p1", 2, "s2-0")  # the second occurrence, not the first
    assert server.playlists["p1"]["songs"] == ["s2-0", "s2-1"]


def test_remove_from_a_playlist_that_changed(client, server):
    server.playlists["p1"]["songs"] = ["s2-2", "s2-1"]  # edited elsewhere since it was shown
    client.remove_from_playlist("p1", 0, "s2-1")
    assert server.playlists["p1"]["songs"] == ["s2-2"]
    with pytest.raises(SubsonicError, match="no longer"):
        client.remove_from_playlist("p1", 0, "s2-0")
    assert server.playlists["p1"]["songs"] == ["s2-2"]


def test_delete_playlist(client, server):
    client.delete_playlist("p1")
    assert client.playlists() == []
    with pytest.raises(NotFound):
        client.playlist_songs("p1")
    with pytest.raises(NotFound):
        client.delete_playlist("p1")


def test_playback_reporting_calls(client, server):
    assert client.supports("playbackReport") and not client.supports("transcodeOffset")
    server.extensions = []
    assert not client.supports("playbackReport")
    server.failing.add("getOpenSubsonicExtensions")  # a plain Subsonic server
    assert not client.supports("playbackReport")
    client.report_playback("s2-1", 1500, "playing")
    q = server.calls("reportPlayback")[0]
    assert (q["mediaId"], q["mediaType"], q["positionMs"], q["state"]) == ("s2-1", "song", "1500", "playing")
    client.scrobble("s2-1", submission=False)
    client.scrobble("s2-1", submission=True, time_ms=123)
    assert [(q["submission"], q.get("time")) for q in server.calls("scrobble")] == [("false", None), ("true", "123")]


def test_star_and_unstar(client, server):
    assert client.starred() == Starred([], [], [])
    client.star("song", "s2-1")
    client.star("album", "al1")
    client.star("artist", "ar2")
    assert server.calls("star")[1]["albumId"] == "al1" and server.calls("star")[2]["artistId"] == "ar2"
    starred = client.starred()
    assert ([a.id for a in starred.artists], [a.id for a in starred.albums], [s.id for s in starred.songs]) \
        == (["ar2"], ["al1"], ["s2-1"])
    assert client.starred("2").albums == [] and server.calls("getStarred2")[-1]["musicFolderId"] == "2"
    client.star("song", "s2-1", on=False)
    assert client.starred().songs == []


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

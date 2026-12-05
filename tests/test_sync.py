"""Syncing to a plain USB drive and to an iPod (tmp dirs), from the fake server."""

import json
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

import pytest

from kpod.backend import Device, DeviceSettings, Pin, make_plan, sync_device
from kpod.backend import gpod
from kpod.backend.sync import output, safe_name
from kpod.backend.subsonic import Song

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")

ALBUM2 = Pin("album", "al2", "Album 2", "al2")  # flac, mp3, opus
PLAYLIST = Pin("playlist", "p1", "Faves", "")  # same songs as Album 2
ARTIST1 = Pin("artist", "ar1", "Artist 1", "")  # 1200 flac songs


def song(suffix: str, rate: int = 44100) -> Song:
    return Song("s", "T", "A", "B", 1, 1, "", suffix, 900, rate, 16)


def codec(path: Path) -> str:
    return subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                           "stream=codec_name", "-of", "csv=p=0", str(path)],
                          capture_output=True, text=True, check=True).stdout.strip()


def files(root: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())


@pytest.fixture
def stick(tmp_path):
    (tmp_path / "stick").mkdir()
    return Device("u1", "Stick", str(tmp_path / "stick"), "usb")


@pytest.fixture
def no_temp_leftovers(tmp_path, monkeypatch):
    """Point the sync's temp dir somewhere we can inspect."""
    temp = tmp_path / "localtmp"
    temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    yield
    assert list(temp.iterdir()) == []


def test_output_policy():
    assert output(song("flac"), "original", "usb") == (None, "flac")
    assert output(song("flac"), "alac", "ipod") == ("alac", "m4a")
    assert output(song("mp3"), "alac", "ipod") == (None, "mp3")
    assert output(song("opus"), "alac", "ipod") == ("aac", "m4a")  # the iPod can't play Opus
    assert output(song("opus"), "mp3_320", "usb") == (None, "opus")  # lossy is never re-encoded
    assert output(song("flac"), "mp3_320", "usb") == ("mp3", "mp3")


def test_safe_name():
    assert safe_name('AC/DC: "Back" in Black?. ') == "AC_DC_ _Back_ in Black_"
    assert safe_name("...") == "_"


def test_usb_sync(client, stick, no_temp_leftovers):
    root = Path(stick.mount)
    result = sync_device(stick, client, DeviceSettings("original", [ALBUM2, PLAYLIST]))
    assert (result.added, result.removed, result.failed) == (3, 0, [])
    assert files(root) == [".kpod/manifest.json", "Music/Artist 2/Album 2/01 Song 0.flac",
                           "Music/Artist 2/Album 2/02 Song 1.mp3", "Music/Artist 2/Album 2/03 Song 2.opus",
                           "Playlists/Faves.m3u8"]
    playlist = (root / "Playlists/Faves.m3u8").read_text().splitlines()
    assert playlist[1] == "../Music/Artist 2/Album 2/01 Song 0.flac"

    again = sync_device(stick, client, DeviceSettings("original", [ALBUM2, PLAYLIST]))
    assert (again.added, again.removed) == (0, 0)

    flac = sync_device(stick, client, DeviceSettings("mp3_320", [ALBUM2]))  # only the FLAC is converted again
    assert (flac.added, flac.removed) == (1, 0)
    assert codec(root / "Music/Artist 2/Album 2/01 Song 0.mp3") == "mp3"
    assert not (root / "Playlists").exists() or files(root / "Playlists") == []

    gone = sync_device(stick, client, DeviceSettings("mp3_320", []))
    assert gone.removed == 3 and files(root) == [".kpod/manifest.json"]
    assert not (root / "Music/Artist 2").exists()


def test_plan(client, stick):
    plan = make_plan(stick, client, DeviceSettings("original", [ALBUM2, PLAYLIST]))
    assert [s.id for s in plan.add] == ["s2-0", "s2-1", "s2-2"]  # deduplicated
    assert plan.playlists == {"Faves": ["s2-0", "s2-1", "s2-2"]} and plan.remove == []


def test_cancel_keeps_a_valid_manifest(client, stick, monkeypatch):
    monkeypatch.setattr("kpod.backend.sync.CHECKPOINT", 2)
    cancel = threading.Event()

    def progress(done, total, text):
        if done == 5:
            cancel.set()

    result = sync_device(stick, client, DeviceSettings("original", [ARTIST1]), progress, cancel)
    assert result.cancelled and result.added == 5
    manifest = json.loads((Path(stick.mount) / ".kpod/manifest.json").read_text())
    assert len(manifest["songs"]) == 5
    assert all((Path(stick.mount) / e["path"]).exists() for e in manifest["songs"].values())


def test_failed_download_is_reported(client, stick, server):
    server.songs["2"][1]["suffix"] = "xyz"  # the fake server can't produce it: HTTP 500
    result = sync_device(stick, client, DeviceSettings("original", [ALBUM2]))
    assert result.added == 2 and len(result.failed) == 1 and result.failed[0].startswith("Song 1:")
    assert sync_device(stick, client, DeviceSettings("original", [ALBUM2])).failed  # retried on the next sync


@pytest.mark.skipif(not gpod.available(), reason="libgpod not installed")
def test_ipod_sync(client, tmp_path, no_temp_leftovers):
    mount = tmp_path / "ipod"
    (mount / "iPod_Control/Device").mkdir(parents=True)
    (mount / "iPod_Control/Device/SysInfo").write_text(
        "ModelNumStr: xC297\nFirewireGuid: 0x000A270021414D71\n")
    ipod = Device("u2", "iPod", str(mount), "ipod")

    result = sync_device(ipod, client, DeviceSettings("alac", [ALBUM2, PLAYLIST]))
    assert (result.added, result.failed) == (3, [])
    with gpod.IpodDatabase(mount) as db:
        tracks = {t.contents.track_nr: db.ipod_path(t) for t in db.tracks()}
        assert db.playlists() == {"Faves": [tracks[1], tracks[2], tracks[3]]}
        local = {n: mount / p.lstrip(":").replace(":", "/") for n, p in tracks.items()}
    assert [codec(local[n]) for n in (1, 2, 3)] == ["alac", "mp3", "aac"]  # flac, mp3, opus sources

    stray = sync_device(ipod, client, DeviceSettings("alac", []))  # Kpod owns the device
    assert stray.removed == 3 and not any(p.exists() for p in local.values())
    with gpod.IpodDatabase(mount) as db:
        assert db.tracks() == [] and db.playlists() == {}


def test_whole_library(client, stick, server):
    settings = DeviceSettings("original", [PLAYLIST], library="2")
    plan = make_plan(stick, client, settings)
    assert [s.id for s in plan.add] == ["s2-0", "s2-1", "s2-2"] and list(plan.playlists) == ["Faves"]
    assert server.calls("search3")[-1]["musicFolderId"] == "2"
    assert len(make_plan(stick, client, DeviceSettings("original", [ALBUM2], library="")).add) == 1203


@pytest.mark.parametrize("parallel", [1, 4])
def test_parallel_downloads_keep_order(client, stick, server, no_temp_leftovers, parallel):
    server.songs["1"] = server.songs["1"][:30]
    server.download_delay = 0.05
    seen = []
    result = sync_device(stick, client, DeviceSettings("mp3_320", [ARTIST1], parallel=parallel),
                         lambda done, total, text: seen.append(text))
    assert (result.added, result.failed) == (30, [])
    assert seen[1:-1] == [f"Artist 1 — Song {i}" for i in range(30)]  # written in order
    assert server.max_downloading == parallel


def test_cancel_with_parallel_downloads(client, stick, no_temp_leftovers):
    cancel = threading.Event()

    def progress(done, total, text):
        if done == 10:
            cancel.set()

    result = sync_device(stick, client, DeviceSettings("original", [ARTIST1], parallel=8), progress, cancel)
    assert result.cancelled and result.added == 10
    manifest = json.loads((Path(stick.mount) / ".kpod/manifest.json").read_text())
    assert len(manifest["songs"]) == 10

"""libgpod binding: struct layout against the C header, and a database round trip."""

import shutil
import subprocess
from pathlib import Path

import pytest

from kpod.backend import gpod

pytestmark = pytest.mark.skipif(not gpod.available(), reason="libgpod not installed")

PROGRAM = r"""
#include <stddef.h>
#include <stdio.h>
#include <gpod/itdb.h>
#define T(f) printf("Track.%s %zu\n", #f, offsetof(Itdb_Track, f));
int main(void) {
  T(title) T(ipod_path) T(albumartist) T(id) T(size) T(tracklen) T(track_nr) T(bitrate) T(samplerate)
  T(year) T(time_added) T(transferred) T(dbid) T(samplerate2) T(has_artwork) T(dbid2) T(samplecount)
  T(mediatype)
  printf("Playlist.name %zu\nPlaylist.members %zu\n", offsetof(Itdb_Playlist, name),
         offsetof(Itdb_Playlist, members));
  printf("Database.tracks %zu\nDatabase.playlists %zu\n", offsetof(Itdb_iTunesDB, tracks),
         offsetof(Itdb_iTunesDB, playlists));
  return 0;
}
"""


@pytest.mark.skipif(not (shutil.which("cc") and shutil.which("pkg-config")), reason="no C compiler")
def test_struct_offsets_match_header(tmp_path):
    flags = subprocess.run(["pkg-config", "--cflags", "libgpod-1.0"], capture_output=True, text=True)
    if flags.returncode:
        pytest.skip("libgpod headers not installed")
    (tmp_path / "offsets.c").write_text(PROGRAM)
    binary = tmp_path / "offsets"
    subprocess.run(["cc", str(tmp_path / "offsets.c"), *flags.stdout.split(), "-o", str(binary)], check=True)
    out = subprocess.run([str(binary)], capture_output=True, text=True, check=True).stdout
    for line in out.splitlines():
        name, offset = line.split()
        struct, field = name.split(".")
        assert getattr(getattr(gpod, struct), field).offset == int(offset), name


def make_ipod(root: Path, guid: bool = True) -> Path:
    (root / "iPod_Control/Device").mkdir(parents=True)
    (root / "iPod_Control/Device/SysInfo").write_text(
        "ModelNumStr: xC297\n" + ("FirewireGuid: 0x000A270021414D71\n" if guid else ""))
    return root


def test_round_trip(tmp_path):
    mount = make_ipod(tmp_path / "ipod")
    song = tmp_path / "song.mp3"
    song.write_bytes(b"\xff\xfb" + b"\x00" * 1000)
    with gpod.IpodDatabase(mount) as db:  # initialises the empty iPod
        path = db.ipod_path(db.add_track(song, title="Jóga", artist="Björk", album="Homogenic", track_nr=2,
                            length_ms=1000, bitrate=320, samplerate=44100, codec="mp3"))
        db.set_playlists({"Faves": [path], "Empty": []})
        db.write()
    with gpod.IpodDatabase(mount) as db:
        (track,) = db.tracks()
        t = track.contents
        assert (gpod._string(t.title), gpod._string(t.artist)) == ("Jóga", "Björk")
        assert (t.track_nr, t.size) == (2, 1002)
        assert db.playlists() == {"Faves": [path], "Empty": []}
        file = mount / path.lstrip(":").replace(":", "/")
        assert file.exists()
        db.remove_track(db.find(path))
        db.write()
    assert not file.exists()


@pytest.mark.filterwarnings("ignore:.*g_error_new_valist")  # libgpod's error has no GError domain
def test_needs_the_firewire_guid(tmp_path):
    with pytest.raises(gpod.GpodError, match="firewire"):  # initialising an empty iPod writes the DB
        gpod.IpodDatabase(make_ipod(tmp_path / "ipod", guid=False))

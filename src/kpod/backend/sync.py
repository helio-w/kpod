"""Sync picked artists/albums/playlists to a removable device.

Kpod owns what it puts on a device: a manifest (`.kpod/manifest.json` on the
device) records each song it wrote, so unpicked songs are removed and songs
whose target format changed are converted again. On an iPod, tracks of the
iTunesDB that are not in the manifest are removed too.

Songs are downloaded (several at once) into a local temporary directory,
converted with ffmpeg if needed, copied to the device one at a time (libgpod
isn't thread-safe), then deleted.
"""

import json
import re
import shutil
import subprocess
import tempfile
import threading
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from .devices import Device, DeviceSettings
from .gpod import IpodDatabase
from .pins import Pin
from .subsonic import Song, SubsonicClient, SubsonicError

LOSSLESS = {"flac", "wav", "aif", "aiff", "ape", "wv"}
IPOD_PLAYABLE = {"mp3", "m4a", "aac"}
IPOD_MAX_RATE = 48000
CODECS = {  # codec -> (suffix, ffmpeg arguments)
    "alac": ("m4a", ["-c:a", "alac"]),
    "aac": ("m4a", ["-c:a", "aac", "-b:a", "256k"]),
    "mp3": ("mp3", ["-c:a", "libmp3lame", "-b:a", "320k"]),
}
BITRATES = {"aac": 256, "mp3": 320}  # kbps of lossy conversions
LOSSLESS_CODEC = {"alac": "alac", "aac256": "aac", "mp3_320": "mp3"}
LOSSY_CODEC = {"alac": "aac", "aac256": "aac", "mp3_320": "mp3"}  # lossy the device can't play
CHECKPOINT = 25  # save the manifest (and iPod database) every N songs
MANIFEST = Path(".kpod") / "manifest.json"
RESERVE = 50 << 20  # keep this much free space on the device


class SyncError(Exception):
    pass


def output(song: Song, fmt: str, kind: str) -> tuple[str | None, str]:
    """(codec to convert to, None to copy as-is; file suffix) of a song on a device."""
    src = song.suffix.lower()
    if fmt == "original":
        return None, src
    if src in LOSSLESS:
        codec = LOSSLESS_CODEC[fmt]
    elif kind == "usb" or src in IPOD_PLAYABLE:
        return None, src
    else:
        codec = LOSSY_CODEC[fmt]
    return codec, CODECS[codec][0]


def convert(src: Path, dest: Path, codec: str, max_rate: int | None = None) -> None:
    """Convert with ffmpeg, keeping tags; resample down to max_rate if given."""
    args = ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(src),
            "-map", "0:a", "-map_metadata", "0", *CODECS[codec][1]]
    if max_rate:
        args += ["-ar", str(max_rate)]
    try:
        subprocess.run(args + [str(dest)], check=True, capture_output=True, text=True)
    except FileNotFoundError as e:
        raise SyncError("ffmpeg is not installed") from e
    except subprocess.CalledProcessError as e:
        raise SyncError(f"conversion failed: {e.stderr.strip()[-300:]}") from e


# -- selection ------------------------------------------------------------------


def expand(items: list[Pin], client: SubsonicClient,
           library: str | None = None) -> tuple[list[Song], dict[str, list[str]]]:
    """Songs of the picked items (deduplicated), and {playlist name: [song ids]}.

    With a library ("" = all libraries), all its songs, plus the picked playlists.
    """
    songs: dict[str, Song] = {}
    playlists: dict[str, list[str]] = {}
    if library is not None:
        for page in client.songs(library or None):
            for song in page:
                songs.setdefault(song.id, song)
        items = [i for i in items if i.kind == "playlist"]
    for item in items:
        if item.kind == "playlist":
            found = client.playlist_songs(item.id)
            playlists[item.name] = [s.id for s in found]
        elif item.kind == "album":
            found = client.album_songs(item.id)
        else:
            found = [s for album in client.artist_albums(item.id) for s in client.album_songs(album.id)]
        for song in found:
            songs.setdefault(song.id, song)
    return list(songs.values()), playlists


@dataclass
class Plan:
    songs: list[Song]
    playlists: dict[str, list[str]]
    add: list[Song]  # new songs, or songs to convert again
    remove: list[str]  # song ids in the manifest that are no longer picked
    stray: int = 0  # iPod tracks not put there by Kpod (removed too)
    repair: bool = False  # the iPod's database must be signed again (see repair_sysinfo)
    covers: list[Song] = field(default_factory=list)  # songs on the iPod still without cover art


def _fingerprint(song: Song, fmt: str, kind: str) -> str:
    codec, suffix = output(song, fmt, kind)
    return f"{codec or 'copy'}:{suffix}"


def load_manifest(device: Device) -> dict:
    try:
        data = json.loads((Path(device.mount) / MANIFEST).read_text())
        if isinstance(data, dict) and isinstance(data.get("songs"), dict):
            return data
    except (OSError, ValueError):
        pass
    return {"songs": {}, "playlists": []}


def save_manifest(device: Device, manifest: dict) -> None:
    path = Path(device.mount) / MANIFEST
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(manifest, indent=1))
    tmp.replace(path)


def make_plan(device: Device, client: SubsonicClient, settings: DeviceSettings) -> Plan:
    """What a sync would do (blocking: queries the server)."""
    fmt = settings.format
    songs, playlists = expand(settings.items, client, settings.library)
    known = load_manifest(device)["songs"]
    wanted = {s.id for s in songs}
    add = [s for s in songs if known.get(s.id, {}).get("format") != _fingerprint(s, fmt, device.kind)]
    remove = [song_id for song_id in known if song_id not in wanted]
    stray, repair, covers = 0, False, []
    if device.kind == "ipod" and (Path(device.mount) / "iPod_Control" / "iTunes" / "iTunesDB").exists():
        paths = {entry["path"] for entry in known.values()}
        adding = {s.id for s in add}
        with IpodDatabase(device.mount) as db:
            tracks = {db.ipod_path(t): t for t in db.tracks()}
            stray = sum(1 for path in tracks if path not in paths)
            covers = [s for s in songs if s.cover_art and s.id in known and s.id not in adding
                      and not known[s.id].get("no_cover")  # the server had none
                      and (track := tracks.get(known[s.id]["path"])) and not db.has_artwork(track)]
        repair = device.usb_product in SIGNED_MODELS and not is_signed(device.mount)
    return Plan(songs, playlists, add, remove, stray, repair, covers)


# -- targets ----------------------------------------------------------------------


def safe_name(text: str, limit: int = 80) -> str:
    """A file name valid on FAT/exFAT."""
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", text).strip().rstrip(". ")
    return text[:limit].rstrip(". ") or "_"


class UsbTarget:
    """Music/<Artist>/<Album>/<NN Title>.<ext> and Playlists/<name>.m3u8."""

    def __init__(self, device: Device):
        self.root = Path(device.mount)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def remove_stray(self, known_paths: set[str]) -> int:
        return 0  # on a plain drive, only files listed in the manifest are touched

    def set_cover(self, path: str, cover: bytes) -> bool:
        return False  # files keep the covers embedded by the server, if any

    def add(self, song: Song, file: Path, codec: str | None, taken: set[str], cover: bytes | None) -> str:
        folder = Path("Music") / safe_name(song.artist or "Unknown artist") / safe_name(
            song.album or "Unknown album")
        stem = safe_name(f"{song.track:02d} {song.title}" if song.track else song.title)
        relative = folder / f"{stem}{file.suffix}"
        if str(relative) in taken:  # same artist/album/number/title: keep both
            relative = folder / f"{stem} ({song.id[:8]}){file.suffix}"
        dest = self.root / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        shutil.copyfile(file, tmp)
        tmp.replace(dest)
        return str(relative)

    def remove(self, path: str) -> None:
        file = self.root / path
        file.unlink(missing_ok=True)
        for parent in file.parents:  # drop emptied artist/album folders
            if parent == self.root or parent == self.root / "Music":
                break
            try:
                parent.rmdir()
            except OSError:
                break

    def set_playlists(self, playlists: dict[str, list[str]], old: list[str]) -> list[str]:
        """Write {name: [device paths]}; remove playlists written before. Returns file names."""
        folder = self.root / "Playlists"
        for name in old:
            (folder / name).unlink(missing_ok=True)
        written = []
        for name, paths in playlists.items():
            folder.mkdir(exist_ok=True)
            file = f"{safe_name(name)}.m3u8"
            (folder / file).write_text("#EXTM3U\n" + "".join(f"../{p}\n" for p in paths))
            written.append(file)
        return written

    def commit(self) -> None:
        pass


# The firmware of these iPods ignores an iTunesDB without a hash58 signature. libgpod signs it
# only if SysInfo gives a model it knows and the FireWire GUID, which a reformatted iPod lacks.
# The model number only selects the signature here: any Classic's will do.
SIGNED_MODELS = {"1261": "xB029"}  # USB product id -> model number (iPod Classic)


def repair_sysinfo(device: Device) -> None:
    """Add the FireWire GUID (= USB serial) and model to an iPod's SysInfo if missing."""
    path = Path(device.mount) / "iPod_Control" / "Device" / "SysInfo"
    try:
        text = path.read_text(errors="replace")
    except OSError:
        text = ""
    missing = []
    if "FirewireGuid:" not in text and re.fullmatch(r"[0-9A-Fa-f]{16}", device.usb_serial):
        missing.append(f"FirewireGuid: 0x{device.usb_serial}")
    if "ModelNumStr:" not in text and device.usb_product in SIGNED_MODELS:
        missing.append(f"ModelNumStr: {SIGNED_MODELS[device.usb_product]}")
    if missing:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + ("" if not text or text.endswith("\n") else "\n") + "\n".join(missing) + "\n")


def is_signed(mount: str) -> bool:
    """True if the iTunesDB carries a hash58 signature (bytes 0x58-0x6b of the header)."""
    with open(Path(mount) / "iPod_Control" / "iTunes" / "iTunesDB", "rb") as f:
        return any(f.read(0x6C)[0x58:])


class IpodTarget:
    """Tracks and playlists in the iPod's iTunesDB (files under iPod_Control/Music)."""

    def __init__(self, device: Device):
        self.device = device
        repair_sysinfo(device)
        self.db = IpodDatabase(device.mount)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.db.close()

    def remove_stray(self, known_paths: set[str]) -> int:
        stray = [t for t in self.db.tracks() if self.db.ipod_path(t) not in known_paths]
        for track in stray:
            self.db.remove_track(track)
        return len(stray)

    def add(self, song: Song, file: Path, codec: str | None, taken: set[str], cover: bytes | None) -> str:
        return self.db.add_track(
            file, title=song.title, artist=song.artist, album=song.album, track_nr=song.track,
            length_ms=song.duration * 1000, bitrate=BITRATES.get(codec, song.bit_rate),
            samplerate=min(song.sampling_rate or 44100, IPOD_MAX_RATE), codec=codec or song.suffix,
            artwork=cover)

    def set_cover(self, path: str, cover: bytes) -> bool:
        track = self.db.find(path)
        return bool(track) and self.db.set_artwork(track, cover)

    def remove(self, path: str) -> None:
        if track := self.db.find(path):
            self.db.remove_track(track)

    def set_playlists(self, playlists: dict[str, list[str]], old: list[str]) -> list[str]:
        self.db.set_playlists(playlists)
        return list(playlists)

    def commit(self) -> None:
        self.db.write()
        if self.device.usb_product in SIGNED_MODELS and not is_signed(self.device.mount):
            raise SyncError(f"{self.device.name}: the music database could not be signed, "
                            "the iPod would not show the songs")


# -- sync ---------------------------------------------------------------------------


@dataclass
class Result:
    added: int = 0
    removed: int = 0
    covers: int = 0  # covers added to songs already on the device
    failed: list[str] = field(default_factory=list)  # "Title: reason"
    cancelled: bool = False


def sync_device(device: Device, client: SubsonicClient, settings: DeviceSettings,
                on_progress: Callable[[int, int, str], None] = lambda done, total, text: None,
                cancel: threading.Event | None = None) -> Result:
    """Make the device hold exactly what the settings select, in their format (blocking)."""
    cancel = cancel or threading.Event()
    plan = make_plan(device, client, settings)
    manifest = load_manifest(device)
    songs = manifest["songs"]
    result = Result()
    total = len(plan.remove) + len(plan.covers) + len(plan.add)
    covers = CoverFetcher(client) if device.kind == "ipod" else None
    target_type = IpodTarget if device.kind == "ipod" else UsbTarget
    with (target_type(device) as target, tempfile.TemporaryDirectory(prefix="kpod-sync-") as tmp,
          ThreadPoolExecutor(settings.parallel, thread_name_prefix="kpod-sync") as pool):
        # Songs are prepared (downloaded + converted) by the pool, at most 2 x parallel ahead
        # to bound local disk use, and written to the device in order by this thread.
        todo = iter(plan.add)
        pending: deque = deque()

        def fill():
            while len(pending) < 2 * settings.parallel and not cancel.is_set():
                if (song := next(todo, None)) is None:
                    return
                workdir = Path(tempfile.mkdtemp(dir=tmp))
                pending.append((song, workdir, pool.submit(_prepare, client, song, settings.format,
                                                           device.kind, workdir, covers)))

        try:
            on_progress(0, total, "Removing songs…")
            result.removed += target.remove_stray({e["path"] for e in songs.values()})
            for song_id in plan.remove:
                target.remove(songs.pop(song_id)["path"])
                result.removed += 1
            for done, song in enumerate(plan.covers, start=len(plan.remove)):
                on_progress(done, total, f"Cover: {song.artist} — {song.album}")
                if cancel.is_set():
                    break
                if (cover := covers.get(song.cover_art)) and target.set_cover(songs[song.id]["path"], cover):
                    result.covers += 1
                else:
                    songs[song.id]["no_cover"] = True
            fill()
            done = len(plan.remove) + len(plan.covers)
            while pending:
                song, workdir, future = pending.popleft()
                on_progress(done, total, f"{song.artist} — {song.title}")
                done += 1
                if cancel.is_set():
                    result.cancelled = True
                    pending.appendleft((song, workdir, future))
                    break
                try:
                    file, codec, cover = future.result()
                    if old := songs.pop(song.id, None):  # format changed: replace
                        target.remove(old["path"])
                    if file.stat().st_size + RESERVE > shutil.disk_usage(device.mount).free:
                        raise OSError(f"{device.name} is full")
                    path = target.add(song, file, codec, {e["path"] for e in songs.values()}, cover)
                except (SubsonicError, SyncError) as e:
                    result.failed.append(f"{song.title}: {e}")
                else:
                    fingerprint = _fingerprint(song, settings.format, device.kind)
                    songs[song.id] = {"path": path, "format": fingerprint}
                    if covers and not cover:
                        songs[song.id]["no_cover"] = True
                    result.added += 1
                    if result.added % CHECKPOINT == 0:
                        target.commit()
                        save_manifest(device, manifest)
                finally:
                    shutil.rmtree(workdir, ignore_errors=True)
                fill()
            paths = {song_id: entry["path"] for song_id, entry in songs.items()}
            manifest["playlists"] = target.set_playlists(
                {name: [paths[i] for i in ids if i in paths] for name, ids in plan.playlists.items()},
                manifest.get("playlists", []))
        finally:  # also on errors (device full, unplugged...): keep the device consistent
            for _song, _workdir, future in pending:  # not started yet: drop
                future.cancel()
            target.commit()
            save_manifest(device, manifest)
    on_progress(total, total, "Done")
    return result


def _prepare(client: SubsonicClient, song: Song, fmt: str, kind: str, workdir: Path,
             covers: "CoverFetcher | None") -> tuple[Path, str | None, bytes | None]:
    """Download and convert if needed, in workdir (pool thread). Returns (file, codec, cover)."""
    codec, suffix = output(song, fmt, kind)
    source = workdir / f"source.{song.suffix or 'bin'}"
    final = workdir / f"song.{suffix}"
    client.download(song.id, source)
    if codec:
        rate = IPOD_MAX_RATE if kind == "ipod" and song.sampling_rate > IPOD_MAX_RATE else None
        convert(source, final, codec, rate)
        source.unlink()
    else:
        source.replace(final)
    return final, codec, covers.get(song.cover_art) if covers else None


class CoverFetcher:
    """Cover images for the iPod, fetched once per album (thread-safe, last few kept)."""

    SIZE = 600  # libgpod scales down to the iPod's formats (up to 320 px on a Classic)
    KEEP = 16

    def __init__(self, client: SubsonicClient):
        self.client = client
        self._cache: dict[str, bytes | None] = {}
        self._lock = threading.Lock()

    def get(self, cover_id: str) -> bytes | None:
        if not cover_id:
            return None
        with self._lock:
            if cover_id in self._cache:
                return self._cache[cover_id]
        try:
            data = self.client.cover_art(cover_id, self.SIZE)
        except SubsonicError:
            data = None  # no cover: the song is synced without
        with self._lock:
            self._cache[cover_id] = data
            while len(self._cache) > self.KEEP:
                del self._cache[next(iter(self._cache))]
        return data

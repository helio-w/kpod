"""The sync itself: make a device hold exactly the selected songs (see docs/sync.md).

Steps, on the sync thread: plan, open the target, prune, remove, add covers (iPod),
add songs, write playlists, and a final checkpoint that always runs (cancel, errors).
Songs and covers are fetched by a thread pool, a bounded number ahead, and written to
the device in order by the sync thread.
"""

import shutil
import tempfile
import threading
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from itertools import groupby
from pathlib import Path

from ..devices import Device, DeviceSettings
from ..subsonic import Song, SubsonicClient, SubsonicError
from .artwork import CoverFetcher
from .formats import IPOD_MAX_RATE, SyncError, convert, fingerprint, output
from .ipod import IpodTarget
from .manifest import Manifest
from .plan import Plan, make_plan
from .target import Target
from .usb import UsbTarget

CHECKPOINT = 25  # songs between two checkpoints (database written, manifest saved)
RESERVE = 50 << 20  # bytes kept free on the device

Progress = Callable[[int, int, str], None]  # (done, total, text)


@dataclass
class Result:
    added: int = 0
    removed: int = 0
    covers: int = 0  # covers added to songs already on the device
    failed: list[str] = field(default_factory=list)  # "Title: reason"
    cancelled: bool = False


def sync_device(device: Device, client: SubsonicClient, settings: DeviceSettings,
                on_progress: Progress = lambda done, total, text: None,
                cancel: threading.Event | None = None) -> Result:
    """Make the device hold exactly what the settings select, in their format (blocking)."""
    plan = make_plan(device, client, settings)
    return _Sync(device, client, settings, plan, on_progress, cancel or threading.Event()).run()


@dataclass
class _Prepared:
    file: Path
    codec: str | None
    cover: bytes | None
    workdir: Path


class _Sync:
    def __init__(self, device: Device, client: SubsonicClient, settings: DeviceSettings, plan: Plan,
                 on_progress: Progress, cancel: threading.Event):
        self.device, self.client, self.settings, self.plan = device, client, settings, plan
        self.cancel = cancel
        self.on_progress = on_progress
        self.manifest = Manifest.load(device.mount)
        self.result = Result()
        self.covers = CoverFetcher(client) if device.kind == "ipod" else None
        self.done = 0
        self.total = len(plan.remove) + len(plan.covers) + len(plan.add)

    def run(self) -> Result:
        target = self._open_target()
        try:
            with (tempfile.TemporaryDirectory(prefix="kpod-sync-") as tmp,
                  ThreadPoolExecutor(self.settings.parallel, thread_name_prefix="kpod-sync") as pool):
                try:
                    self._prune(target)
                    self._remove(target)
                    self._add_covers(target, pool)
                    self._add_songs(target, pool, Path(tmp))
                    self._write_playlists(target)
                except _Cancelled:
                    pass  # playlists are written on the next complete sync
                finally:  # also on cancel and errors: leave the device consistent
                    self._checkpoint(target)
        finally:
            target.close()
        self.on_progress(self.total, self.total, "Done")
        return self.result

    # -- steps ---------------------------------------------------------------------

    def _open_target(self) -> Target:
        if self.device.kind == "ipod":
            return IpodTarget(self.device)  # repairs SysInfo, initialises an empty iPod
        return UsbTarget(self.device, self.manifest.paths())

    def _prune(self, target: Target) -> None:
        self._step("Cleaning up…", count=False)
        self.result.removed += target.prune(self.manifest.paths())

    def _remove(self, target: Target) -> None:
        for song_id in self.plan.remove:
            self._step("Removing songs…")
            target.remove(self.manifest.songs.pop(song_id)["path"])
            self.result.removed += 1

    def _add_covers(self, target: Target, pool: ThreadPoolExecutor) -> None:
        """Covers for songs already on the device, fetched once per album."""
        albums = [(cover_id, list(songs))
                  for cover_id, songs in groupby(self.plan.covers, key=lambda s: s.cover_art)]
        for (cover_id, songs), future in _in_order(pool, albums, lambda a: self.covers.get(a[0]),
                                                   self.settings.parallel, self.cancel):
            cover = future.result()
            for song in songs:
                self._step(f"Cover: {song.artist} — {song.album}")
                entry = self.manifest.songs[song.id]
                if cover and target.set_cover(entry["path"], cover):
                    self.result.covers += 1
                elif cover_id in self.covers.missing:
                    entry["no_cover"] = True

    def _add_songs(self, target: Target, pool: ThreadPoolExecutor, tmp: Path) -> None:
        """New songs and songs to convert again: prepared by the pool, written in order."""
        prepare = lambda song: self._prepare(song, tmp)  # noqa: E731
        # At most 2 x parallel songs ahead: bounds the local disk used by prepared files.
        for song, future in _in_order(pool, self.plan.add, prepare, 2 * self.settings.parallel,
                                      self.cancel):
            self._step(f"{song.artist} — {song.title}")
            try:
                prepared = future.result()
            except (SubsonicError, SyncError) as e:
                self.result.failed.append(f"{song.title}: {e}")
                continue
            try:
                self._write_song(target, song, prepared)
            finally:
                shutil.rmtree(prepared.workdir, ignore_errors=True)
            if self.result.added % CHECKPOINT == 0:
                self._checkpoint(target)

    def _write_song(self, target: Target, song: Song, prepared: _Prepared) -> None:
        if old := self.manifest.songs.pop(song.id, None):  # format changed: replace
            target.remove(old["path"])
        if prepared.file.stat().st_size + RESERVE > shutil.disk_usage(self.device.mount).free:
            raise SyncError(f"{self.device.name} is full")
        path = target.add(song, prepared.file, prepared.codec, prepared.cover)
        entry = {"path": path, "format": fingerprint(song, self.settings.format, self.device.kind)}
        if self.covers and song.cover_art in self.covers.missing:
            entry["no_cover"] = True
        self.manifest.songs[song.id] = entry
        self.result.added += 1

    def _write_playlists(self, target: Target) -> None:
        paths = {song_id: entry["path"] for song_id, entry in self.manifest.songs.items()}
        playlists = {name: [paths[i] for i in ids if i in paths] for name, ids in self.plan.playlists.items()}
        self.manifest.playlists = target.set_playlists(playlists, self.manifest.playlists)

    def _checkpoint(self, target: Target) -> None:
        """Database first, then the manifest: if the database write fails, the old manifest
        stays, and the next sync's prune repairs the difference."""
        target.commit()
        self.manifest.save()

    # -- helpers -------------------------------------------------------------------

    def _step(self, text: str, count: bool = True) -> None:
        """Report progress (counting one unit of work); stop the sync here if cancelled."""
        self.on_progress(self.done, self.total, text)
        self.done += count
        if self.cancel.is_set():
            self.result.cancelled = True
            raise _Cancelled

    def _prepare(self, song: Song, tmp: Path) -> _Prepared:
        """Download (and convert) a song into its own temporary dir (pool thread)."""
        workdir = Path(tempfile.mkdtemp(dir=tmp))
        codec, suffix = output(song, self.settings.format, self.device.kind)
        source = workdir / f"source.{song.suffix or 'bin'}"
        final = workdir / f"song.{suffix}"
        self.client.download(song.id, source)
        if codec:
            too_high = self.device.kind == "ipod" and song.sampling_rate > IPOD_MAX_RATE
            convert(source, final, codec, IPOD_MAX_RATE if too_high else None)
            source.unlink()
        else:
            source.replace(final)
        cover = self.covers.get(song.cover_art) if self.covers else None
        return _Prepared(final, codec, cover, workdir)


class _Cancelled(Exception):
    pass


def _in_order(pool: ThreadPoolExecutor, items: Iterable, work: Callable, ahead: int,
              cancel: threading.Event) -> Iterator[tuple[object, Future]]:
    """Run `work(item)` in the pool, at most `ahead` items in advance; yield (item, future)
    in order. Items not started yet are dropped when the consumer stops."""
    pending: deque = deque()
    items = iter(items)
    try:
        while True:
            while len(pending) < ahead and not cancel.is_set():
                item = next(items, _END)
                if item is _END:
                    break
                pending.append((item, pool.submit(work, item)))
            if not pending:
                return
            yield pending.popleft()
    finally:
        for _item, future in pending:
            future.cancel()


_END = object()

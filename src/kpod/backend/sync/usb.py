"""Plain USB drives (DAPs, Rockbox, SD cards): files and .m3u8 playlists.

    Music/<Artist>/<Album>/<NN Title>.<ext>
    Playlists/<name>.m3u8          (paths relative to the playlist: ../Music/...)

Only files listed in the manifest are ever touched: other files on the drive are left alone.
"""

import re
import shutil
from pathlib import Path

from ..devices import Device
from ..subsonic import Song


def safe_name(text: str, limit: int = 80) -> str:
    """A file name valid on FAT/exFAT."""
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", text).strip().rstrip(". ")
    return text[:limit].rstrip(". ") or "_"


class UsbTarget:
    def __init__(self, device: Device, owned: set[str]):
        self.root = Path(device.mount)
        self.taken = set(owned)  # paths in use, to keep names unique

    def prune(self, owned: set[str]) -> int:
        return 0  # other files may be the user's own: never touched

    def remove(self, path: str) -> None:
        file = self.root / path
        file.unlink(missing_ok=True)
        self.taken.discard(path)
        for parent in file.parents:  # drop emptied album/artist folders
            if parent in (self.root, self.root / "Music"):
                break
            try:
                parent.rmdir()
            except OSError:
                break

    def add(self, song: Song, file: Path, codec: str | None, cover: bytes | None) -> str:
        folder = Path("Music") / safe_name(song.artist or "Unknown artist") / safe_name(
            song.album or "Unknown album")
        stem = safe_name(f"{song.track:02d} {song.title}" if song.track else song.title)
        relative = folder / f"{stem}{file.suffix}"
        if str(relative) in self.taken:  # same artist/album/number/title: keep both
            relative = folder / f"{stem} ({song.id[:8]}){file.suffix}"
        dest = self.root / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")  # never a half-written song under its real name
        shutil.copyfile(file, tmp)
        tmp.replace(dest)
        self.taken.add(str(relative))
        return str(relative)

    def set_cover(self, path: str, cover: bytes) -> bool:
        return False  # files keep the covers embedded by the server, if any

    def set_playlists(self, playlists: dict[str, list[str]], previous: list[str]) -> list[str]:
        folder = self.root / "Playlists"
        for name in previous:
            (folder / name).unlink(missing_ok=True)
        written = []
        for name, paths in playlists.items():
            file = f"{safe_name(name)}.m3u8"
            if file in written:  # names differing only by unsafe characters
                file = f"{safe_name(name)} ({len(written)}).m3u8"
            folder.mkdir(exist_ok=True)
            (folder / file).write_text("#EXTM3U\n" + "".join(f"../{p}\n" for p in paths))
            written.append(file)
        return written

    def commit(self) -> None:
        pass  # files are written directly

    def close(self) -> None:
        pass

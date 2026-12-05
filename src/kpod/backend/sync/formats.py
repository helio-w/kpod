"""What a song becomes on a device: copied as-is or converted (ffmpeg), per format setting."""

import subprocess
from pathlib import Path

from ..subsonic import Song

LOSSLESS = {"flac", "wav", "aif", "aiff", "ape", "wv"}
IPOD_PLAYABLE = {"mp3", "m4a", "aac"}
IPOD_MAX_RATE = 48000  # Hz; higher sample rates are resampled for the iPod
CODECS = {  # codec -> (file suffix, ffmpeg arguments)
    "alac": ("m4a", ["-c:a", "alac"]),
    "aac": ("m4a", ["-c:a", "aac", "-b:a", "256k"]),
    "mp3": ("mp3", ["-c:a", "libmp3lame", "-b:a", "320k"]),
}
BITRATES = {"aac": 256, "mp3": 320}  # kbps of lossy conversions
LOSSLESS_CODEC = {"alac": "alac", "aac256": "aac", "mp3_320": "mp3"}  # format -> codec for lossless
LOSSY_CODEC = {"alac": "aac", "aac256": "aac", "mp3_320": "mp3"}  # ...for lossy the device can't play


class SyncError(Exception):
    """A song could not be prepared or the device could not be written."""


def output(song: Song, fmt: str, kind: str) -> tuple[str | None, str]:
    """(codec to convert to, or None to copy as-is; file suffix) of a song on a device.

    Lossless sources are converted to the format's codec (except with "original"); lossy
    sources are copied unless the device can't play them (Opus, Ogg... on an iPod).
    """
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


def fingerprint(song: Song, fmt: str, kind: str) -> str:
    """What the song's file on the device is, e.g. "alac:m4a" or "copy:mp3" (kept in the manifest:
    a different value means the song must be converted again)."""
    codec, suffix = output(song, fmt, kind)
    return f"{codec or 'copy'}:{suffix}"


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

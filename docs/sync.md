# Syncing to removable devices

Kpod copies songs from Navidrome to USB drives and stock-firmware iPods. This document
describes what a sync does, step by step. Code: `src/kpod/backend/sync/`.

## Principles

- **Kpod owns what it writes.** A *manifest* on the device (`.kpod/manifest.json`) records
  every song Kpod put there: its path and what the file is (`"alac:m4a"`, `"copy:mp3"`...).
  The next sync compares it with the selection: new songs are added, unselected songs are
  removed, songs whose format changed are converted again, the rest is left alone.
- **On an iPod, Kpod owns the whole device.** Tracks it didn't add, and music files no track
  references, are removed. **On a USB drive, only files in the manifest are touched**; the
  user's other files stay.
- **Nothing is half-done.** The device is checkpointed (database written, manifest saved)
  every 25 songs and at the end, including after a cancel, an error, a full device or an
  unplugged one. An interrupted sync is finished by the next one.
- **Downloads are temporary and local.** Each song is downloaded into its own folder in a
  local temporary directory, converted there if needed, copied to the device, then deleted.

## Settings (per device and account)

Stored in `~/.config/kpod/devices.json`:

| Setting | Values |
|---|---|
| Content | the picked artists, albums and playlists, or a whole library (one or all) |
| Format | `original` (USB only), `alac`, `aac256`, `mp3_320` |
| Simultaneous downloads | 1 to 8 (default 4) |

What a song becomes (`formats.output`):

| Source | `original` | `alac` | `aac256` | `mp3_320` |
|---|---|---|---|---|
| Lossless (FLAC, WAV, AIFF, APE, WV) | copied | ALAC | AAC 256 kbps | MP3 320 kbps |
| MP3, AAC (M4A) | copied | copied | copied | copied |
| Other lossy (Opus, Ogg...) | copied | USB: copied, iPod: AAC 256 | USB: copied, iPod: AAC 256 | USB: copied, iPod: MP3 320 |

Lossy files are never re-encoded unless the device can't play them. For the iPod, sample
rates above 48 kHz are resampled to 48 kHz.

## Steps

The plan is computed first (also for the confirmation dialog, without writing anything),
then the engine runs these steps on the sync thread (`engine._Sync.run`):

| # | Step | USB drive | iPod |
|---|---|---|---|
| 1 | **Plan** (`plan.make_plan`) | Expand the selection into songs (artist → albums → songs, album → songs, playlist → songs, or the whole library) and compare with the manifest: songs to *add* (new or format changed) and to *remove*. | Same, plus from the iTunesDB: *stray* tracks (not in the manifest), songs still *without a cover*, and whether the database must be *repaired* (not signed). |
| 2 | **Open** the device | Nothing to open. | Repair `SysInfo` if needed (FireWire GUID from the USB serial, model number from the USB product id), then open the iTunesDB, creating it on an empty iPod. |
| 3 | **Prune** | Nothing: other files may be the user's. | Remove stray tracks, and music files under `iPod_Control/Music` no track references. |
| 4 | **Remove** unselected songs | Delete the file and the album/artist folders it leaves empty. | Remove the track from the database and its playlists, delete its file. |
| 5 | **Covers** for songs already there | Skipped (files keep the covers the server embedded). | Fetch each album's cover once and attach it to its tracks. Albums the server has no cover for are marked `no_cover`, not asked again. |
| 6 | **Add** songs | Copy to `Music/<Artist>/<Album>/<NN Title>.<ext>` (FAT-safe names; via a `.part` file). | Add a track with its tags and cover; libgpod copies the file to `iPod_Control/Music/Fxx/`. |
| 7 | **Playlists** | Write `Playlists/<name>.m3u8` (relative paths), remove the ones written before. | Replace the database's playlists (the master playlist is kept). |
| 8 | **Checkpoint** (also every 25 songs, and always at the end) | Save the manifest. | Write the iTunesDB (libgpod signs it, writes the artwork files), check the signature, then save the manifest. |

### Step 6 in detail: the download pool

```
plan.add ──► pool (N threads): download original ─► convert (ffmpeg) ─► fetch cover (iPod)
                │   at most 2 × N songs ahead, each in its own temp folder
                ▼
sync thread, in order: free space check ─► replace old version ─► write to device
                       ─► manifest entry ─► delete temp folder ─► checkpoint every 25
```

Writes stay on one thread, in order: libgpod isn't thread-safe, and the device receives
songs album by album. Keeping only 2 × N songs ahead bounds the local disk space used.

### Errors and cancel

| Situation | Result |
|---|---|
| A song can't be downloaded or converted | Skipped, listed as failed; tried again on the next sync. |
| A cover request fails (network) | The song is added without a cover; the cover is tried again on the next sync. |
| Device full, unplugged, libgpod error | The sync stops; the checkpoint saves what was done. |
| Cancel | Stops at the next song; songs being prepared are dropped; checkpoint. Playlists are written on the next complete sync. |
| A picked playlist was deleted on the server | Skipped: its songs are removed unless picked otherwise. Deleting a playlist in Kpod also unpicks it on every device. |
| The iPod database can't be signed | The sync fails with an error instead of leaving an iPod that shows no music. |
| Killed between the database write and the manifest save | The next sync prunes the tracks missing from the manifest and adds them again. |

## iPod specifics

- **Signature.** iPod Classics ignore an iTunesDB without a *hash58* signature. libgpod
  computes it from the FireWire GUID, and only for a model it knows. Both come from
  `iPod_Control/Device/SysInfo`, which is **empty on a reformatted iPod**: libgpod then
  writes an unsigned database without any error. Kpod fills in `SysInfo` from the USB device
  (`ipod.repair_sysinfo`) and checks the signature after every write (`ipod.is_signed`).
- **libgpod** is used through a minimal ctypes binding (`backend/gpod.py`); its struct
  layout is checked against the C header by the tests.
- **iTunes leftovers.** An iPod restored with iTunes keeps iTunes' built-in smart playlists
  (Music, Movies...) in a part of the database libgpod rewrites as-is; libgpod 0.8.3 then
  prints `itdb_splr_validate: assertion 'at != ITDB_SPLAT_UNKNOWN' failed` on each write.
  It is harmless.
- **Before reformatting an iPod**, FAT32 is preferable (Linux can't write journaled HFS+).

## Files on the device

| | USB drive | iPod |
|---|---|---|
| Songs | `Music/<Artist>/<Album>/<NN Title>.<ext>` | `iPod_Control/Music/Fxx/libgpodNNNN.<ext>` |
| Playlists | `Playlists/<name>.m3u8` | in `iPod_Control/iTunes/iTunesDB` |
| Covers | embedded in the files by the server, if any | `iPod_Control/Artwork/` |
| Kpod's state | `.kpod/manifest.json` | `.kpod/manifest.json` |

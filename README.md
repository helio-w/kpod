# Kpod

A Kirigami app to browse a [Navidrome](https://www.navidrome.org/) server:
artists, albums, songs and playlists, with multi-library support. No playback.

- `src/kpod/backend/` — GUI-agnostic Subsonic API client (stdlib + `keyring`)
- `src/kpod/ui/` — PySide6 bridge and Kirigami QML UI

## Requirements

System packages: Python 3.14, PySide6, Kirigami (KF6) and `python-dbus`.
PySide6 must come from the system (not pip) so it matches the Qt that Kirigami
is built against, hence the venv with system site packages:

```sh
uv venv --system-site-packages --python /usr/bin/python3
uv sync
uv run kpod
uv run pytest   # tests (offscreen, with a fake Navidrome server)
```

The server URL and username are stored in `~/.config/kpod/config.json`; the
password is stored in KWallet (via Secret Service).

## Syncing to devices

Plugged-in USB drives and iPods (stock firmware) show up in the sidebar. Right-click an
artist, album or playlist and choose "Sync to …" (or sync a whole library), pick a format
and the number of simultaneous downloads on the device's page, then Sync. Kpod owns the music it puts on a device: unpicked songs are removed. This needs
`ffmpeg`, and `libgpod` for iPods. How a sync works: [docs/sync.md](docs/sync.md).

## Desktop integration

Install the desktop file so Plasma lists the app and the XDG portal recognises
its app id (`org.kde.kpod`). Its `Exec=kpod` needs `kpod` on your `PATH`, e.g.:

```sh
ln -s "$PWD/.venv/bin/kpod" ~/.local/bin/kpod
install -Dm644 data/org.kde.kpod.desktop ~/.local/share/applications/org.kde.kpod.desktop
```

## License

Kpod is free software, licensed under the GNU Affero General Public License v3.0 or later
(AGPL-3.0-or-later). See [LICENSE](LICENSE).

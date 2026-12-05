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

## Desktop integration

Install the desktop file so Plasma lists the app and the XDG portal recognises
its app id (`org.kde.kpod`). Its `Exec=kpod` needs `kpod` on your `PATH`, e.g.:

```sh
ln -s "$PWD/.venv/bin/kpod" ~/.local/bin/kpod
install -Dm644 data/org.kde.kpod.desktop ~/.local/share/applications/org.kde.kpod.desktop
```

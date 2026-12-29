# Kpod

**AI DISCLAIMER : This project is an AI playground for me. I'm using it as a test for evaluating llms and harnesses.**

A Kirigami app to browse a [Navidrome](https://www.navidrome.org/) server:
artists, albums, songs and playlists, with multi-library support. Plays them (here or on a
Google Cast device), likes songs, albums and artists, edits and deletes your playlists, and syncs
them to USB drives and iPods. Navidrome shows what Kpod plays in its Now Playing and counts the
plays (and scrobbles them to Last.fm/ListenBrainz if set up there). What you do (likes, playlist edits, playback, syncs...) is logged
on stdout; `KPOD_DEBUG=1` adds debug output. While music plays, the computer doesn't go to
sleep by itself (the screen can still turn off).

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

## Playing on a Cast device

With `python-pychromecast` installed, the speaker button of the player bar lists the Google Cast
devices of the local network (Chromecast, Cast speakers and soundbars). Pick one and the current
song carries on there; the player bar, the queue and the media keys control it, and the −/+
buttons set the device's volume in 1% steps (hold to repeat). Pick "This Computer" to come back.
On this computer, Kpod plays at full level: use the system volume.
Files the device can't play (e.g. ALAC, high sample rates, or anything it refuses) are sent as
MP3, transcoded by Navidrome.

The device fetches the audio from Kpod (a small local server; your Navidrome password never leaves
Kpod), so it must be on the same network. A soundbar has to be allowed to wake up from the network
(e.g. "network standby" in the JBL One app), with Google Cast enabled in its settings.

With a firewall, the device must be able to connect to Kpod on TCP port 45770 (and mDNS, UDP 5353,
must pass for discovery). With ufw, for a 192.168.1.x network:

```sh
sudo ufw allow from 192.168.1.0/24 to any port 45770 proto tcp comment "Kpod Cast"
```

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

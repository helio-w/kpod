# Kpod development guide

Guidance for AI coding agents working on **Kpod**, a small KDE/Kirigami desktop app (Python +
PySide6 + QML) that browses and plays the music of a Navidrome server (Subsonic API): artists,
albums, songs and playlists, with multi-library support, likes ("stars") songs, albums and artists,
edits and deletes the user's playlists, and syncs them to removable devices (USB drives and stock-firmware iPods).

## Environment & commands

- Python **3.14**, managed with **uv** (`uv_build` backend, src layout).
- PySide6 (incl. QtMultimedia, QtWidgets) and Kirigami come from the **system** packages, never
  from PyPI: PySide6 must match the system Qt that Kirigami is built against. The venv uses
  `--system-site-packages`. **Do not add `pyside6` as a pip/uv dependency.**
- `keyring` is the only PyPI dependency. `dbus-python` (MPRIS) is a system package and optional.
- Device sync uses `ffmpeg` (conversions) and `libgpod` (iPods, through ctypes: no Python bindings),
  both system packages and both optional.
- Google Cast uses `python-pychromecast` (system package, optional: `ui/cast.py` guards the import
  and the output button is hidden without it). No aiohttp: the local server is a stdlib proxy.

```sh
uv venv --system-site-packages --python /usr/bin/python3   # first time only
uv sync
uv run pytest            # test suite (~25 s)
uv run kpod              # launch the GUI (or: uv run python -m kpod)
```

`pytest` is the only dev dependency. No linter, formatter or type checker: match the existing style.

## Architecture

```
src/kpod/
  backend/        Qt-FREE core (stdlib + keyring), usable without PySide6
    subsonic.py   SubsonicClient (blocking urllib, token auth) + Library/Artist/Album/Song/Playlist/Starred
    config.py     server URL/username in config.json, password in the keyring (KWallet)
    search.py     local filtering: normalize() (case/accents/punctuation), search_key(), matches()
    pins.py       PinStore: items pinned to the sidebar, per account, JSON
    queue.py      PlayQueue: items in play order, current index, shuffle (restorable order)
    reporting.py  PlaybackReporter: tells the server what plays (Now Playing, play counts, scrobbles)
    covers.py     CoverCache: cover art downloaded to a local file (for MPRIS)
    cast_proxy.py StreamProxy: tokenized LAN URLs relaying Navidrome (Range included), cast_stream()
    devices.py    find_devices() (mounts under /run/media/$USER), DeviceStore: per-device settings
    sync/         device sync (steps documented in docs/sync.md):
      formats.py  output()/fingerprint(): copy or convert (ffmpeg), per format setting
      plan.py     expand() the selection, make_plan(): compare with the manifest (read-only)
      manifest.py Manifest: what Kpod wrote, stored on the device (.kpod/manifest.json)
      target.py   Target protocol; usb.py (files + .m3u8), ipod.py (iTunesDB, SysInfo repair)
      artwork.py  CoverFetcher: iPod covers, once per album
      engine.py   sync_device(): prune, remove, covers, add (download pool), playlists, checkpoint
    gpod.py       minimal ctypes binding of libgpod (iTunesDB: tracks, playlists, artwork, write)
  ui/             Qt layer
    app.py        entry point (kpod:main -> ui.app.main): QApplication, QML engine, MPRIS, teardown
    bridge.py     Backend (QObject, context property `backend`): models, slots, worker threads
    models.py     DataclassListModel (dataclass fields as roles), FilterModel (QSortFilterProxyModel)
    player.py     Player: PlayQueue + the current output, exposed as `backend.player`
    outputs.py    Output interface; LocalOutput (QMediaPlayer)
    cast.py       CastDevices (mDNS discovery), CastOutput (one device, pychromecast)
    mpris.py      MPRIS2 D-Bus service (dbus-python on the GLib main loop Qt also runs on)
    inhibit.py    SleepInhibitor: no automatic suspend while playing (QtDBus, PowerManagement.Inhibit)
    qml/          Main.qml (window, sidebar, navigation), ListPage.qml (filterable list base),
                  ListItem.qml (shared row style), *Page.qml, DevicePage.qml, PlayerBar.qml,
                  QueuePopup.qml (the queue, opened from the player bar), AddToPlaylistMenu.qml
                  (submenu of the song and pin menus), LikedIcon.qml, ...
data/org.kde.kpod.desktop   desktop entry (not installed by anything)
tests/            pytest: one file per module, plus test_app.py (whole app in a subprocess)
```

- Network calls never run on the GUI thread: `Backend._run(work, on_result, stream=False)` starts a
  daemon thread and delivers results through private queued signals. A `_generation` counter
  drops results of requests made before a refresh/library change/logout. `stream=True` delivers
  each page of a paginated load (albums, songs: 500 per request) as it arrives.
- On login/refresh the backend loads **all** artists, albums, songs and playlists of the current
  library into memory; filtering is local (`FilterModel`), no server search. Navidrome accepts an
  empty `search3` query, which is how all songs are listed.
- Multi-library: `musicFolderId` is passed to list calls when a library is selected (`""` = all).
- Liked items are Subsonic "starred" ones (`getStarred2`, `star`/`unstar` with `id`, `albumId` or
  `artistId`; playlists can't be starred). The backend keeps `likedKeys` (`{"kind:id": true}`, a map
  so each row's check is cheap) and the `liked*` models, shown under "Liked" in the sidebar.
  `toggleLike` flips the key at once (undone if the server refuses) and reloads the lists only once
  no like request is in flight: an earlier reload could land last and miss a later change. Icons:
  `rating` / `rating-unrated` (Breeze has no filled heart; Elisa uses these for favourites).
- Playlist edits (`addToPlaylist`, `addToNewPlaylist`, `removeFromPlaylist`, `deletePlaylist`) are offered on the
  user's own playlists only (`ownPlaylists`: `owner` = username; others' are read-only on the
  server). Adding skips songs already there; ids go in the URL, so requests are batched
  (`PLAYLIST_BATCH`). Removal is **by position** (`songIndexToRemove`): the song menu passes the
  source row (`FilterModel.sourceRow`, the list may be filtered) and the song id, and
  `remove_from_playlist` re-reads the playlist to check it (falls back to the song's first
  occurrence if the playlist changed elsewhere). After an edit, the playlists and the shown
  playlist (`_detail_playlist_id`) are reloaded. Deleting also unpins it and unpicks it on every
  device of the account, plugged or not (`DeviceStore.forget_item`); `playlistDeleted` closes its
  pages. A playlist deleted elsewhere makes `getPlaylist` fail with error 70 (`NotFound`), which
  `expand()` skips: a sync must not abort over it.
- Logging: user actions (login, library, likes, playlist edits, pins, device picks, sync, playback)
  are logged at INFO by the bridge and the player on the `kpod` logger, printed on **stdout** by
  `app.setup_logging()`, as are warnings (every `errorOccurred` message). `KPOD_DEBUG=1` adds
  DEBUG (e.g. each cast proxy request) and other libraries' logs (pychromecast, on stderr).
  Never log URLs with credentials (Subsonic URLs carry the token).
- Runtime files (honour XDG env vars): `$XDG_CONFIG_HOME/kpod/config.json` (url, username),
  `$XDG_CONFIG_HOME/kpod/pins.json` (`{"user@url": [pins]}`), `$XDG_CACHE_HOME/kpod/covers/`.
  Password: keyring service `kpod`, key `username@url` (KWallet through Secret Service).
  `$XDG_CONFIG_HOME/kpod/devices.json` (`{"user@url": {fs_uuid: {format, items, library, parallel}}}`).
- Device sync (**read `docs/sync.md` before changing it**): per-device `DeviceSettings` (picks or a
  whole library, format, parallel downloads). Kpod owns what it writes: `.kpod/manifest.json` on
  the device; on an iPod it owns the whole device. Steps: plan (read-only), open, prune, remove,
  covers (iPod), add (pool downloads/converts ahead, the sync thread writes in order), playlists,
  checkpoint (every `CHECKPOINT` songs and always at the end). Targets implement
  `sync/target.py`; keep all device writes on the sync thread (libgpod isn't thread-safe).
- Playback: `Player` owns a `PlayQueue`; QML sees `backend.player.queue` (songs in play order),
  `queueIndex` and `shuffle` (also MPRIS `Shuffle`). Clicking a song plays its (filtered) list from
  it; "Play" on an artist/album/playlist is `backend.playItem(kind, id)` (songs from `expand()`,
  the sync's selection expansion). No queue persistence, no repeat (user's choice).
- Outputs: the Player drives one `Output` (`outputs.py`): this computer or a Cast device
  (`setOutput(id)`, switching carries the song and position on). `CastOutput` runs every
  pychromecast call on one worker thread (blocking, in order) and gets its statuses through queued
  signals; it plays with the Default Media Receiver from a `StreamProxy` bound to the LAN address
  that routes to the device (Navidrome may be unreachable from it, and its URLs carry the token).
  The device's end of song (`IDLE`/`FINISHED`) makes the Player play the next queue song. Songs go
  as they are when `cast_stream()` says the device plays them, else transcoded by Navidrome
  (`TRANSCODE`: MP3 320); an original file the device refuses (`LOAD_FAILED`) or can't decode
  (`IDLE`/`ERROR`) is loaded again transcoded, once, at the same position. Device
  lost or unreachable: back to this computer, paused. Volume: only a Cast device's (`adjustable`,
  −/+ buttons, `VOLUME_STEP` 1%: a soundbar is loud at a few percent, a slider was too coarse); on
  this computer Kpod stays at full level and the system volume applies (user's choice). Discovery starts in `app.py`; teardown
  releases the device (`quit_app`, `disconnect`) and stops discovery before the engine goes.
- Playback reporting (`PlaybackReporter`, fed by the `Player` whatever the output): with the
  OpenSubsonic `playbackReport` extension (Navidrome 0.62+; the user runs 0.65), `reportPlayback`
  with the state (`starting` on load, `playing`/`paused` on changes and seeks, every `HEARTBEAT` s
  while playing, `stopped` at the end, on skip, stop, logout and exit) and **no `scrobble`**: the
  server counts the play itself, scrobbling too would count it twice. Without it, `scrobble`:
  `submission=false` when playing starts/resumes, `submission=true` (with `time`) once listened to
  long enough (songs over 30 s: half, or 4 min), once per play. Listened time comes from a clock
  while playing, not the position (seeking isn't listening). Calls run in order on one worker
  thread; failures are only logged. `Player.shutdown()` waits a little for the last ones. Navidrome
  lists Kpod under Settings → Players by itself (every request carries `c=kpod`).
- Sleep: while `player.playing` (any output: a Cast device streams through Kpod), `SleepInhibitor`
  holds an `org.freedesktop.PowerManagement.Inhibit` inhibition (PowerDevil applies it after ~5 s;
  check with the PolicyAgent's `ActiveInhibitions`). Suspend only: the screen may still turn off.
  Released `RELEASE_DELAY` (10 s) after playback stops: a song change stops it for a moment.
- `Backend` polls `find_devices()` every 3 s; sync runs on its own thread (`syncDevice`,
  `cancelSync`), and `Backend.shutdown()` cancels and joins it at exit.

## Things that bit us (keep them in mind)

- **`QApplication`, not `QGuiApplication`**: the desktop style draws with a widget style. With KDE's
  **Union** style, a `QGuiApplication` aborts at exit (`corrupted size vs. prev_size while
  consolidating`, SIGABRT in `UnionWidgetsStyle.so`). Also keep the explicit teardown at the end
  of `ui/app.py`: stop playback, delete the QML engine, then MPRIS/backend, then `app.shutdown()`.
- **Pages**: always push through `root.pushPage()` / `showSection()` / `showDetail()` /
  `openPin()` in `Main.qml`. Kirigami's `push(Component)` parents pages to a QtObject (warning
  "Created graphical object was not placed in the graphics scene"); we create them with a visual
  parent and destroy them in `onPageRemoved`. At most two panes: `defaultColumnWidth` is half
  the content width.
- **Kirigami binds a window `footer.x` to `-contentItem.x`** (the sidebar width), shifting it
  off-screen. The player bar is therefore not a footer: it is anchored at the bottom of the
  content area, with `pageStack.anchors.bottomMargin`, and shares `root.bottomBarHeight` with
  the sidebar's bottom toolbar so both line up.
- **Desktop style quirks**: `ItemDelegate` derives large insets from paddings and stretches the
  highlight over horizontal insets (hence `ListItem.qml` narrows the row instead); a flat
  `ComboBox` has no hover highlight (library picker = `ToolButton` + `Menu`); a `ToolButton` still
  paints its `text` under a custom `contentItem`; `GlobalDrawer` action rows have fixed padding
  (sidebar uses its own `ListItem` delegates).
- **QML**: the model role `id` is exposed as `itemId` (`id` is reserved). Don't bind a delegate
  property to a same-named property of the item it's set on (e.g. `title: title` inside
  `TitleSubtitle`): use the delegate's id. Open menus with an explicit position
  (`popup(item, x, y)`): the cursor position is unreliable on Wayland. A hidden `MenuItem` still
  takes its height in a `Menu`: add `height: visible ? implicitHeight : 0`. The pin menu's device
  items are inserted at a fixed index (after Play, Like, Add to Playlist, Pin): keep it in line.
  `SearchField.delaySearch` waits ~2 s; leave it off.
- **Credentials in URLs**: Subsonic URLs carry the auth token. Never hand them to other processes
  (MPRIS uses `CoverCache` files; a Cast device gets `StreamProxy` URLs). Cover URLs use a fixed per-session salt so identical covers share
  a URL and hit Qt's image cache; API calls use a fresh salt.
- **dbus-python**: `dbus.service.Object` uses `self._name` internally; don't use that attribute
  name (overwriting the `BusName` reference released the MPRIS name).
- **QtDBus from PySide6**: Python ints go out as int32, so `UnInhibit(uint32 cookie)` is refused
  ("No such method"): inhibitions are held on a private bus connection, closed to release them
  (no Python reference to it may survive `disconnectFromBus`). `QDBusInterface` introspects the
  service synchronously in its constructor (blocks the GUI; deadlocks a fake service in the same
  process): send a `QDBusMessage` with `asyncCall`. A `QDBusPendingCallWatcher` parented to an
  object and `deleteLater()`ed segfaults if the parent goes first: keep it unparented in an attribute.
  Tests point `inhibit.SERVICE` at a name nobody owns (conftest, app_runner); `test_inhibit.py`
  registers a fake power manager on the session bus.
- **libgpod**: structs are declared in `gpod.py` only up to the fields used, from
  `gpod-1.0/gpod/itdb.h`; `test_gpod.py` compiles a C program to check the offsets. Strings set on
  tracks must be `g_strdup`ed (libgpod frees them). Recent iPods (Classic, nano 3G+) need a signed
  DB: libgpod reads the FireWire GUID from `iPod_Control/Device/SysInfo(Extended)` and fails with
  "Couldn't find the iPod firewire ID" without it. **But** with an unknown model (a reformatted iPod
  has an empty `SysInfo`) it silently writes an unsigned DB, which the firmware ignores (sync
  "works", no music). `sync.repair_sysinfo()` adds the GUID (= the iPod's USB serial, from sysfs)
  and a model number for known USB products, and `IpodTarget.commit()` checks the hash58 bytes.
- **Re-exports shadow modules**: `kpod.backend.sync` is a package and its entry point is named
  `sync_device`; a function named like its module would replace it as a package attribute (and
  break `monkeypatch.setattr`). Patch constants where they're used (`kpod.backend.sync.engine.CHECKPOINT`).
- **Errors**: `SubsonicError` covers everything; `ServerError` is the server answering an error (vs a
  network failure), `NotFound` (code 70) a missing item. Catch the narrowest that applies.
- **`http.client.HTTPException`** (e.g. `RemoteDisconnected`) is not a `URLError`: `SubsonicClient`
  catches it too, or one bad download would abort a whole sync.

## Testing

- `tests/conftest.py` (autouse) points `XDG_CONFIG_HOME` / `XDG_CACHE_HOME` to `tmp_path` and swaps
  the keyring for an in-memory `MemoryKeyring`: tests never touch the user's config or wallet.
  Fixtures: `server` (fake Navidrome), `client`, `qapp` (session `QApplication`), `wait(predicate)`
  (processes Qt events until true; use it for worker-thread results and playback).
- `tests/fake_server.py`: `FakeSubsonic`, a threaded HTTP server with two libraries ("1": 1200
  songs, to exercise paging; "2": 3 songs), an editable playlist (`server.playlists`), liked items
  (`server.starred`), OpenSubsonic extensions (`server.extensions`, `playbackReport` by default),
  real PNG covers and a 1 s silent WAV stream. `server.failing` makes
  endpoints answer an error; `respond()` gets repeated parameters (`songId=a&songId=b`) in `multi`. It checks token auth and records requests (`server.calls("search3")`). Extend
  `respond()` when the client uses a new endpoint.
- `test_app.py` runs `tests/app_runner.py` in a subprocess: the real `main()` under the **Union**
  style, a few navigation/playback steps as QML expressions, then a window close. It fails on a
  non-zero exit (the Union abort) or any QML warning in stderr. It is skipped if Union isn't
  installed.
- Qt tests `pytest.importorskip` PySide6; backend tests run without Qt. Sync tests need `ffmpeg`,
  iPod tests `libgpod`: both are skipped when missing. Library "2" of the fake server has one FLAC,
  one MP3 and one Opus song (generated with ffmpeg) for format handling.
- **Cast and firewalls**: control goes out to the device (port 8009), but the device connects back
  to `StreamProxy` to fetch the audio: an incoming connection, dropped by a default-deny firewall
  (the user runs ufw) with no error anywhere. Hence a fixed port (`cast_proxy.PORT`, 45770, random
  only as a fallback) that a rule can allow (README). The proxy logs each request at DEBUG (`KPOD_DEBUG=1`).
- **pychromecast** (14.x): `play_media` defaults to `stream_type="LIVE"` (not seekable): pass
  `BUFFERED`. A `seek` resumes playback (`resumeState: PLAYBACK_START`), so a seek while paused is
  kept until play. Use `browser.stop_discovery()` (the module function is deprecated).
- Tests never touch a real Cast device or mDNS: `test_cast.py` uses fake device objects (and patches
  `kpod.ui.cast.pychromecast`), `app_runner.py` replaces `CastDevices` with a fixed list.
- Tests never scan the real `/run/media`: patch `kpod.ui.bridge.find_devices` (see `test_bridge.py`,
  `app_runner.py`) and use tmp dirs as devices; a fake iPod is a tmp dir with
  `iPod_Control/Device/SysInfo` holding `ModelNumStr: xC297` and a `FirewireGuid`.

## Hardware-specific values (known limitations)

- `devices.py`: `05ac` (Apple USB vendor id, all iPods) and `/run/media/$USER` (udisks' default).
  **Ubuntu/Debian mount under `/media/$USER`**: devices aren't found there (not handled yet).
- `sync/ipod.py` `SIGNED_MODELS = {"1261": "xB029"}`: USB product id -> a model number libgpod
  knows, used to repair `SysInfo` so the database gets signed. **iPod Classic only**: nano 3G/4G
  (`1262`/`1263`, libgpod models A978/B598) need the same hash58 signature but aren't listed, so
  a reformatted nano would get an unsigned database (silently, no music) and the signature check
  would not catch it. Nano 5G and later need hash72 (libgpod needs extra files): unsupported.
- `sync/formats.py` `IPOD_MAX_RATE = 48000`: iPods don't play higher sample rates.
- Tests use the FireWire GUID `000A270021414D71` and model `xC297`/`xB029` of the user's own
  iPod Classic. Any 16-hex-digit GUID works (libgpod signs with whatever it's given); the GUID is
  already in the pushed history of `device-sync`.

## Packaging

- `packaging/arch/PKGBUILD` builds `kpod-git` (wheel via `python -m build` with `uv_build`, then
  `python -m installer`), with no `check()`: the test suite is too slow for every build (user's
  choice; run `uv run pytest` before releasing). It clones `KPOD_GIT_URL` if set
  (e.g. `file://` + local checkout), the public remote otherwise; it only sees committed code.
- License: AGPL-3.0-or-later (`LICENSE`, `license` in `pyproject.toml` and the PKGBUILD); keep
  them in sync. AGPL is a common license on Arch, so the PKGBUILD doesn't install the text.
- Runtime deps are the system packages (`pyside6`, `kirigami`, `qqc2-desktop-style`,
  `qt6-multimedia(-ffmpeg)`, `python-keyring`, `ffmpeg`; optional `python-dbus`, `libgpod`,
  `python-pychromecast`);
  add new runtime deps there. Non-Python files under `src/kpod/` (QML) are included in the
  wheel automatically by uv_build.

## Checking changes by hand (headless)

For UI work the tests don't cover, run the app the way `test_app.py` does and inspect it:

- `QT_QPA_PLATFORM=offscreen`, temp `XDG_CONFIG_HOME` / `XDG_CACHE_HOME` (never the user's).
- A temp config has no `kdeglobals`, so KDE falls back to Breeze. The user runs **Union**: write
  `[KDE]\nwidgetStyle=Union` to the temp `kdeglobals` and set `QT_QPA_PLATFORMTHEME=kde`.
- `QT_FORCE_STDERR_LOGGING=1`, otherwise Qt sends warnings to the journal when stderr isn't a tty.
- Replace the keyring with an in-memory `keyring.backend.KeyringBackend` (see `MemoryKeyring`).
- Hook `QApplication.exec` to schedule steps with `QTimer.singleShot`; evaluate QML with
  `QQmlExpression(QQmlEngine.contextForObject(window), window, "...")`; screenshots with
  `window.grabWindow()`; keys with `QTest.keyClick(window, ch)` (`keyClicks` is widgets-only).
  Offscreen screenshots can keep stale strips of what was drawn before (e.g. a page behind a
  popup): resize the window by a pixel before grabbing if something looks see-through.
- Check exit code and `coredumpctl list` after runs.
- MPRIS registers on the real session bus: test with a separate dbus-python client process.

## Code style & workflow

- Module docstring on every module; short docstrings on public classes/methods.
- Type hints with modern syntax (`str | None`, `list[str]`, `collections.abc.Callable`).
- Double quotes, lines up to ~110 characters, small functions. Comment Qt/Kirigami workarounds
  with the reason, as above.
- Keep `backend/` free of Qt; public names are re-exported from `kpod/backend/__init__.py`.
- Releases: tag `0.N`, bump `version` in `pyproject.toml` to `0.N.0` and run `uv lock`.
- Don't install anything outside the repo (e.g. the desktop file) unless asked. Don't `rm` paths
  built from shell variables.

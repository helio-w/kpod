# AGENTS.md

Guidance for AI coding agents working on **Kpod**, a small KDE/Kirigami desktop app (Python +
PySide6 + QML) that browses and plays the music of a Navidrome server (Subsonic API): artists,
albums, songs and playlists, with multi-library support, and syncs them to removable devices
(USB drives and stock-firmware iPods).

## Environment & commands

- Python **3.14**, managed with **uv** (`uv_build` backend, src layout).
- PySide6 (incl. QtMultimedia, QtWidgets) and Kirigami come from the **system** packages, never
  from PyPI: PySide6 must match the system Qt that Kirigami is built against. The venv uses
  `--system-site-packages`. **Do not add `pyside6` as a pip/uv dependency.**
- `keyring` is the only PyPI dependency. `dbus-python` (MPRIS) is a system package and optional.
- Device sync uses `ffmpeg` (conversions) and `libgpod` (iPods, through ctypes: no Python bindings),
  both system packages and both optional.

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
    subsonic.py   SubsonicClient (blocking urllib, token auth) + Library/Artist/Album/Song/Playlist
    config.py     server URL/username in config.json, password in the keyring (KWallet)
    search.py     local filtering: normalize() (case/accents/punctuation), search_key(), matches()
    pins.py       PinStore: items pinned to the sidebar, per account, JSON
    queue.py      PlayQueue: ordered items + current index
    covers.py     CoverCache: cover art downloaded to a local file (for MPRIS)
    devices.py    find_devices() (mounts under /run/media/$USER), DeviceStore: per-device settings
    sync.py       make_plan(), sync_device(): manifest on the device, download, ffmpeg, USB/iPod targets
    gpod.py       minimal ctypes binding of libgpod (iTunesDB: tracks, playlists, write)
  ui/             Qt layer
    app.py        entry point (kpod:main -> ui.app.main): QApplication, QML engine, MPRIS, teardown
    bridge.py     Backend (QObject, context property `backend`): models, slots, worker threads
    models.py     DataclassListModel (dataclass fields as roles), FilterModel (QSortFilterProxyModel)
    player.py     Player: QMediaPlayer + PlayQueue, exposed as `backend.player`
    mpris.py      MPRIS2 D-Bus service (dbus-python on the GLib main loop Qt also runs on)
    qml/          Main.qml (window, sidebar, navigation), ListPage.qml (filterable list base),
                  ListItem.qml (shared row style), *Page.qml, DevicePage.qml, PlayerBar.qml, ...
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
- Runtime files (honour XDG env vars): `$XDG_CONFIG_HOME/kpod/config.json` (url, username),
  `$XDG_CONFIG_HOME/kpod/pins.json` (`{"user@url": [pins]}`), `$XDG_CACHE_HOME/kpod/covers/`.
  Password: keyring service `kpod`, key `username@url` (KWallet through Secret Service).
  `$XDG_CONFIG_HOME/kpod/devices.json` (`{"user@url": {fs_uuid: {format, items, library, parallel}}}`).
- Device sync: each device has `DeviceSettings`: picks (artists, albums, playlists, as `Pin`s), or a
  whole `library` (`""` = all; picked playlists still become playlist files), a format
  (`devices.FORMATS`; iPods can't take `original`) and `parallel` downloads (1..`MAX_PARALLEL`). Kpod owns the device: `.kpod/manifest.json` on
  the device maps song id -> path + format fingerprint, so unpicked songs are removed and songs whose
  output changed are converted again; on an iPod, iTunesDB tracks not in the manifest are removed.
  Songs are downloaded (`SubsonicClient.download`, original file) and converted by a
  `ThreadPoolExecutor` (`parallel` workers, at most 2 x `parallel` songs ahead, each in its own dir of
  a local `tempfile.TemporaryDirectory`), then written to the device in order by the sync thread
  (libgpod isn't thread-safe) and deleted locally.
  iPod covers: `CoverFetcher` (one download per album, small cache) feeds
  `itdb_track_set_thumbnails_from_data`; libgpod scales them (gdk-pixbuf) and writes the
  `iPod_Control/Artwork` files on `write()`. Tracks without artwork are planned as `Plan.covers`;
  songs whose album has no cover are marked `no_cover` in the manifest so they aren't retried. Lossy sources are only
  re-encoded when the device can't play them. The manifest (and iPod DB) are saved every
  `CHECKPOINT` songs and in a `finally`, so cancel/unplug/full leave a consistent device.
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
  (`popup(item, x, y)`): the cursor position is unreliable on Wayland. `SearchField.delaySearch`
  waits ~2 s; leave it off.
- **Credentials in URLs**: Subsonic URLs carry the auth token. Never hand them to other processes
  (MPRIS uses `CoverCache` files). Cover URLs use a fixed per-session salt so identical covers share
  a URL and hit Qt's image cache; API calls use a fresh salt.
- **dbus-python**: `dbus.service.Object` uses `self._name` internally; don't use that attribute
  name (overwriting the `BusName` reference released the MPRIS name).
- **libgpod**: structs are declared in `gpod.py` only up to the fields used, from
  `gpod-1.0/gpod/itdb.h`; `test_gpod.py` compiles a C program to check the offsets. Strings set on
  tracks must be `g_strdup`ed (libgpod frees them). Recent iPods (Classic, nano 3G+) need a signed
  DB: libgpod reads the FireWire GUID from `iPod_Control/Device/SysInfo(Extended)` and fails with
  "Couldn't find the iPod firewire ID" without it. **But** with an unknown model (a reformatted iPod
  has an empty `SysInfo`) it silently writes an unsigned DB, which the firmware ignores (sync
  "works", no music). `sync.repair_sysinfo()` adds the GUID (= the iPod's USB serial, from sysfs)
  and a model number for known USB products, and `IpodTarget.commit()` checks the hash58 bytes.
- **Re-exports shadow modules**: `kpod.backend.sync` is the module because the function is named
  `sync_device`; a function named like its module would replace it as a package attribute (and
  break `monkeypatch.setattr("kpod.backend.sync.X")`).
- **`http.client.HTTPException`** (e.g. `RemoteDisconnected`) is not a `URLError`: `SubsonicClient`
  catches it too, or one bad download would abort a whole sync.

## Testing

- `tests/conftest.py` (autouse) points `XDG_CONFIG_HOME` / `XDG_CACHE_HOME` to `tmp_path` and swaps
  the keyring for an in-memory `MemoryKeyring`: tests never touch the user's config or wallet.
  Fixtures: `server` (fake Navidrome), `client`, `qapp` (session `QApplication`), `wait(predicate)`
  (processes Qt events until true; use it for worker-thread results and playback).
- `tests/fake_server.py`: `FakeSubsonic`, a threaded HTTP server with two libraries ("1": 1200
  songs, to exercise paging; "2": 3 songs), a playlist, real PNG covers and a 1 s silent WAV
  stream. It checks token auth and records requests (`server.calls("search3")`). Extend
  `respond()` when the client uses a new endpoint.
- `test_app.py` runs `tests/app_runner.py` in a subprocess: the real `main()` under the **Union**
  style, a few navigation/playback steps as QML expressions, then a window close. It fails on a
  non-zero exit (the Union abort) or any QML warning in stderr. It is skipped if Union isn't
  installed.
- Qt tests `pytest.importorskip` PySide6; backend tests run without Qt. Sync tests need `ffmpeg`,
  iPod tests `libgpod`: both are skipped when missing. Library "2" of the fake server has one FLAC,
  one MP3 and one Opus song (generated with ffmpeg) for format handling.
- Tests never scan the real `/run/media`: patch `kpod.ui.bridge.find_devices` (see `test_bridge.py`,
  `app_runner.py`) and use tmp dirs as devices; a fake iPod is a tmp dir with
  `iPod_Control/Device/SysInfo` holding `ModelNumStr: xC297` and a `FirewireGuid`.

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

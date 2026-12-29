"""The whole app, in a subprocess: navigation, playback, device sync and a clean exit.

Runs with KDE's Union widget style, which aborted at exit under a
QGuiApplication (see docs/agents.md); skipped when Union or Kirigami is missing.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from fake_server import PASSWORD, USER
from kpod.backend import Config, save_config

pytest.importorskip("PySide6.QtWidgets")
WARNING = re.compile(r"\.qml:\d+|qrc:|Traceback|TypeError|ReferenceError|STEP FAILED|corrupted")


def union_available() -> bool:
    from PySide6.QtCore import QLibraryInfo

    styles = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.PluginsPath)) / "styles"
    return any(styles.glob("*Union*"))


@pytest.mark.skipif(not union_available(), reason="KDE Union style not installed")
def test_navigate_play_and_exit_cleanly(server, tmp_path):
    save_config(Config(server.url, USER, PASSWORD))
    config = Path(os.environ["XDG_CONFIG_HOME"])
    (config / "kdeglobals").write_text("[KDE]\nwidgetStyle=Union\n")
    env = {
        **os.environ,
        "QT_QPA_PLATFORM": "offscreen",
        "QT_QPA_PLATFORMTHEME": "kde",
        "QT_FORCE_STDERR_LOGGING": "1",
        "KPOD_TEST_ACCOUNT": f"{USER}@{server.url}",
        "KPOD_TEST_PASSWORD": PASSWORD,
        "KPOD_TEST_DEVICE": str(tmp_path / "stick"),
    }
    (tmp_path / "stick").mkdir()
    result = subprocess.run([sys.executable, str(Path(__file__).with_name("app_runner.py"))],
                            env=env, capture_output=True, text=True, timeout=60)
    problems = [line for line in result.stderr.splitlines() if WARNING.search(line)]
    assert result.returncode == 0, result.stderr[-3000:]
    assert problems == []
    assert server.calls("stream"), "no song was played"
    assert server.calls("getAlbum"), "the album detail pane was not loaded"
    assert server.starred["song"] == {"s1-1"} and server.starred["album"] == {"al2"}, "not liked"
    assert server.calls("updatePlaylist")[0]["songIdToAdd"] == "s1-1", "not added to the playlist"
    assert "p1" not in server.playlists, "the playlist was not deleted"
    states = [q["state"] for q in server.calls("reportPlayback")]
    assert states[:2] == ["starting", "playing"] and states[-1] == "stopped", states  # stopped at exit
    for action in ('Liked song "Song 1"', 'Added 1 song of song "Song 1" to playlist "Faves"',
                   'Deleted playlist "Faves" (p1)', "Playback reports to"):
        assert action in result.stdout, f"{action!r} not logged on stdout"
    if shutil.which("ffmpeg"):
        assert len(list((tmp_path / "stick" / "Music").rglob("*.*"))) == 3, "the device was not synced"

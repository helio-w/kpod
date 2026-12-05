"""Persist connection settings.

Server URL and username go to a JSON file in the XDG config directory; the
password goes to the system keyring (KWallet on Plasma, via Secret Service).
Keyring calls may block (e.g. wallet unlock prompt): avoid the GUI thread.
"""

import json
import os
from dataclasses import dataclass
from pathlib import Path

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

KEYRING_SERVICE = "kpod"


@dataclass
class Config:
    url: str
    username: str
    password: str

    @property
    def keyring_key(self) -> str:
        return f"{self.username}@{self.url}"


class ConfigError(Exception):
    pass


def _path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "kpod" / "config.json"


def _write_file(url: str, username: str) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"url": url, "username": username}, f, indent=2)


def _read_file() -> Config | None:
    try:
        data = json.loads(_path().read_text())
        return Config(data["url"], data["username"], "")
    except (OSError, ValueError, KeyError, TypeError):
        return None


def load_config() -> Config | None:
    config = _read_file()
    if config is None:
        return None
    try:
        password = keyring.get_password(KEYRING_SERVICE, config.keyring_key)
    except KeyringError:
        return None
    if password is None:
        return None
    config.password = password
    return config


def save_config(config: Config) -> None:
    try:
        keyring.set_password(KEYRING_SERVICE, config.keyring_key, config.password)
    except KeyringError as e:
        raise ConfigError(f"Could not store password in the wallet: {e}") from e
    _write_file(config.url, config.username)


def clear_config() -> None:
    config = _read_file()
    if config:
        try:
            keyring.delete_password(KEYRING_SERVICE, config.keyring_key)
        except (PasswordDeleteError, KeyringError):
            pass
    _path().unlink(missing_ok=True)

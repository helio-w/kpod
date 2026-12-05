"""Config: URL/username in a 0600 JSON file, password in the keyring only."""

import json
import os

import pytest
from keyring.errors import KeyringError

from kpod.backend import Config, ConfigError, clear_config, load_config, save_config
from kpod.backend import config as config_module


def test_round_trip(wallet):
    save_config(Config("https://music.example", "me", "secret"))
    path = config_module._path()
    assert json.loads(path.read_text()) == {"url": "https://music.example", "username": "me"}
    assert os.stat(path).st_mode & 0o777 == 0o600
    assert wallet.store == {("kpod", "me@https://music.example"): "secret"}
    assert load_config() == Config("https://music.example", "me", "secret")


def test_missing_or_broken(tmp_path):
    assert load_config() is None
    config_module._path().parent.mkdir(parents=True)
    config_module._path().write_text("{not json")
    assert load_config() is None


def test_no_password_in_wallet(wallet):
    save_config(Config("https://music.example", "me", "secret"))
    wallet.store.clear()
    assert load_config() is None


def test_clear(wallet):
    save_config(Config("https://music.example", "me", "secret"))
    clear_config()
    assert not config_module._path().exists() and wallet.store == {}
    clear_config()  # nothing left: no error


def test_wallet_failure(wallet, monkeypatch):
    def fail(*args):
        raise KeyringError("locked")

    monkeypatch.setattr(wallet, "set_password", fail)
    with pytest.raises(ConfigError, match="wallet"):
        save_config(Config("https://music.example", "me", "secret"))
    assert not config_module._path().exists()

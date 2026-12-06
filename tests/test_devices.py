"""Device detection (from fake mountinfo/sysfs trees) and per-device settings."""

import pytest

from kpod.backend import Device, DeviceStore, Pin, find_devices, formats_for

MOUNTINFO = """\
22 1 259:2 / / rw,relatime shared:1 - ext4 /dev/nvme0n1p2 rw
90 22 8:34 / /run/media/me/iPod\\040de\\040Moi rw,nosuid shared:50 - hfsplus /dev/sdc2 rw
91 22 8:17 / /run/media/me/STICK rw,nosuid shared:51 - vfat /dev/sdb1 rw
92 22 8:49 / /run/media/me/BLANK rw,nosuid shared:52 - vfat /dev/sdd1 rw
93 22 8:65 / /mnt/backup rw shared:53 - ext4 /dev/sde1 rw
"""


@pytest.fixture
def system(tmp_path):
    """Fake /proc/self/mountinfo, /dev/disk/by-uuid, /sys and mount points."""
    dev, by_uuid, media = tmp_path / "dev", tmp_path / "dev/disk/by-uuid", tmp_path / "run/media/me"
    by_uuid.mkdir(parents=True)
    for name, uuid in (("sdc2", "ipod-uuid"), ("sdb1", "stick-uuid"), ("sdd1", "blank-uuid"),
                       ("sde1", "backup-uuid"), ("nvme0n1p2", "root-uuid")):
        (dev / name).touch()
        (by_uuid / uuid).symlink_to(f"../../{name}")
    (media / "iPod de Moi" / "iPod_Control").mkdir(parents=True)
    (media / "STICK").mkdir()
    (media / "BLANK").mkdir()
    # sysfs: sdd1 is a freshly formatted iPod (Apple USB vendor, no iPod_Control yet)
    sys = tmp_path / "sys"
    usb = sys / "devices/usb1/1-1"
    (usb / "host0/block/sdd/sdd1").mkdir(parents=True)
    (usb / "idVendor").write_text("05ac\n")
    (usb / "idProduct").write_text("1261\n")
    (usb / "serial").write_text("000A270021414D71\n")
    (sys / "class/block").mkdir(parents=True)
    (sys / "class/block/sdd1").symlink_to(usb / "host0/block/sdd/sdd1")
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text(MOUNTINFO.replace("/run/media/me", str(media)).replace("/dev/", f"{dev}/"))
    return dict(mountinfo=mountinfo, media=media, by_uuid=by_uuid, sysfs=sys)


def test_find_devices(system):
    devices = find_devices(**system)
    assert [(d.id, d.name, d.kind) for d in devices] == [
        ("blank-uuid", "BLANK", "ipod"), ("ipod-uuid", "iPod de Moi", "ipod"), ("stick-uuid", "STICK", "usb")]
    assert devices[1].mount == str(system["media"] / "iPod de Moi")
    assert (devices[0].usb_product, devices[0].usb_serial) == ("1261", "000A270021414D71")
    assert devices[2].usb_serial == ""  # not an Apple device


def test_no_mountinfo(tmp_path):
    assert find_devices(mountinfo=tmp_path / "missing") == []


IPOD = Device("u1", "iPod", "/x", "ipod")
STICK = Device("u2", "Stick", "/y", "usb")
ALBUM = Pin("album", "al1", "Album 1", "al1")


def test_settings_defaults_and_formats():
    store = DeviceStore("me@a")
    assert store.settings(IPOD).format == "alac" and store.settings(STICK).format == "original"
    assert "original" not in formats_for("ipod")
    with pytest.raises(ValueError):
        store.set_format(IPOD, "original")
    store.set_format(STICK, "mp3_320")
    assert DeviceStore("me@a").settings(STICK).format == "mp3_320"
    assert DeviceStore("you@b").settings(STICK).format == "original"  # per account


def test_toggle_items():
    store = DeviceStore("me@a")
    assert store.toggle_item(IPOD, ALBUM) is True
    assert DeviceStore("me@a").settings(IPOD).items == [ALBUM]
    assert DeviceStore("me@a").settings(STICK).items == []
    assert store.toggle_item(IPOD, ALBUM) is False
    with pytest.raises(ValueError):
        store.toggle_item(IPOD, Pin("song", "s", "Song", ""))


def test_forget_item_on_every_device():
    playlist = Pin("playlist", "p1", "Faves", "")
    DeviceStore("you@b").toggle_item(STICK, playlist)  # another account: kept
    store = DeviceStore("me@a")
    store.toggle_item(IPOD, playlist)
    store.toggle_item(STICK, playlist)
    store.toggle_item(STICK, ALBUM)
    assert store.forget_item("playlist", "p1") == 2
    assert DeviceStore("me@a").settings(IPOD).items == []
    assert DeviceStore("me@a").settings(STICK).items == [ALBUM]
    assert DeviceStore("you@b").settings(STICK).items == [playlist]
    assert store.forget_item("playlist", "p1") == 0


def test_library_and_parallel():
    store = DeviceStore("me@a")
    settings = store.settings(STICK)
    assert settings.library is None and settings.parallel == 4
    store.set_library(STICK, "")
    store.set_parallel(STICK, 99)
    settings = DeviceStore("me@a").settings(STICK)
    assert settings.library == "" and settings.parallel == 8
    store.set_parallel(STICK, 0)
    store.set_library(STICK, None)
    settings = DeviceStore("me@a").settings(STICK)
    assert settings.library is None and settings.parallel == 1

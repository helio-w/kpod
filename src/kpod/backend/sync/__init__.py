"""Sync songs to removable devices: USB drives and stock-firmware iPods (see docs/sync.md).

    formats   what a song becomes on a device (copy or ffmpeg conversion)
    plan      the selection compared with the device's manifest (read-only)
    manifest  what Kpod wrote on a device, stored on the device
    target    the interface of a device; usb and ipod implement it
    artwork   album covers for the iPod
    engine    sync_device(): the steps, the download pool, checkpoints
"""

from .engine import CHECKPOINT, Result, sync_device
from .formats import SyncError, output
from .ipod import is_signed
from .plan import Plan, expand, make_plan

__all__ = ["CHECKPOINT", "Plan", "Result", "SyncError", "expand", "is_signed", "make_plan", "output",
           "sync_device"]

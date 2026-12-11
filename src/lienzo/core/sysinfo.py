"""CPU, memory and disk figures for the system monitor (via psutil)."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass

try:
    import psutil
except ImportError:  # the widget explains how to install it instead of crashing
    psutil = None  # type: ignore[assignment]


@dataclass(frozen=True)
class Snapshot:
    cpu: float  # 0-100
    ram_used: int
    ram_total: int
    disk_used: int
    disk_total: int
    disk_name: str

    @property
    def ram_percent(self) -> float:
        return 100 * self.ram_used / self.ram_total if self.ram_total else 0.0

    @property
    def disk_percent(self) -> float:
        return 100 * self.disk_used / self.disk_total if self.disk_total else 0.0

    @property
    def disk_free(self) -> int:
        return max(0, self.disk_total - self.disk_used)


def available() -> bool:
    return psutil is not None


def system_drive() -> tuple[str, str]:
    """``(path, label)`` of the disk Windows lives on."""
    if sys.platform == "win32":
        drive = os.environ.get("SystemDrive", "C:")
        return drive + "\\", drive
    return "/", "/"


def read() -> Snapshot | None:
    """Current figures, or ``None`` if psutil is missing or the read fails."""
    if psutil is None:
        return None
    path, label = system_drive()
    try:
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage(path)
        cpu = psutil.cpu_percent(interval=None)  # since the previous call: never blocks
    except (OSError, RuntimeError):
        return None
    return Snapshot(
        cpu=float(cpu),
        ram_used=int(memory.total - memory.available),
        ram_total=int(memory.total),
        disk_used=int(disk.used),
        disk_total=int(disk.total),
        disk_name=label,
    )


WIFI, CABLE, OFFLINE = "wifi", "cable", "sin-red"
_WIRELESS_WORDS = ("wi-fi", "wifi", "wlan", "wireless", "inalámbrica", "inalambrica")
_IGNORED_WORDS = ("loopback", "vethernet", "virtualbox", "vmware", "hyper-v", "bluetooth", "tailscale", "zerotier", "wsl")


def network_kind() -> str:
    """How the computer is connected: Wi-Fi, cable or not at all (from the network adapters that are up)."""
    if psutil is None:
        return CABLE
    try:
        stats = psutil.net_if_stats()
    except (OSError, RuntimeError):
        return CABLE
    up = [name for name, info in stats.items() if info.isup and not any(w in name.lower() for w in _IGNORED_WORDS)]
    up = [name for name in up if name.lower() != "lo"]
    if not up:
        return OFFLINE
    if any(any(w in name.lower() for w in _WIRELESS_WORDS) for name in up):
        return WIFI
    return CABLE


def battery() -> tuple[int, bool] | None:
    """``(percent, plugged in)``, or ``None`` on a computer without battery."""
    if psutil is None or not hasattr(psutil, "sensors_battery"):
        return None
    try:
        info = psutil.sensors_battery()
    except (OSError, RuntimeError, NotImplementedError):
        return None
    if info is None:
        return None
    return max(0, min(100, round(info.percent))), bool(info.power_plugged)

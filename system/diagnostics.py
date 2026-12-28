"""System diagnostics and real-time telemetry for ASHBORN (Windows)."""

from __future__ import annotations

import platform
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import psutil


@dataclass(frozen=True)
class BatteryInfo:
    """Battery snapshot when a battery device is available."""

    percent: float
    power_plugged: bool
    seconds_left: int | None

    @property
    def status_label(self) -> str:
        if self.power_plugged:
            return "Charging / AC" if self.percent < 100 else "Full / AC"
        if self.seconds_left is None or self.seconds_left < 0:
            return "Discharging"
        hours, rem = divmod(int(self.seconds_left), 3600)
        minutes = rem // 60
        return f"Discharging ({hours}h {minutes}m left)"


@dataclass(frozen=True)
class SystemSnapshot:
    """Immutable snapshot of current host health and clock metadata."""

    timestamp_iso: str
    date_display: str
    time_display: str
    cpu_percent: float
    cpu_cores: int
    ram_percent: float
    ram_used_gb: float
    ram_total_gb: float
    disk_percent: float
    disk_used_gb: float
    disk_total_gb: float
    battery: BatteryInfo | None
    uptime_seconds: int
    hostname: str
    os_name: str
    network_connected: bool = False
    network_interface: str = "Offline"
    top_processes: tuple[str, ...] = ()

    @property
    def uptime_display(self) -> str:
        days, rem = divmod(max(0, self.uptime_seconds), 86400)
        hours, rem = divmod(rem, 3600)
        minutes = rem // 60
        if days > 0:
            return f"{days}d {hours}h {minutes}m"
        return f"{hours}h {minutes}m"

    def to_context_summary(self) -> str:
        """Concise human-readable status string safe to share with the AI brain."""
        batt = (
            f"{self.battery.percent:.0f}% ({self.battery.status_label})"
            if self.battery is not None
            else "No battery detected (desktop/AC)"
        )
        return (
            f"Time: {self.date_display} {self.time_display} | "
            f"CPU: {self.cpu_percent:.1f}% ({self.cpu_cores} logical cores) | "
            f"RAM: {self.ram_used_gb:.1f}/{self.ram_total_gb:.1f} GB ({self.ram_percent:.1f}%) | "
            f"Disk: {self.disk_used_gb:.1f}/{self.disk_total_gb:.1f} GB ({self.disk_percent:.1f}%) | "
            f"Battery: {batt} | Network: {self.network_interface} | Uptime: {self.uptime_display}"
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp_iso": self.timestamp_iso,
            "date_display": self.date_display,
            "time_display": self.time_display,
            "cpu_percent": self.cpu_percent,
            "cpu_cores": self.cpu_cores,
            "ram_percent": self.ram_percent,
            "ram_used_gb": self.ram_used_gb,
            "ram_total_gb": self.ram_total_gb,
            "disk_percent": self.disk_percent,
            "disk_used_gb": self.disk_used_gb,
            "disk_total_gb": self.disk_total_gb,
            "battery": (
                {
                    "percent": self.battery.percent,
                    "power_plugged": self.battery.power_plugged,
                    "seconds_left": self.battery.seconds_left,
                    "status_label": self.battery.status_label,
                }
                if self.battery is not None
                else None
            ),
            "uptime_display": self.uptime_display,
            "hostname": self.hostname,
            "os_name": self.os_name,
            "network_connected": self.network_connected,
            "network_interface": self.network_interface,
            "top_processes": list(self.top_processes),
        }


def get_network_status() -> tuple[bool, str]:
    """Return `(is_connected, active_interface_name)` without blocking."""
    try:
        stats = psutil.net_if_stats()
    except OSError:
        return (False, "Offline")
    for name, info in stats.items():
        if not info.isup:
            continue
        low = name.lower()
        if "loopback" in low or low.startswith("lo"):
            continue
        return (True, name)
    return (False, "Offline")


def get_top_processes(limit: int = 4) -> tuple[str, ...]:
    """Return a compact list of top memory-consuming processes."""
    procs: list[tuple[float, str]] = []
    try:
        for proc in psutil.process_iter(["name", "memory_percent"]):
            try:
                info = proc.info
                name = (info.get("name") or "").strip()
                mem_pct = float(info.get("memory_percent") or 0.0)
                if name and mem_pct >= 0.5:
                    procs.append((mem_pct, name))
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
    except OSError:
        return ()
    procs.sort(reverse=True)
    return tuple(f"{name} ({pct:.1f}% RAM)" for pct, name in procs[: max(1, limit)])


def _bytes_to_gb(num_bytes: int | float) -> float:
    return round(float(num_bytes) / (1024**3), 2)


def get_battery_info() -> BatteryInfo | None:
    """Return current battery info, or None if unavailable on this machine."""
    try:
        raw = psutil.sensors_battery()
    except (AttributeError, NotImplementedError, OSError):
        return None
    if raw is None:
        return None
    secs = None if raw.secsleft in (psutil.POWER_TIME_UNKNOWN, psutil.POWER_TIME_UNLIMITED) else int(raw.secsleft)
    return BatteryInfo(
        percent=round(float(raw.percent), 1),
        power_plugged=bool(raw.power_plugged),
        seconds_left=secs,
    )


def get_system_snapshot(
    disk_path: str = "C:\\",
    *,
    include_processes: bool = True,
    cached_processes: tuple[str, ...] = (),
) -> SystemSnapshot:
    """Collect a snapshot of CPU, RAM, disk, battery, network, and clock.

    Set `include_processes=False` on frequent UI refreshes to avoid scanning
    every Windows process on every tick.
    """
    now = datetime.now()
    cpu_pct = float(psutil.cpu_percent(interval=None))
    cpu_cores = int(psutil.cpu_count(logical=True) or 1)
    mem = psutil.virtual_memory()

    try:
        disk = psutil.disk_usage(disk_path)
    except OSError:
        disk = psutil.disk_usage(".")

    try:
        boot_ts = psutil.boot_time()
        uptime_secs = max(0, int(now.timestamp() - boot_ts))
    except OSError:
        uptime_secs = 0

    net_ok, net_name = get_network_status()
    top_procs = get_top_processes(limit=3) if include_processes else cached_processes

    return SystemSnapshot(
        timestamp_iso=now.isoformat(timespec="seconds"),
        date_display=now.strftime("%A, %d %b %Y"),
        time_display=now.strftime("%H:%M:%S"),
        cpu_percent=round(cpu_pct, 1),
        cpu_cores=cpu_cores,
        ram_percent=round(float(mem.percent), 1),
        ram_used_gb=_bytes_to_gb(mem.used),
        ram_total_gb=_bytes_to_gb(mem.total),
        disk_percent=round(float(disk.percent), 1),
        disk_used_gb=_bytes_to_gb(disk.used),
        disk_total_gb=_bytes_to_gb(disk.total),
        battery=get_battery_info(),
        uptime_seconds=uptime_secs,
        hostname=platform.node() or "Windows-PC",
        os_name=f"{platform.system()} {platform.release()}".strip(),
        network_connected=net_ok,
        network_interface=net_name,
        top_processes=top_procs,
    )

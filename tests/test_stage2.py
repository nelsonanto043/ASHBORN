"""Automated tests for ASHBORN Stage 2: diagnostics, safe launcher, notifications."""

from __future__ import annotations

from system.diagnostics import BatteryInfo, get_system_snapshot
from system.notifications import NotificationService
from system.windows import (
    ApprovedApp,
    get_approved_app,
    launch_approved_app,
    list_approved_apps,
)


def test_system_snapshot_fields_and_summary() -> None:
    snap = get_system_snapshot()
    assert 0.0 <= snap.cpu_percent <= 100.0
    assert snap.cpu_cores >= 1
    assert 0.0 <= snap.ram_percent <= 100.0
    assert snap.ram_total_gb > 0.0
    assert snap.disk_total_gb > 0.0
    assert ":" in snap.time_display
    assert "CPU:" in snap.to_context_summary()
    assert "RAM:" in snap.to_context_summary()
    as_dict = snap.to_dict()
    assert "cpu_percent" in as_dict
    assert "battery" in as_dict


def test_battery_status_labels() -> None:
    charging = BatteryInfo(percent=65.0, power_plugged=True, seconds_left=None)
    assert "Charging" in charging.status_label
    full = BatteryInfo(percent=100.0, power_plugged=True, seconds_left=None)
    assert "Full" in full.status_label
    discharging = BatteryInfo(percent=50.0, power_plugged=False, seconds_left=5400)
    assert "1h 30m" in discharging.status_label


def test_approved_apps_allow_list_and_confirmation_gate() -> None:
    apps = list_approved_apps()
    assert len(apps) >= 5
    assert get_approved_app("notepad") is not None
    assert get_approved_app("NOTEPAD") is not None

    launched: list[str] = []

    def fake_spawn(app: ApprovedApp) -> None:
        launched.append(app.app_id)

    # Unapproved / arbitrary command must be blocked outright.
    blocked = launch_approved_app("cmd.exe /c del *", spawner=fake_spawn)
    assert blocked.ok is False
    assert "Blocked" in blocked.message
    assert launched == []

    # Non-consequential app launches immediately.
    ok_res = launch_approved_app("notepad", spawner=fake_spawn)
    assert ok_res.ok is True
    assert launched == ["notepad"]

    # Consequential app requires explicit confirmation.
    needs_confirm = launch_approved_app("task_manager", confirmed=False, spawner=fake_spawn)
    assert needs_confirm.ok is False
    assert needs_confirm.confirmation_required is True
    assert launched == ["notepad"]

    confirmed_res = launch_approved_app("task_manager", confirmed=True, spawner=fake_spawn)
    assert confirmed_res.ok is True
    assert launched == ["notepad", "task_manager"]


def test_notification_service_tray_and_fallback() -> None:
    service = NotificationService()
    rec1 = service.notify("ASHBORN", "System ready", duration_ms=500)
    assert rec1.delivered_via == "log"
    assert rec1.duration_ms == 1000  # clamped minimum

    captured: list[tuple[str, str, int]] = []
    service.set_tray_callback(lambda t, m, d: captured.append((t, m, d)))
    rec2 = service.notify("Alert", "CPU elevated", duration_ms=3500)
    assert rec2.delivered_via == "tray"
    assert captured == [("Alert", "CPU elevated", 3500)]

    # Failing tray callback degrades cleanly to log.
    def boom(_t: str, _m: str, _d: int) -> None:
        raise RuntimeError("tray closed")

    service.set_tray_callback(boom)
    rec3 = service.notify("Fallback", "Still safe")
    assert rec3.delivered_via == "log"
    assert len(service.history) == 3

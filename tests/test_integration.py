"""Automated tests for ASHBORN Windows 11 laptop integration features."""

from __future__ import annotations

from pathlib import Path

from system.diagnostics import get_network_status, get_system_snapshot
from system.windows import (
    get_approved_app,
    is_autostart_enabled,
    launch_approved_app,
    match_safe_command,
    set_autostart_enabled,
)


def test_safe_command_router_matches_laptop_actions_only() -> None:
    assert match_safe_command("battery status") is not None
    assert match_safe_command("battery status").target == "battery"  # type: ignore[union-attr]
    assert match_safe_command("open notepad").target == "notepad"  # type: ignore[union-attr]
    assert match_safe_command("wifi settings").target == "wifi_settings"  # type: ignore[union-attr]
    assert match_safe_command("mute volume").target == "volume_mute"  # type: ignore[union-attr]
    assert match_safe_command("lock laptop").target == "lock_screen"  # type: ignore[union-attr]
    assert match_safe_command("shutdown my laptop").target == "shutdown_laptop"  # type: ignore[union-attr]
    assert match_safe_command("restart my laptop").target == "restart_laptop"  # type: ignore[union-attr]
    assert match_safe_command("cancel shutdown").target == "cancel_shutdown"  # type: ignore[union-attr]

    # Arbitrary or normal chat queries must NOT match local execution.
    assert match_safe_command("run powershell rm -rf /") is None
    assert match_safe_command("explain quantum computing") is None


def test_consequential_laptop_controls_require_confirmation() -> None:
    for app_id in ("lock_screen", "sleep_laptop", "shutdown_laptop", "restart_laptop", "task_manager", "terminal"):
        app = get_approved_app(app_id)
        assert app is not None
        assert app.requires_confirmation is True
        res = launch_approved_app(app_id, confirmed=False, spawner=lambda _a: None)
        assert res.ok is False
        assert res.confirmation_required is True


def test_diagnostics_includes_network_and_top_processes() -> None:
    connected, iface = get_network_status()
    assert isinstance(connected, bool)
    assert isinstance(iface, str) and len(iface) > 0

    snap = get_system_snapshot()
    assert isinstance(snap.network_interface, str)
    assert "Network:" in snap.to_context_summary()
    assert isinstance(snap.top_processes, tuple)


def test_autostart_toggle_with_temp_shortcut(tmp_path: Path) -> None:
    fake_lnk = tmp_path / "ASHBORN.lnk"
    assert is_autostart_enabled(fake_lnk) is False

    ok, _msg = set_autostart_enabled(True, shortcut_path=fake_lnk)
    assert ok is True
    assert is_autostart_enabled(fake_lnk) is True

    ok_off, _msg2 = set_autostart_enabled(False, shortcut_path=fake_lnk)
    assert ok_off is True
    assert is_autostart_enabled(fake_lnk) is False

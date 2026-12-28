"""Safe Windows 11 laptop integration for ASHBORN.

Security model:
- Strict allow-list only (`APPROVED_APPS` and `SAFE_LAPTOP_ACTIONS`).
- Never executes arbitrary AI-generated shell or terminal commands.
- Consequential actions (Task Manager, Terminal, Lock Screen, Sleep) require
  explicit user confirmation before executing.
- Startup integration uses the user's own Startup folder (`shell:startup`)
  without requiring Administrator privileges or modifying system registries.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from core.config import ASSETS_DIR, PROJECT_ROOT

# Windows virtual-key codes for safe system media volume control.
_VK_VOLUME_MUTE = 0xAD
_VK_VOLUME_DOWN = 0xAE
_VK_VOLUME_UP = 0xAF
_KEYEVENTF_KEYUP = 0x0002

STARTUP_SHORTCUT_NAME = "ASHBORN.lnk"


@dataclass(frozen=True)
class ApprovedApp:
    """Metadata describing an approved desktop application, folder, or laptop action."""

    app_id: str
    display_name: str
    category: str
    description: str
    command: tuple[str, ...] | None = None
    uri: str | None = None
    folder_name: str | None = None
    builtin_action: str | None = None
    requires_confirmation: bool = False


APPROVED_APPS: dict[str, ApprovedApp] = {
    # Productivity & Core Apps
    "notepad": ApprovedApp(
        app_id="notepad",
        display_name="Notepad",
        category="Productivity",
        description="Launch Windows Notepad text editor.",
        command=("notepad.exe",),
    ),
    "calculator": ApprovedApp(
        app_id="calculator",
        display_name="Calculator",
        category="Utilities",
        description="Launch Windows Calculator.",
        command=("calc.exe",),
    ),
    "paint": ApprovedApp(
        app_id="paint",
        display_name="Paint",
        category="Creative",
        description="Open Windows Paint.",
        command=("mspaint.exe",),
    ),
    "vscode": ApprovedApp(
        app_id="vscode",
        display_name="VS Code",
        category="Developer",
        description="Open Visual Studio Code if installed.",
        command=("code",),
    ),
    "browser": ApprovedApp(
        app_id="browser",
        display_name="Default Browser",
        category="Web",
        description="Open the default Windows web browser.",
        uri="https://www.google.com",
    ),
    # Files & Folders
    "explorer": ApprovedApp(
        app_id="explorer",
        display_name="File Explorer",
        category="Files",
        description="Open Windows File Explorer.",
        command=("explorer.exe",),
    ),
    "downloads": ApprovedApp(
        app_id="downloads",
        display_name="Downloads Folder",
        category="Files",
        description="Open your Downloads folder.",
        folder_name="Downloads",
    ),
    "documents": ApprovedApp(
        app_id="documents",
        display_name="Documents Folder",
        category="Files",
        description="Open your Documents folder.",
        folder_name="Documents",
    ),
    # Windows 11 Settings
    "settings": ApprovedApp(
        app_id="settings",
        display_name="Windows Settings",
        category="Settings",
        description="Open the Windows 11 Settings app.",
        uri="ms-settings:",
    ),
    "wifi_settings": ApprovedApp(
        app_id="wifi_settings",
        display_name="Wi-Fi Settings",
        category="Settings",
        description="Open Windows Wi-Fi network settings.",
        uri="ms-settings:network-wifi",
    ),
    "bluetooth_settings": ApprovedApp(
        app_id="bluetooth_settings",
        display_name="Bluetooth Settings",
        category="Settings",
        description="Open Windows Bluetooth device settings.",
        uri="ms-settings:bluetooth",
    ),
    "display_settings": ApprovedApp(
        app_id="display_settings",
        display_name="Display & Brightness",
        category="Settings",
        description="Open Windows display and brightness settings.",
        uri="ms-settings:display",
    ),
    "battery_settings": ApprovedApp(
        app_id="battery_settings",
        display_name="Power & Battery",
        category="Settings",
        description="Open Windows power and battery settings.",
        uri="ms-settings:powersleep",
    ),
    "sound_settings": ApprovedApp(
        app_id="sound_settings",
        display_name="Sound Settings",
        category="Settings",
        description="Open Windows audio and microphone settings.",
        uri="ms-settings:sound",
    ),
    # Safe Laptop Controls
    "screenshot": ApprovedApp(
        app_id="screenshot",
        display_name="Snip & Screenshot",
        category="Controls",
        description="Open the Windows Snipping Tool screen capture overlay.",
        uri="ms-screenclip:",
    ),
    "volume_up": ApprovedApp(
        app_id="volume_up",
        display_name="Volume Up",
        category="Controls",
        description="Increase laptop system volume.",
        builtin_action="volume_up",
    ),
    "volume_down": ApprovedApp(
        app_id="volume_down",
        display_name="Volume Down",
        category="Controls",
        description="Decrease laptop system volume.",
        builtin_action="volume_down",
    ),
    "volume_mute": ApprovedApp(
        app_id="volume_mute",
        display_name="Mute System Audio",
        category="Controls",
        description="Toggle laptop speaker mute.",
        builtin_action="volume_mute",
    ),
    # Consequential System Actions (ALWAYS require confirmation)
    "task_manager": ApprovedApp(
        app_id="task_manager",
        display_name="Task Manager",
        category="System",
        description="Open Windows Task Manager (requires confirmation).",
        command=("taskmgr.exe",),
        requires_confirmation=True,
    ),
    "terminal": ApprovedApp(
        app_id="terminal",
        display_name="Windows Terminal",
        category="Developer",
        description="Open Windows Terminal or PowerShell (requires confirmation).",
        command=("wt.exe",),
        requires_confirmation=True,
    ),
    "lock_screen": ApprovedApp(
        app_id="lock_screen",
        display_name="Lock Laptop",
        category="System",
        description="Lock your Windows session immediately (requires confirmation).",
        builtin_action="lock_screen",
        requires_confirmation=True,
    ),
    "sleep_laptop": ApprovedApp(
        app_id="sleep_laptop",
        display_name="Sleep Laptop",
        category="System",
        description="Put your laptop into sleep mode (requires confirmation).",
        builtin_action="sleep_laptop",
        requires_confirmation=True,
    ),
    "shutdown_laptop": ApprovedApp(
        app_id="shutdown_laptop",
        display_name="Shutdown Laptop",
        category="System",
        description="Shut down Windows in 15 seconds (requires confirmation; run 'cancel shutdown' to abort).",
        command=("shutdown.exe", "/s", "/t", "15"),
        requires_confirmation=True,
    ),
    "restart_laptop": ApprovedApp(
        app_id="restart_laptop",
        display_name="Restart Laptop",
        category="System",
        description="Restart Windows in 15 seconds (requires confirmation; run 'cancel shutdown' to abort).",
        command=("shutdown.exe", "/r", "/t", "15"),
        requires_confirmation=True,
    ),
    "cancel_shutdown": ApprovedApp(
        app_id="cancel_shutdown",
        display_name="Cancel Shutdown",
        category="System",
        description="Abort a scheduled Windows shutdown or restart.",
        command=("shutdown.exe", "/a"),
        requires_confirmation=False,
    ),
}


@dataclass(frozen=True)
class LaunchResult:
    """Outcome of attempting to launch an approved application or action."""

    ok: bool
    app_id: str
    message: str
    confirmation_required: bool = False


@dataclass(frozen=True)
class MatchedCommand:
    """Deterministic local command match (never arbitrary shell execution)."""

    kind: str  # "app" or "status"
    target: str  # app_id or diagnostic topic ("summary", "battery", "cpu", "ram", "time", "network")


def list_approved_apps() -> list[ApprovedApp]:
    """Return all approved applications sorted cleanly for UI display."""
    return sorted(APPROVED_APPS.values(), key=lambda app: (app.category, app.display_name))


def get_approved_app(app_id: str) -> ApprovedApp | None:
    """Look up an approved application by ID (case-insensitive)."""
    return APPROVED_APPS.get(app_id.strip().lower())


def match_safe_command(text: str) -> MatchedCommand | None:
    """Match simple explicit laptop commands to allow-listed actions or telemetry.

    Returns None for normal conversational queries so they route to Gemini.
    """
    cleaned = " ".join(text.strip().lower().strip(".!?").split())
    if not cleaned:
        return None

    # Diagnostic queries (safe, read-only)
    if cleaned in {"status", "system status", "laptop status", "check status", "diagnostics", "run diagnostics"}:
        return MatchedCommand("status", "summary")
    if cleaned in {"battery", "battery status", "check battery", "battery level", "how much battery"}:
        return MatchedCommand("status", "battery")
    if cleaned in {"cpu", "cpu usage", "check cpu"}:
        return MatchedCommand("status", "cpu")
    if cleaned in {"ram", "memory", "ram usage", "memory usage", "check ram"}:
        return MatchedCommand("status", "ram")
    if cleaned in {"time", "date", "what time is it", "current time", "what is the date"}:
        return MatchedCommand("status", "time")
    if cleaned in {"wifi", "network", "internet", "network status", "check wifi"}:
        return MatchedCommand("status", "network")

    # Safe laptop controls & app launches (exact or prefix match)
    phrase_map: dict[str, str] = {
        "open notepad": "notepad",
        "launch notepad": "notepad",
        "open calculator": "calculator",
        "open calc": "calculator",
        "open paint": "paint",
        "open vscode": "vscode",
        "open vs code": "vscode",
        "open browser": "browser",
        "open chrome": "browser",
        "open explorer": "explorer",
        "open file explorer": "explorer",
        "open files": "explorer",
        "open downloads": "downloads",
        "open documents": "documents",
        "open settings": "settings",
        "open windows settings": "settings",
        "wifi settings": "wifi_settings",
        "open wifi settings": "wifi_settings",
        "bluetooth settings": "bluetooth_settings",
        "open bluetooth": "bluetooth_settings",
        "display settings": "display_settings",
        "brightness settings": "display_settings",
        "battery settings": "battery_settings",
        "power settings": "battery_settings",
        "sound settings": "sound_settings",
        "audio settings": "sound_settings",
        "take screenshot": "screenshot",
        "screenshot": "screenshot",
        "snip screen": "screenshot",
        "volume up": "volume_up",
        "increase volume": "volume_up",
        "turn up volume": "volume_up",
        "volume down": "volume_down",
        "decrease volume": "volume_down",
        "turn down volume": "volume_down",
        "mute volume": "volume_mute",
        "mute system": "volume_mute",
        "mute audio": "volume_mute",
        "open task manager": "task_manager",
        "task manager": "task_manager",
        "open terminal": "terminal",
        "open powershell": "terminal",
        "lock laptop": "lock_screen",
        "lock screen": "lock_screen",
        "lock pc": "lock_screen",
        "sleep laptop": "sleep_laptop",
        "put laptop to sleep": "sleep_laptop",
        "sleep pc": "sleep_laptop",
        "shutdown": "shutdown_laptop",
        "shut down": "shutdown_laptop",
        "shutdown laptop": "shutdown_laptop",
        "shutdown my laptop": "shutdown_laptop",
        "shut down laptop": "shutdown_laptop",
        "shut down my laptop": "shutdown_laptop",
        "shutdown pc": "shutdown_laptop",
        "power off": "shutdown_laptop",
        "turn off laptop": "shutdown_laptop",
        "turn off my laptop": "shutdown_laptop",
        "restart": "restart_laptop",
        "restart laptop": "restart_laptop",
        "restart my laptop": "restart_laptop",
        "reboot": "restart_laptop",
        "reboot laptop": "restart_laptop",
        "cancel shutdown": "cancel_shutdown",
        "abort shutdown": "cancel_shutdown",
        "cancel restart": "cancel_shutdown",
    }
    app_id = phrase_map.get(cleaned)
    if app_id is not None:
        return MatchedCommand("app", app_id)
    return None


def _send_media_key(vk_code: int, presses: int = 1) -> None:
    if sys.platform != "win32":
        raise OSError("System volume keys are only supported on Windows.")
    user32 = ctypes.windll.user32
    for _ in range(max(1, presses)):
        user32.keybd_event(vk_code, 0, 0, 0)
        user32.keybd_event(vk_code, 0, _KEYEVENTF_KEYUP, 0)


def _run_builtin_action(action: str) -> None:
    if sys.platform != "win32":
        raise OSError("Built-in laptop controls are only supported on Windows.")
    if action == "volume_up":
        _send_media_key(_VK_VOLUME_UP, presses=3)
    elif action == "volume_down":
        _send_media_key(_VK_VOLUME_DOWN, presses=3)
    elif action == "volume_mute":
        _send_media_key(_VK_VOLUME_MUTE, presses=1)
    elif action == "lock_screen":
        ctypes.windll.user32.LockWorkStation()
    elif action == "sleep_laptop":
        ctypes.windll.powrprof.SetSuspendState(0, 1, 0)
    else:
        raise ValueError(f"Unknown built-in action: {action}")


def _default_spawn(app: ApprovedApp) -> None:
    """Execute an approved app, URI, folder, or safe Win32 action without a shell."""
    if app.builtin_action:
        _run_builtin_action(app.builtin_action)
        return

    if app.folder_name:
        target = Path.home() / app.folder_name
        if not target.exists():
            raise FileNotFoundError(f"Folder not found: {target}")
        if sys.platform == "win32" and hasattr(os, "startfile"):
            os.startfile(str(target))  # noqa: S606 - strictly allow-listed user folder
            return
        raise OSError("Folder launching is only supported on Windows.")

    if app.uri:
        if sys.platform == "win32" and hasattr(os, "startfile"):
            os.startfile(app.uri)  # noqa: S606 - strictly allow-listed URI
            return
        raise OSError("URI launching is only supported on Windows.")

    if not app.command:
        raise ValueError(f"Approved app '{app.app_id}' has no launch target.")

    exe = app.command[0]
    resolved = shutil.which(exe)
    if resolved is None:
        if app.app_id == "terminal":
            ps_path = shutil.which("powershell.exe")
            if ps_path:
                resolved = ps_path
            else:
                raise FileNotFoundError("Neither Windows Terminal nor PowerShell was found.")
        else:
            raise FileNotFoundError(f"Executable '{exe}' was not found on this system.")

    subprocess.Popen(
        [resolved, *app.command[1:]],
        shell=False,
        close_fds=True,
    )


def launch_approved_app(
    app_id: str,
    *,
    confirmed: bool = False,
    spawner: Callable[[ApprovedApp], None] | None = None,
) -> LaunchResult:
    """Launch an allow-listed application or safe laptop control.

    Rejects unknown IDs outright and enforces confirmation flags for
    consequential system actions (Task Manager, Terminal, Lock, Sleep).
    """
    normalized = app_id.strip().lower()
    app = APPROVED_APPS.get(normalized)
    if app is None:
        return LaunchResult(
            ok=False,
            app_id=normalized,
            message=f"Blocked: '{app_id}' is not in the approved applications list.",
        )

    if app.requires_confirmation and not confirmed:
        return LaunchResult(
            ok=False,
            app_id=app.app_id,
            confirmation_required=True,
            message=f"Confirmation required before running {app.display_name}.",
        )

    launcher = spawner or _default_spawn
    try:
        launcher(app)
    except Exception as exc:  # pragma: no cover - defensive runtime guard
        return LaunchResult(
            ok=False,
            app_id=app.app_id,
            message=f"Could not execute {app.display_name}: {exc}",
        )

    return LaunchResult(
        ok=True,
        app_id=app.app_id,
        message=f"Executed {app.display_name}.",
    )


# ---------------------------------------------------------------------------
# Windows Login Auto-Start (user Startup folder — no admin required)
# ---------------------------------------------------------------------------


def get_startup_shortcut_path() -> Path:
    """Return the path to ASHBORN's shortcut in the current user's Startup folder."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / STARTUP_SHORTCUT_NAME
    return Path.home() / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / STARTUP_SHORTCUT_NAME


def is_autostart_enabled(shortcut_path: Path | None = None) -> bool:
    """Return True if ASHBORN is registered to launch automatically on sign-in."""
    path = shortcut_path or get_startup_shortcut_path()
    return path.exists()


def set_autostart_enabled(enabled: bool, shortcut_path: Path | None = None) -> tuple[bool, str]:
    """Enable or disable automatic launch on Windows sign-in via Startup folder."""
    path = shortcut_path or get_startup_shortcut_path()
    if not enabled:
        try:
            if path.exists():
                path.unlink()
            return (True, "Auto-start on Windows sign-in disabled.")
        except OSError as exc:
            return (False, f"Could not remove startup shortcut: {exc}")

    if sys.platform != "win32":
        return (False, "Auto-start setup is only supported on Windows.")

    pythonw = PROJECT_ROOT / ".venv" / "Scripts" / "pythonw.exe"
    if not pythonw.exists():
        pythonw = Path(sys.executable)
    main_script = PROJECT_ROOT / "main.py"
    icon_file = ASSETS_DIR / "ashborn.ico"

    path.parent.mkdir(parents=True, exist_ok=True)
    ps_script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$s = $ws.CreateShortcut('{str(path).replace(chr(39), chr(39)*2)}'); "
        f"$s.TargetPath = '{str(pythonw).replace(chr(39), chr(39)*2)}'; "
        f"$s.Arguments = '\"{str(main_script).replace(chr(39), chr(39)*2)}\"'; "
        f"$s.WorkingDirectory = '{str(PROJECT_ROOT).replace(chr(39), chr(39)*2)}'; "
        + (
            f"$s.IconLocation = '{str(icon_file).replace(chr(39), chr(39)*2)},0'; "
            if icon_file.exists()
            else ""
        )
        + "$s.Description = 'Launch ASHBORN automatically in the background'; "
        "$s.Save()"
    )
    try:
        res = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", ps_script],
            shell=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if res.returncode != 0:
            return (False, f"Could not create startup shortcut: {res.stderr.strip()}")
        return (True, "ASHBORN will now launch automatically when you sign in.")
    except Exception as exc:
        return (False, f"Could not enable auto-start: {exc}")

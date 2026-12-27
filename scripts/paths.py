"""Cross-platform paths and small file helpers for the Drama / Discovery audio-drama dashboard."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
DASHBOARD = ROOT / "dashboard"
COVERS = DASHBOARD / "covers"
STATE = ROOT / "discovery_state.json"
META = ROOT / "dashboard_meta.json"
DEFAULT_OUT = DASHBOARD / "podcast-discovery.html"
SERVICE_NAME = "com.drama.discovery-dashboard"


def _local_app_data() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    if base:
        return Path(base)
    return Path.home() / "AppData" / "Local"


def log_path() -> Path:
    override = os.environ.get("ORBIT_DASHBOARD_LOG")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        return _local_app_data() / "drama-discovery-dashboard.log"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Logs" / "drama-discovery-dashboard.log"
    base = os.environ.get("XDG_STATE_HOME")
    directory = Path(base).expanduser() if base else Path.home() / ".local" / "state"
    return directory / "drama-discovery" / "drama-discovery-dashboard.log"


def state_dir() -> Path:
    if sys.platform == "win32":
        return _local_app_data() / "drama-discovery"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "drama-discovery"
    base = os.environ.get("XDG_STATE_HOME")
    directory = Path(base).expanduser() if base else Path.home() / ".local" / "state"
    return directory / "drama-discovery"


def pid_file() -> Path:
    return state_dir() / "dashboard.pid"


def write_text(path: Path, text: str) -> None:
    """Write UTF-8 text with LF endings on every platform."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def which_pythonw() -> str:
    """Return pythonw next to the running interpreter when available."""
    executable = Path(sys.executable)
    if sys.platform == "win32":
        candidate = executable.with_name("pythonw.exe")
        if candidate.exists():
            return str(candidate)
    return str(executable)

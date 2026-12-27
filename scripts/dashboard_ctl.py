"""Start, stop, inspect and install the Drama / Discovery audio-drama dashboard service.

Works on Windows, macOS and Linux. The server itself is a loopback-only static
HTTP service; this module only manages that process and its login launcher.
"""

from __future__ import annotations

import argparse
import json
import os
import plistlib
import shutil
import signal
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths

DEFAULT_PORT = 10000
WINDOWS_TASK_NAME = "Drama Discovery dashboard watchdog"
WINDOWS_STARTUP_NAME = "drama-discovery-dashboard.vbs"


def service_port() -> int:
    try:
        meta = json.loads(paths.META.read_text(encoding="utf-8"))
        return int(meta.get("service_port") or DEFAULT_PORT)
    except Exception:
        return DEFAULT_PORT


def service_url() -> str:
    return f"http://127.0.0.1:{service_port()}/"


def listening(port: int | None = None) -> bool:
    port = port or service_port()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.35)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def wait_for(state: bool, timeout: float = 6.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if listening() is state:
            return True
        time.sleep(0.15)
    return listening() is state


def read_pid() -> int | None:
    try:
        value = paths.pid_file().read_text(encoding="utf-8").strip()
        return int(value)
    except (OSError, ValueError):
        return None


def clear_pid() -> None:
    try:
        paths.pid_file().unlink()
    except OSError:
        pass


def log_line(message: str) -> None:
    log = paths.log_path()
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().astimezone().isoformat(timespec="seconds")
        with open(log, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(f"{stamp} {message}\n")
    except OSError:
        pass


def spawn_server() -> bool:
    """Start the hidden server if the port is free. Returns True when started."""
    if listening():
        return False
    hidden = paths.SCRIPTS / "dashboard_hidden.pyw"
    executable = paths.which_pythonw()
    kwargs = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            | getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        )
    else:
        kwargs["start_new_session"] = True
    try:
        subprocess.Popen([executable, str(hidden)], **kwargs)
    except OSError as error:
        log_line(f"dashboard start failed: {type(error).__name__}: {error}")
        return False
    return wait_for(True)


def _macos_bootout() -> bool:
    domain = f"gui/{os.getuid()}"
    result = subprocess.run(
        ["launchctl", "bootout", f"{domain}/{paths.SERVICE_NAME}"],
        capture_output=True,
        text=True,
    )
    return result.returncode == 0


def _macos_bootstrap() -> bool:
    plist_path = _launch_agent_path()
    domain = f"gui/{os.getuid()}"
    result = subprocess.run(
        ["launchctl", "bootstrap", domain, str(plist_path)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        result = subprocess.run(
            ["launchctl", "kickstart", "-k", f"{domain}/{paths.SERVICE_NAME}"],
            capture_output=True,
            text=True,
        )
    subprocess.run(
        ["launchctl", "enable", f"{domain}/{paths.SERVICE_NAME}"],
        capture_output=True,
        text=True,
    )
    return result.returncode == 0


def start_service() -> bool:
    """Start through the installed macOS agent when present, else directly."""
    if sys.platform == "darwin" and _launch_agent_path().exists():
        _macos_bootstrap()
        if wait_for(True, timeout=5.0):
            return True
    return spawn_server()


def stop_server() -> bool:
    """Stop a server tracked by its launch agent, pid file, or lsof."""
    if not listening():
        clear_pid()
        return True
    if sys.platform == "darwin" and _launch_agent_path().exists():
        _macos_bootout()
        if wait_for(False, timeout=4.0):
            clear_pid()
            return True
    pid = read_pid()
    if pid is None and sys.platform != "win32" and shutil.which("lsof"):
        try:
            result = subprocess.run(
                ["lsof", "-ti", f"tcp:{service_port()}", "-sTCP:LISTEN"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            pids = [int(line) for line in result.stdout.split() if line.strip().isdigit()]
            pid = pids[0] if pids else None
        except Exception:
            pid = None
    if pid is not None:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
        if wait_for(False, timeout=4.0):
            clear_pid()
            return True
        if sys.platform != "win32":
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
            if wait_for(False, timeout=2.0):
                clear_pid()
                return True
    return False


def print_status() -> int:
    up = listening()
    print(f"status:  {'running' if up else 'stopped'}")
    print(f"url:     {service_url()}")
    print(f"root:    {paths.ROOT}")
    print(f"log:     {paths.log_path()}")
    pid = read_pid()
    if pid is not None:
        print(f"pid:     {pid}")
    return 0 if up else 1


def _tail_log(lines: int = 80) -> None:
    log = paths.log_path()
    print(f"log: {log}")
    try:
        content = log.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        print("(no log yet)")
        return
    if content:
        print("\n".join(content[-lines:]))


def _launch_agent_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{paths.SERVICE_NAME}.plist"


def _macos_install() -> int:
    plist_path = _launch_agent_path()
    plist_path.parent.mkdir(parents=True, exist_ok=True)
    launch_log = paths.log_path().with_name("drama-discovery-launchd.log")
    launch_log.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "Label": paths.SERVICE_NAME,
        "ProgramArguments": [
            paths.which_pythonw(),
            str(paths.SCRIPTS / "dashboard_hidden.pyw"),
        ],
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ProcessType": "Background",
        "StandardOutPath": str(launch_log),
        "StandardErrorPath": str(launch_log),
    }
    with open(plist_path, "wb") as handle:
        plistlib.dump(payload, handle)
    domain = f"gui/{os.getuid()}"
    subprocess.run(
        ["launchctl", "bootout", f"{domain}/{paths.SERVICE_NAME}"],
        capture_output=True,
        text=True,
    )
    if not _macos_bootstrap():
        # Older macOS may not support bootstrap; fall back to load -w.
        legacy = subprocess.run(
            ["launchctl", "load", "-w", str(plist_path)],
            capture_output=True,
            text=True,
        )
        if legacy.returncode != 0 and not listening():
            print(f"launchctl load failed: {legacy.stderr.strip()}")
            return 1
    wait_for(True, timeout=5.0)
    print(f"installed: {plist_path}")
    print(f"service:   {paths.SERVICE_NAME} in {domain}")
    print(f"status:    {'running' if listening() else 'loaded, not listening yet'}")
    print(f"log:       {paths.log_path()}")
    return 0


def _macos_uninstall() -> int:
    plist_path = _launch_agent_path()
    domain = f"gui/{os.getuid()}"
    subprocess.run(
        ["launchctl", "bootout", f"{domain}/{paths.SERVICE_NAME}"],
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["launchctl", "unload", "-w", str(plist_path)],
        capture_output=True,
        text=True,
    )
    try:
        plist_path.unlink()
    except FileNotFoundError:
        pass
    if listening():
        stop_server()
    print(f"removed: {plist_path}")
    return 0


def _windows_vbs() -> str:
    pythonw = paths.which_pythonw()
    hidden = str(paths.SCRIPTS / "dashboard_hidden.pyw")
    return (
        'Set sh = CreateObject("WScript.Shell")\r\n'
        f'sh.Run """{pythonw}"" ""{hidden}""", 0, False\r\n'
    )


def _windows_startup_path() -> Path:
    appdata = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
    return appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / WINDOWS_STARTUP_NAME


def _windows_install() -> int:
    startup = _windows_startup_path()
    startup.parent.mkdir(parents=True, exist_ok=True)
    with open(startup, "w", encoding="utf-8", newline="") as handle:
        handle.write(_windows_vbs())
    pythonw = paths.which_pythonw()
    watchdog = str(paths.SCRIPTS / "dashboard_watchdog.py")
    command = f'"{pythonw}" "{watchdog}"'
    subprocess.run(
        [
            "schtasks", "/Create", "/TN", WINDOWS_TASK_NAME, "/SC", "MINUTE",
            "/MO", "1", "/TR", command, "/F",
        ],
        capture_output=True,
        text=True,
    )
    spawn_server()
    print(f"installed: {startup}")
    print(f"task:      {WINDOWS_TASK_NAME} (every minute)")
    print(f"status:    {'running' if listening() else 'not listening'}")
    print(f"log:       {paths.log_path()}")
    return 0


def _windows_uninstall() -> int:
    startup = _windows_startup_path()
    try:
        startup.unlink()
    except FileNotFoundError:
        pass
    subprocess.run(
        ["schtasks", "/Delete", "/TN", WINDOWS_TASK_NAME, "/F"],
        capture_output=True,
        text=True,
    )
    stop_server()
    print(f"removed: {startup}")
    print(f"removed task: {WINDOWS_TASK_NAME}")
    return 0


def install_service() -> int:
    if sys.platform == "darwin":
        return _macos_install()
    if sys.platform == "win32":
        return _windows_install()
    print(
        "Automatic login install is supported on Windows and macOS. "
        "On this platform run `dashboard_ctl.py start` or `serve`."
    )
    return 2


def uninstall_service() -> int:
    if sys.platform == "darwin":
        return _macos_uninstall()
    if sys.platform == "win32":
        return _windows_uninstall()
    print("No automatic login install to remove on this platform.")
    return 2


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage the Drama / Discovery audio-drama dashboard.")
    parser.add_argument(
        "command",
        choices=["start", "stop", "restart", "status", "serve", "logs", "install", "uninstall"],
    )
    parser.add_argument("-n", "--lines", type=int, default=80, help="log lines for `logs`")
    args = parser.parse_args()

    if args.command == "status":
        return print_status()
    if args.command == "start":
        if listening():
            print(f"already running at {service_url()}")
            return 0
        if not start_service():
            print("failed to start; last log lines:")
            _tail_log(20)
            return 1
        print(f"running at {service_url()}")
        print(f"log: {paths.log_path()}")
        return 0
    if args.command == "stop":
        if stop_server():
            print("stopped")
            return 0
        print("could not stop the listener; no matching pid was found")
        return 1
    if args.command == "restart":
        stop_server()
        if not start_service():
            print("failed to restart; last log lines:")
            _tail_log(20)
            return 1
        print(f"running at {service_url()}")
        return 0
    if args.command == "serve":
        hidden = paths.SCRIPTS / "dashboard_hidden.pyw"
        return subprocess.call([sys.executable, str(hidden)])
    if args.command == "logs":
        _tail_log(args.lines)
        return 0
    if args.command == "install":
        return install_service()
    if args.command == "uninstall":
        return uninstall_service()
    return 2


if __name__ == "__main__":
    sys.exit(main())

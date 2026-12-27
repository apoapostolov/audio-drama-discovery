"""Check the Drama / Discovery dashboard port and restart it without a console window.

Run every minute by the platform scheduler (Windows Task Scheduler or a macOS
LaunchAgent watchdog). The previous PowerShell watchdog created a conhost
window even with -WindowStyle Hidden; spawning through Python avoids that.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dashboard_ctl as ctl


def main() -> None:
    if ctl.listening():
        return
    started = ctl.spawn_server()
    if started:
        ctl.log_line("watchdog restarted dashboard")
    else:
        ctl.log_line("watchdog could not restart dashboard")


if __name__ == "__main__":
    main()

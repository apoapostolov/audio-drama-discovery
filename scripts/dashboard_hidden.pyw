"""Hidden loopback server for the Drama / Discovery audio-drama dashboard.

Started at login by the platform service launcher (Windows Startup VBS,
macOS LaunchAgent, or `dashboard_ctl.py start`). Never prints to a console.
"""

import json
import os
import socket
import sys
import traceback
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import paths


def _port():
    override = os.environ.get("DRAMA_DISCOVERY_PORT")
    if override:
        try:
            return int(override)
        except ValueError:
            pass
    try:
        meta = json.loads(paths.META.read_text(encoding="utf-8"))
        return int(meta.get("service_port") or 10000)
    except Exception:
        return 10000


PORT = _port()
ROOT = paths.DASHBOARD
LOG = paths.log_path()

LOG.parent.mkdir(parents=True, exist_ok=True)
_log = LOG.open("a", encoding="utf-8", buffering=1)
sys.stdout = _log
sys.stderr = _log


def stamp(message):
    from datetime import datetime, timezone

    print(datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"), message)


def remove_pid_file():
    try:
        paths.pid_file().unlink()
    except OSError:
        pass


guard = socket.socket()
guard.settimeout(0.4)
if guard.connect_ex(("127.0.0.1", PORT)) == 0:
    stamp(f"port {PORT} already listening, exit")
    guard.close()
    sys.exit(0)
guard.close()

handler = partial(SimpleHTTPRequestHandler, directory=str(ROOT))
server = ThreadingHTTPServer(("127.0.0.1", PORT), handler)
paths.pid_file().parent.mkdir(parents=True, exist_ok=True)
try:
    paths.pid_file().write_text(f"{os.getpid()}\n", encoding="utf-8")
except OSError:
    pass

stamp(f"serving {ROOT} on http://127.0.0.1:{PORT}/")
try:
    server.serve_forever()
except KeyboardInterrupt:
    pass
except Exception:
    traceback.print_exc(file=_log)
finally:
    server.server_close()
    remove_pid_file()

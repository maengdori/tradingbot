from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
LOG_DIR = BASE_DIR / "logs"
RUN_DIR = BASE_DIR / "run"

SERVER_PID = RUN_DIR / "dashboard.pid"
AUTOPILOT_PID = RUN_DIR / "autopilot.pid"

LAST_SERVER_LOG = RUN_DIR / "dashboard-log.txt"
LAST_AUTOPILOT_LOG = RUN_DIR / "autopilot-log.txt"
AUTOPILOT_STATUS = BASE_DIR / "output" / "autopilot_status.json"


def _ensure_dirs() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    RUN_DIR.mkdir(parents=True, exist_ok=True)


def _pid_running(pid: int) -> bool:
    if os.name == "nt":
        try:
            result = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}"],
                capture_output=True,
                text=True,
                check=False,
            )
            return str(pid) in result.stdout
        except OSError:
            return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _read_pid(path: Path) -> int | None:
    if not path.exists():
        return None
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (ValueError, OSError):
        return None


def _write_pid(path: Path, pid: int) -> None:
    path.write_text(str(pid), encoding="utf-8")


def _remove_pid(path: Path) -> None:
    if not path.exists():
        return
    try:
        path.unlink(missing_ok=True)
    except PermissionError:
        # Windows can briefly hold the file handle; leave cleanup best-effort.
        pass


def _kill_pid(pid: int) -> None:
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return
    for _ in range(20):
        if not _pid_running(pid):
            return
        time.sleep(0.1)
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        return


def _log_paths(prefix: str) -> tuple[Path, Path]:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    stdout_path = LOG_DIR / f"{prefix}-{stamp}.log"
    stderr_path = LOG_DIR / f"{prefix}-{stamp}.err.log"
    return stdout_path, stderr_path


def _port_listening(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.25)
        try:
            sock.connect(("127.0.0.1", port))
            return True
        except OSError:
            return False


def stop() -> None:
    for path in (SERVER_PID, AUTOPILOT_PID):
        pid = _read_pid(path)
        if pid:
            _kill_pid(pid)
        _remove_pid(path)


def _spawn(args: list[str], stdout_path: Path, stderr_path: Path) -> int:
    creationflags = 0
    if os.name == "nt":
        creationflags = (
            subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
            | subprocess.DETACHED_PROCESS  # type: ignore[attr-defined]
            | subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]
        )
    with stdout_path.open("w", encoding="utf-8") as stdout_handle, stderr_path.open("w", encoding="utf-8") as stderr_handle:
        process = subprocess.Popen(
            [sys.executable, *args],
            cwd=BASE_DIR,
            stdin=subprocess.DEVNULL,
            stdout=stdout_handle,
            stderr=stderr_handle,
            creationflags=creationflags,
            close_fds=True,
        )
    return process.pid


def start(mode: str = "intraday") -> None:
    _ensure_dirs()
    stop()
    server_stdout, server_stderr = _log_paths("dashboard-server")
    autopilot_stdout, autopilot_stderr = _log_paths("autopilot")
    server_pid = _spawn(["run_dashboard_server.py"], server_stdout, server_stderr)
    autopilot_pid = _spawn(
        ["run_autopilot.py", "--poll-sec", "1", "--cycles", "0", "--mode", mode],
        autopilot_stdout,
        autopilot_stderr,
    )
    _write_pid(SERVER_PID, server_pid)
    _write_pid(AUTOPILOT_PID, autopilot_pid)
    LAST_SERVER_LOG.write_text(str(server_stdout), encoding="utf-8")
    LAST_AUTOPILOT_LOG.write_text(str(autopilot_stdout), encoding="utf-8")
    for _ in range(10):
        if _port_listening(8000):
            break
        time.sleep(0.2)
    print("Starting dashboard server on http://localhost:8000/dashboard/index.html")
    print("Starting autopilot paper trading loop")
    print()
    print("Dashboard: http://localhost:8000/dashboard/index.html")
    print("Logs:")
    print(f"  {server_stdout}")
    print(f"  {server_stderr}")
    print(f"  {autopilot_stdout}")
    print(f"  {autopilot_stderr}")
    print(f"Dashboard PID: {server_pid}")
    print(f"Autopilot PID: {autopilot_pid}")
    print(f"Trading Mode: {mode}")


def status() -> None:
    server_pid = _read_pid(SERVER_PID)
    autopilot_pid = _read_pid(AUTOPILOT_PID)
    if server_pid and _pid_running(server_pid):
        dashboard_state = str(server_pid)
    elif _port_listening(8000):
        dashboard_state = "running_external"
    else:
        dashboard_state = "stopped"
    autopilot_state = "stopped"
    if autopilot_pid and _pid_running(autopilot_pid):
        autopilot_state = str(autopilot_pid)
    elif AUTOPILOT_STATUS.exists():
        try:
            payload = json.loads(AUTOPILOT_STATUS.read_text(encoding="utf-8"))
            heartbeat = payload.get("last_heartbeat")
            if heartbeat:
                age_sec = (datetime.now() - datetime.fromisoformat(heartbeat)).total_seconds()
                if age_sec <= 30:
                    autopilot_state = "running_recent"
        except (ValueError, OSError, json.JSONDecodeError):
            pass
    print(f"dashboard_pid={dashboard_state}")
    print(f"autopilot_pid={autopilot_state}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Paper trading ops process control")
    parser.add_argument("command", choices=["start", "stop", "status"])
    parser.add_argument("--mode", choices=["intraday", "scalping"], default="intraday")
    args = parser.parse_args()

    if args.command == "start":
        start(args.mode)
    elif args.command == "stop":
        stop()
        print("Requested shutdown for dashboard/autopilot processes.")
    else:
        status()


if __name__ == "__main__":
    main()

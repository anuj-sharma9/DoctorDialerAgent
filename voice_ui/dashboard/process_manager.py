from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Dict

from django.conf import settings

ROOT_DIR = Path(settings.BASE_DIR).parent
LOGS_DIR = ROOT_DIR / "logs"
LOGS_DIR.mkdir(exist_ok=True)

PROCESS_NAMES = ("ngrok", "voice")
_processes: Dict[str, subprocess.Popen] = {}
_lock = threading.Lock()


def _is_running(name: str) -> bool:
    proc = _processes.get(name)
    return proc is not None and proc.poll() is None


def _spawn(name: str, command: list[str], cwd: Path) -> subprocess.Popen:
    log_path = LOGS_DIR / f"{name}.log"
    log_file = open(log_path, "a")
    log_file.write("\n--- starting {} ---\n".format(" ".join(command)))
    log_file.flush()
    proc = subprocess.Popen(
        command,
        cwd=cwd,
        stdout=log_file,
        stderr=subprocess.STDOUT,
        env=os.environ.copy(),
        text=True,
    )
    _processes[name] = proc
    return proc


def ensure_stack_running() -> tuple[bool, str]:
    """
    Start ngrok and the voice server if not already running.
    Returns (status, message).
    """
    with _lock:
        started = []
        try:
            if not _is_running("ngrok"):
                _spawn("ngrok", ["ngrok", "http", "8000"], ROOT_DIR)
                started.append("ngrok")

            if not _is_running("voice"):
                _spawn("voice", [sys.executable, "main.py"], ROOT_DIR)
                started.append("python main.py")
        except FileNotFoundError as exc:
            return False, f"Executable not found: {exc}"
        except Exception as exc:  # pragma: no cover
            return False, f"Failed to start processes: {exc}"

    if started:
        return True, f"Started: {', '.join(started)}"
    return True, "Server stack already running."


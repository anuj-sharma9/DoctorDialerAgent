from __future__ import annotations

import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

from django.conf import settings

ROOT_DIR = Path(settings.BASE_DIR).parent
LOGS_DIR = ROOT_DIR / "logs"
LOGS_DIR.mkdir(exist_ok=True)


def enqueue_single_call(phone: str, doctor_name: Optional[str]) -> int:
    timestamp = datetime.utcnow().strftime("%Y%m%d-%H%M%S")
    log_path = LOGS_DIR / f"dialer_{timestamp}.log"
    log_file = open(log_path, "a")
    command = [sys.executable, "dialer.py", "--to", phone]
    if doctor_name:
        command.extend(["--doctor-name", doctor_name])
    log_file.write("\n--- running {} ---\n".format(" ".join(command)))
    log_file.flush()
    proc = subprocess.Popen(
        command,
        cwd=ROOT_DIR,
        stdout=log_file,
        stderr=subprocess.STDOUT,
        text=True,
    )
    return proc.pid


def enqueue_csv_call(csv_path: Path, delay_seconds: float) -> int:
    timestamp = datetime.utcnow().strftime("%Y%m%d-%H%M%S")
    log_path = LOGS_DIR / f"dialer_csv_{timestamp}.log"
    log_file = open(log_path, "a")
    command = [sys.executable, "dialer.py", "--csv", str(csv_path)]
    if delay_seconds > 0:
        command.extend(["--delay-seconds", str(delay_seconds)])
    log_file.write("\n--- running {} ---\n".format(" ".join(command)))
    log_file.flush()
    proc = subprocess.Popen(
        command,
        cwd=ROOT_DIR,
        stdout=log_file,
        stderr=subprocess.STDOUT,
        text=True,
    )
    return proc.pid


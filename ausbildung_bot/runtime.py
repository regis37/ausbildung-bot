import ctypes
import os
import socket
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from .config import DATA_DIR

LOCK_FILE = DATA_DIR / "auto.lock"
STALE_LOCK_SECONDS = 2 * 3600
NETWORK_CHECKS = (("rest.arbeitsagentur.de", 443), ("smtp.gmail.com", 465), ("smtp.mail.yahoo.com", 465))
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


@contextmanager
def single_run(path: Path | None = None):
    path = path or LOCK_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and time.time() - path.stat().st_mtime > STALE_LOCK_SECONDS:
        path.unlink(missing_ok=True)
    try:
        handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        yield False
        return
    try:
        os.write(handle, str(os.getpid()).encode())
        os.close(handle)
        yield True
    finally:
        path.unlink(missing_ok=True)


@contextmanager
def keep_awake():
    if sys.platform != "win32":
        yield
        return
    ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
    try:
        yield
    finally:
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)


def network_available(checks=NETWORK_CHECKS, timeout: float = 5) -> bool:
    for host, port in checks:
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def wait_for_network(seconds: int = 120, interval: int = 10) -> bool:
    deadline = time.monotonic() + seconds
    while True:
        if network_available():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval)

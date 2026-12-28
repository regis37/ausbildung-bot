import ctypes
import os
import socket
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable

from ..config import DATA_DIR

LOCK_FILE = DATA_DIR / "auto.lock"
STALE_LOCK_SECONDS = 2 * 3600
NETWORK_CHECKS = (("rest.arbeitsagentur.de", 443), ("smtp.gmail.com", 465), ("smtp.mail.yahoo.com", 465))
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return False
    try:
        code = ctypes.c_ulong()
        return bool(kernel32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def _lock_is_dead(path: Path) -> bool:
    if time.time() - path.stat().st_mtime > STALE_LOCK_SECONDS:
        return True
    try:
        pid = int(path.read_text(encoding="utf-8").strip() or 0)
    except (OSError, ValueError):
        return False
    return pid > 0 and not pid_alive(pid)


@contextmanager
def single_run(path: Path | None = None):
    path = path or LOCK_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and _lock_is_dead(path):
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


@contextmanager
def watchdog(minutes: float, on_timeout: Callable[[], None], check_seconds: float = 30):
    started = time.time()
    finished = threading.Event()

    def watch():
        while not finished.wait(check_seconds):
            if time.time() - started > minutes * 60:
                try:
                    on_timeout()
                finally:
                    os._exit(3)

    threading.Thread(target=watch, daemon=True).start()
    try:
        yield
    finally:
        finished.set()


def _connects(host: str, port: int, timeout: float) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def network_available(checks=NETWORK_CHECKS, timeout: float = 5) -> bool:
    online = threading.Event()

    def check(host: str, port: int) -> None:
        if _connects(host, port, timeout):
            online.set()

    for host, port in checks:
        threading.Thread(target=check, args=(host, port), daemon=True).start()
    return online.wait(timeout * 2)


def wait_for_network(seconds: int = 120, interval: int = 10) -> bool:
    deadline = time.monotonic() + seconds
    while True:
        if network_available():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval)

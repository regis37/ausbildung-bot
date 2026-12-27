import os
import time

from ausbildung_bot.worker.runtime import single_run


def test_only_one_run_at_a_time(tmp_path):
    lock = tmp_path / "auto.lock"
    with single_run(lock) as first:
        with single_run(lock) as second:
            assert first and not second
        assert lock.exists()
    assert not lock.exists()


def test_stale_lock_is_ignored(tmp_path):
    lock = tmp_path / "auto.lock"
    lock.write_text("123", encoding="utf-8")
    old = time.time() - 3 * 3600
    os.utime(lock, (old, old))
    with single_run(lock) as acquired:
        assert acquired


def test_lock_of_a_dead_process_is_removed(tmp_path):
    import subprocess
    import sys

    from ausbildung_bot.worker.runtime import pid_alive

    finished = subprocess.run([sys.executable, "-c", "pass"])
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()  # on Linux an unwaited child stays a zombie, which still counts as alive
    dead_pid = child.pid
    assert finished.returncode == 0 and pid_alive(os.getpid()) and not pid_alive(dead_pid)
    lock = tmp_path / "auto.lock"
    lock.write_text(str(dead_pid), encoding="utf-8")
    with single_run(lock) as acquired:
        assert acquired


def test_lock_of_a_living_process_is_kept(tmp_path):
    lock = tmp_path / "auto.lock"
    lock.write_text(str(os.getpid()), encoding="utf-8")
    with single_run(lock) as acquired:
        assert not acquired


def test_watchdog_stops_a_stuck_run(monkeypatch):
    import threading

    from ausbildung_bot.worker import runtime

    stopped, exited = threading.Event(), threading.Event()
    monkeypatch.setattr(runtime.os, "_exit", lambda code: exited.set())
    with runtime.watchdog(0.001, stopped.set, check_seconds=0.05):
        assert exited.wait(2)
    assert stopped.is_set()


def test_network_check_does_not_hang(monkeypatch):
    from ausbildung_bot.worker import runtime

    monkeypatch.setattr(runtime, "_connects", lambda host, port, timeout: time.sleep(30))
    started = time.monotonic()
    assert runtime.network_available(timeout=0.2) is False
    assert time.monotonic() - started < 2

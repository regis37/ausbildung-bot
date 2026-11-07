import os
import time

from ausbildung_bot.runtime import single_run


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

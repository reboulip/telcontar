"""The advisory file lock: exclusion, timeout, context manager."""

from __future__ import annotations

from pathlib import Path

import pytest

from telcontar.core.locks import FileLock


def test_a_second_holder_is_refused_until_the_first_releases(tmp_path: Path) -> None:
    path = tmp_path / "x.lock"
    first, second = FileLock(path), FileLock(path)
    assert first.try_acquire()
    assert first.held
    assert not second.try_acquire()
    first.release()
    assert not first.held
    assert second.try_acquire()
    second.release()


def test_acquire_times_out_when_the_lock_stays_held(tmp_path: Path) -> None:
    path = tmp_path / "x.lock"
    holder = FileLock(path)
    assert holder.try_acquire()
    try:
        assert not FileLock(path).acquire(timeout=0.1)
    finally:
        holder.release()
    assert FileLock(path).acquire(timeout=0.1)


def test_release_is_idempotent(tmp_path: Path) -> None:
    lock = FileLock(tmp_path / "x.lock")
    lock.release()
    assert lock.try_acquire()
    lock.release()
    lock.release()


def test_context_manager_holds_and_frees(tmp_path: Path) -> None:
    path = tmp_path / "x.lock"
    with FileLock(path) as held:
        assert held.held
        with pytest.raises(BlockingIOError):
            with FileLock(path):
                pass
    assert FileLock(path).try_acquire()

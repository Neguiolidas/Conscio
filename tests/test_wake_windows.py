"""The wake hook on Windows: no fcntl at import, the reactor lock through msvcrt.

Reported 2026-11-29 on a Windows host: every SessionStart (codex_session_start)
and Stop run of conscio_wake.py died at ``import fcntl`` with
``ModuleNotFoundError: No module named 'fcntl'``. The hook is a standalone
script (it cannot import ``conscio.filelock``), so it carries the same
fallback: ``msvcrt.locking`` on byte 0, the rule of conscio/filelock.py.

The test runs on any platform: it hides fcntl and installs a recording
``msvcrt`` before loading the hook.
"""
from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import pytest

HOOK = (
    Path(__file__).resolve().parents[1]
    / "conscio/integrations/claude_code/assets/hooks/conscio_wake.py"
)


class _FakeMsvcrt(types.ModuleType):
    """msvcrt.locking on byte 0 of each path: a second locker of a held byte fails like Windows (OSError)."""

    LK_UNLCK, LK_LOCK, LK_NBLCK = 0, 1, 2

    def __init__(self) -> None:
        super().__init__("msvcrt")
        self.held: dict[int, int] = {}      # inode -> fd holding byte 0
        self.calls: list[tuple[int, int, int]] = []

    def locking(self, fd: int, mode: int, nbytes: int) -> None:
        import os
        self.calls.append((fd, mode, nbytes))
        assert os.lseek(fd, 0, os.SEEK_CUR) == 0, "the lock must sit on byte 0"
        inode = os.fstat(fd).st_ino
        if mode == self.LK_UNLCK:
            if self.held.get(inode) == fd:
                del self.held[inode]
            return
        holder = self.held.get(inode)
        if holder is not None and holder != fd:
            raise PermissionError(13, "Permission denied")
        self.held[inode] = fd


@pytest.fixture
def windows_wake(monkeypatch: pytest.MonkeyPatch):
    fake = _FakeMsvcrt()
    monkeypatch.setitem(sys.modules, "fcntl", None)   # import fcntl -> ImportError, as on Windows
    monkeypatch.setitem(sys.modules, "msvcrt", fake)
    spec = importlib.util.spec_from_file_location("conscio_wake_windows", HOOK)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)                    # red before the fix: ModuleNotFoundError
    return module, fake


def test_the_hook_imports_without_fcntl(windows_wake) -> None:
    module, _fake = windows_wake
    assert callable(module.main)


def test_the_reactor_probe_sees_a_held_lock_and_a_free_one(windows_wake, tmp_path: Path) -> None:
    """_reactor_live is the probe Stop and SessionStart use: free lock -> no reactor; held -> one is running."""
    import os
    module, fake = windows_wake
    storage = tmp_path / "space"
    storage.mkdir()
    assert module._reactor_live(storage, "s1") is False        # nobody holds it, and the probe let go
    assert fake.held == {}
    path = module._react_lock_path(storage, "s1")
    holder = os.open(str(path), os.O_RDWR)
    try:
        module._lock_nonblocking(holder)
        assert module._reactor_live(storage, "s1") is True     # a live reactor holds it
        module._unlock(holder)
        assert module._reactor_live(storage, "s1") is False
    finally:
        os.close(holder)
    assert {mode for _fd, mode, _n in fake.calls} == {fake.LK_NBLCK, fake.LK_UNLCK}
    assert {n for _fd, _mode, n in fake.calls} == {1}

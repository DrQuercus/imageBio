"""A lock between the processes that share a state directory (two servers, a server and the
command line): a file of its own, readable by its owner only, held for one read-change-write."""

from __future__ import annotations

import contextlib
import os
import stat
from collections.abc import Iterator
from pathlib import Path

__all__ = ["held", "open_lock"]


def open_lock(path: Path) -> int:
    """Open the lock file ``path`` (made when missing) and return its descriptor. The file is
    made 0600, and put back to it when it was made otherwise: who can read a lock file can
    hold it, and keep everybody else waiting."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    if stat.S_IMODE(os.fstat(fd).st_mode) != 0o600:
        with contextlib.suppress(OSError):  # somebody else's file: the lock still works
            os.fchmod(fd, 0o600)
    return fd


@contextlib.contextmanager
def held(path: Path) -> Iterator[None]:
    """Hold ``path`` exclusively until the end of the block."""
    fd = open_lock(path)
    try:
        try:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX)
        except ImportError:  # not a POSIX system: one process only
            pass
        yield
    finally:
        os.close(fd)

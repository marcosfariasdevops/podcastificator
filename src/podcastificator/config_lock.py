"""Cross-process advisory locking for the app's shared configuration writers."""

from __future__ import annotations

import errno
import os
import stat
import time
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def locked(path: Path):
    """Use a stable sibling lock file. Never unlink it: waiters must share its inode.

    The file descriptor is automatically unlocked on close or process exit. POSIX
    flock and Windows byte-range locks provide the same cooperative semantics.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError("Configuration lock is a symbolic link.")
    fd = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("Configuration lock is not a regular file.")
        if os.name == "nt":
            import msvcrt

            def acquire():
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            def acquire():
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

        deadline = time.monotonic() + 30
        while True:
            try:
                acquire()
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                if time.monotonic() >= deadline:
                    raise TimeoutError("Configuration is busy.") from None
                time.sleep(0.05)
        yield
    finally:
        os.close(fd)

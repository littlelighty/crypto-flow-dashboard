import errno
import fcntl
from contextlib import contextmanager


class LockBusy(RuntimeError):
    """A different process owns the operation lock."""


def acquire(fd):
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        if exc.errno not in (errno.EACCES, errno.EAGAIN):
            raise
        raise LockBusy("Another flowdash process holds the lock") from exc


@contextmanager
def operation_lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as stream:
        acquire(stream.fileno())
        yield

import atexit
import os
import sys

_LOCK_FILE = os.path.abspath(".musicsp.lock")
_PID_FILE = os.path.abspath(".musicsp.pid")
_ENV_FD_KEY = "_MUSICSP_LOCK_FD"
_ENV_PID_KEY = "_MUSICSP_LOCK_PID"
_lock_fh = None


def acquire_instance_lock() -> bool:
    """Acquire an exclusive OS-level lock to prevent duplicate MusicSp processes."""
    global _lock_fh
    if _lock_fh is not None or os.environ.get(_ENV_PID_KEY) == str(os.getpid()):
        return True

    fh = open(_LOCK_FILE, "a+", encoding="utf-8")
    try:
        if sys.platform != "win32":
            import fcntl

            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:
            import msvcrt

            fh.seek(0)
            if fh.read(1) == "":
                fh.write("0")
                fh.flush()
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
    except (BlockingIOError, OSError):
        fh.close()
        return False

    fh.seek(0)
    fh.truncate()
    fh.write(str(os.getpid()))
    fh.flush()
    _lock_fh = fh
    os.environ[_ENV_FD_KEY] = str(fh.fileno())
    os.environ[_ENV_PID_KEY] = str(os.getpid())

    try:
        with open(_PID_FILE, "w", encoding="utf-8") as pf:
            pf.write(str(os.getpid()))
    except OSError:
        pass

    atexit.register(release_instance_lock)
    return True


def read_locked_pid() -> str:
    for path in (_PID_FILE, _LOCK_FILE):
        try:
            if os.path.exists(path):
                val = open(path, encoding="utf-8").read().strip()
                if val.isdigit():
                    return val
        except OSError:
            pass
    return "unknown"


def release_instance_lock():
    global _lock_fh
    fd_str = os.environ.pop(_ENV_FD_KEY, None)
    os.environ.pop(_ENV_PID_KEY, None)
    fh = _lock_fh
    _lock_fh = None

    if fh is not None:
        try:
            if sys.platform != "win32":
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            else:
                import msvcrt

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        try:
            fh.close()
        except OSError:
            pass
    elif fd_str and fd_str.isdigit():
        fd = int(fd_str)
        try:
            if sys.platform != "win32":
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        except OSError:
            pass

    try:
        if os.path.exists(_PID_FILE):
            with open(_PID_FILE, encoding="utf-8") as pf:
                if pf.read().strip() == str(os.getpid()):
                    os.remove(_PID_FILE)
    except OSError:
        pass

"""The few things Linux and Windows do differently: whole-file locks, ending a render, and a render's limits.

Everything else in the suite is written to run on both. The Windows halves use only the standard library.
"""
from __future__ import annotations

import errno
import os
import signal
import sys
from pathlib import Path

WINDOWS = os.name == "nt"
PARENT_ENV = "DMSUITE_SERVER_PID"      # tells a render which server it belongs to (Windows has no "my parent died")

if WINDOWS:
    import ctypes
    import msvcrt
    from ctypes import wintypes as W

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class _Overlapped(ctypes.Structure):
        _fields_ = [("Internal", ctypes.c_void_p), ("InternalHigh", ctypes.c_void_p),
                    ("Offset", W.DWORD), ("OffsetHigh", W.DWORD), ("hEvent", W.HANDLE)]

    class _BasicLimits(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", W.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", W.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", W.DWORD), ("SchedulingClass", W.DWORD)]

    class _ExtendedLimits(ctypes.Structure):
        _fields_ = [("Basic", _BasicLimits), ("IoInfo", ctypes.c_uint64 * 6),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    _k32.LockFileEx.argtypes = [W.HANDLE, W.DWORD, W.DWORD, W.DWORD, W.DWORD, ctypes.POINTER(_Overlapped)]
    _k32.LockFileEx.restype = W.BOOL
    _k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, W.LPCWSTR]
    _k32.CreateJobObjectW.restype = W.HANDLE
    _k32.SetInformationJobObject.argtypes = [W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD]
    _k32.SetInformationJobObject.restype = W.BOOL
    _k32.AssignProcessToJobObject.argtypes = [W.HANDLE, W.HANDLE]
    _k32.AssignProcessToJobObject.restype = W.BOOL
    _k32.GetCurrentProcess.restype = W.HANDLE
    _k32.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
    _k32.OpenProcess.restype = W.HANDLE
    _k32.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
    _k32.WaitForSingleObject.restype = W.DWORD
    _NO_LOCKS = (1, 50)                 # ERROR_INVALID_FUNCTION, ERROR_NOT_SUPPORTED: a filesystem without locks
    _LOCK_BUSY = (33, 997)              # ERROR_LOCK_VIOLATION, ERROR_IO_PENDING
else:
    import fcntl


def lock(f, exclusive: bool = False) -> None:
    """Hold a whole-file lock on the open file `f` until it's closed, shared unless `exclusive`. Raises
    BlockingIOError when someone else's lock is in the way, and OSError where the filesystem has no locks."""
    if not WINDOWS:
        fcntl.flock(f, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        return
    flags = 1 | (2 if exclusive else 0)                      # fail at once; exclusive
    if _k32.LockFileEx(msvcrt.get_osfhandle(f.fileno()), flags, 0, 1, 0, ctypes.byref(_Overlapped())):
        return
    code = ctypes.get_last_error()
    if code in _LOCK_BUSY:
        raise BlockingIOError(errno.EAGAIN, "the file is locked")
    raise OSError(errno.ENOLCK if code in _NO_LOCKS else errno.EIO, ctypes.FormatError(code))


def lock_path(db: Path) -> Path:
    """The lock file for a database. On Windows it sits beside the data folder, since a folder with an open file
    in it can't be renamed there and a restore swaps the folder while it holds the lock."""
    db = Path(db)
    return db.parent.with_name(f".{db.parent.name}.{db.name}.lock") if WINDOWS else Path(f"{db}.lock")


def kill_group(p) -> None:
    """End a child started in its own session, with anything it started. On Windows a render starts nothing
    itself, so ending the process is enough."""
    if WINDOWS:
        p.kill()
    else:
        os.killpg(p.pid, signal.SIGKILL)


def limit_self(mb: int) -> None:
    """For a render's own process: at most `mb` megabytes of memory (0 for no limit), and an end when the server
    ends. A system that refuses either runs without it."""
    (_limit_windows if WINDOWS else _limit_posix)(mb)


def _limit_posix(mb: int) -> None:
    import resource
    if mb > 0:
        resource.setrlimit(resource.RLIMIT_AS, (mb * 1024 * 1024, mb * 1024 * 1024))
    try:
        import ctypes
        libc = ctypes.CDLL("libc.so.6", use_errno=True)
        libc.prctl(1, signal.SIGKILL)                    # PR_SET_PDEATHSIG
        if os.getppid() == 1:                            # the server is already gone
            sys.exit(1)
    except (OSError, AttributeError):
        pass


def _limit_windows(mb: int) -> None:
    if mb > 0:
        job = _k32.CreateJobObjectW(None, None)          # the handle stays open for the life of this process
        info = _ExtendedLimits()
        info.Basic.LimitFlags = 0x100                    # JOB_OBJECT_LIMIT_PROCESS_MEMORY
        info.ProcessMemoryLimit = mb * 1024 * 1024
        if job and _k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            _k32.AssignProcessToJobObject(job, _k32.GetCurrentProcess())
    pid = os.environ.get(PARENT_ENV, "")
    if not pid.isdigit():
        return
    server = _k32.OpenProcess(0x00100000, False, int(pid))                     # SYNCHRONIZE
    if not server:
        if ctypes.get_last_error() == 87:                # no such process: the server is already gone
            sys.exit(1)
        return
    import threading

    def watch():
        _k32.WaitForSingleObject(server, 0xFFFFFFFF)
        os._exit(1)
    threading.Thread(target=watch, daemon=True).start()

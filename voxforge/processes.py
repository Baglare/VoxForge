"""Children that cannot outlive VoxForge, and one GPU user at a time across processes."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

_job: Any = None


def bind_to_parent(process: subprocess.Popen) -> bool:
    """Windows job object: the child ends when this process ends, even after a crash."""
    global _job
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD),
        ]

    class Extended(ctypes.Structure):
        _fields_ = [("Basic", Basic), ("Io", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcess", ctypes.c_size_t), ("PeakJob", ctypes.c_size_t)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    if _job is None:
        job = kernel.CreateJobObjectW(None, None)
        info = Extended()
        info.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not job or not kernel.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            return False
        _job = job  # tutamak süreç boyunca açık kalır; kapanınca Windows çocukları bitirir
    return bool(kernel.AssignProcessToJobObject(_job, int(process._handle)))  # type: ignore[attr-defined]


class GpuBusy(RuntimeError):
    """Another VoxForge process holds the GPU."""


class GpuLease:
    """File lock held while a model is on the GPU. The system releases it if the holder dies."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._handle: Any = None

    @property
    def held(self) -> bool:
        return self._handle is not None

    def _try(self, handle: Any) -> bool:
        try:
            if sys.platform == "win32":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def acquire(self, wait: float = 0.0) -> None:
        if self.held:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = os.fdopen(os.open(self.path, os.O_RDWR | os.O_CREAT), "r+b", buffering=0)
        deadline = time.monotonic() + wait
        while not self._try(handle):
            if time.monotonic() >= deadline:
                handle.close()
                raise GpuBusy(
                    "GPU başka bir VoxForge penceresinde kullanılıyor. O penceredeki işi bekleyin veya "
                    "\"Motoru kapat\" düğmesiyle modeli boşaltın."
                )
            time.sleep(0.1)
        self._handle = handle

    def release(self) -> None:
        handle, self._handle = self._handle, None
        if handle is not None:
            handle.close()  # kilit dosya kapanınca kalkar

"""Windows cooperative session gate and experimental read-only file freeze.

No SQLite connection is made here. Imports have no filesystem side effects.
"""

from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import math
import os
from pathlib import Path
import time


class AccessBusyError(RuntimeError):
    """The profile gate could not be acquired within the requested timeout."""


class _Overlapped(ctypes.Structure):
    _fields_ = [("Internal", ctypes.c_size_t), ("InternalHigh", ctypes.c_size_t),
                ("Offset", wintypes.DWORD), ("OffsetHigh", wintypes.DWORD),
                ("hEvent", wintypes.HANDLE)]


def _api():
    if os.name != "nt":
        raise OSError("Windows access protocol is required")
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    signatures = {
        "CreateFileW": ([wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                         ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                         wintypes.HANDLE], wintypes.HANDLE),
        "CloseHandle": ([wintypes.HANDLE], wintypes.BOOL),
        "LockFileEx": ([wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                        wintypes.DWORD, wintypes.DWORD,
                        ctypes.POINTER(_Overlapped)], wintypes.BOOL),
        "ReadFile": ([wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                      ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p], wintypes.BOOL),
    }
    for name, (args, result) in signatures.items():
        function = getattr(api, name)
        function.argtypes, function.restype = args, result
    return api


def _open(api, path, access, share, disposition):
    handle = api.CreateFileW(str(path), access, share, None, disposition, 0x80, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    return handle


def open_frozen_reader(path):
    """Open a seekable Windows read stream that denies write and delete sharing."""
    import msvcrt

    api = _api()
    path = os.path.abspath(path)
    extended = '\\\\?\\'
    if not path.startswith(extended):
        path = extended + ('UNC\\' + path[2:] if path.startswith('\\\\') else path)
    handle = _open(api, path, 0x80000000, 1, 3)
    try:
        descriptor = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except BaseException:
        api.CloseHandle(handle)
        raise
    try:
        return os.fdopen(descriptor, 'rb')
    except BaseException:
        os.close(descriptor)
        raise


class SessionToken:
    """Owned by one context; mode changes retain the same OS lock.

    Callers must close all their Store objects before leaving the context.
    The token is not a Store wrapper or a proof of third-party inactivity.
    """

    def __init__(self, mode):
        self._mode = mode
        self._active = True

    @property
    def mode(self):
        return self._mode

    def resume_session(self):
        """Transition maintenance -> session without releasing the gate."""
        if not self._active or self._mode != "maintenance":
            raise RuntimeError("An active maintenance token is required")
        self._mode = "session"


@contextmanager
def session_gate(*, mode="session", timeout=5.0, profile_dir=None):
    """Exclusive fixed-byte lock, shared by manual and scheduled entrypoints.

    profile_dir is an explicit test/embedding seam; production callers must use
    the common default LocalAppData profile. Re-entry is never granted.
    """
    if mode not in {"session", "maintenance"}:
        raise ValueError("mode must be session or maintenance")
    if not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout < 0:
        raise ValueError("timeout must be finite and nonnegative")
    api = _api()
    root = (Path(profile_dir) if profile_dir is not None else
            Path(os.environ["LOCALAPPDATA"]) / "max-logistics-collector")
    root.mkdir(parents=True, exist_ok=True)
    handle = _open(api, root / "access.lock", 0xC0000000, 3, 4)
    token = SessionToken(mode)
    try:
        deadline = time.monotonic() + timeout
        overlap = _Overlapped()
        while not api.LockFileEx(handle, 3, 0, 1, 0, ctypes.byref(overlap)):
            error = ctypes.get_last_error()
            if error != 33:  # ERROR_LOCK_VIOLATION; no silent retries of other errors
                raise ctypes.WinError(error)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AccessBusyError("Managed profile is busy")
            time.sleep(min(0.02, remaining))
        yield token
    finally:
        token._active = False
        api.CloseHandle(handle)  # Windows releases the byte lock, including on process exit


class FrozenFiles:
    """POC: held existing file handles, not an atomic directory snapshot."""

    def __init__(self, api, handles, absent):
        self._api, self._handles = api, handles
        self.absent = tuple(absent)

    def read_bytes(self, path):
        """Read a held handle once; no path-based reopening of the source."""
        handle = self._handles[Path(path)]
        chunks = []
        while True:
            buffer = ctypes.create_string_buffer(65536)
            count = wintypes.DWORD()
            if not self._api.ReadFile(handle, buffer, len(buffer), ctypes.byref(count), None):
                raise ctypes.WinError(ctypes.get_last_error())
            if not count.value:
                return b"".join(chunks)
            chunks.append(buffer.raw[:count.value])


@contextmanager
def freeze_files(path):
    """Experimental main + journal/wal/shm read handles denying write/delete.

    Missing sidecar names are NOT reserved. The caller must hold maintenance
    exclusion; this primitive alone is not a recovery/capture implementation.
    """
    api = _api()
    main = Path(path)
    handles, absent = {}, []
    try:
        for candidate in [main, *(Path(str(main) + suffix)
                                 for suffix in ("-journal", "-wal", "-shm"))]:
            try:
                handles[candidate] = _open(api, candidate, 0x80000000, 1, 3)
            except OSError as error:
                if candidate != main and error.winerror == 2:
                    absent.append(candidate)
                else:
                    raise
        yield FrozenFiles(api, handles, absent)
    finally:
        for handle in reversed(list(handles.values())):
            api.CloseHandle(handle)
        handles.clear()

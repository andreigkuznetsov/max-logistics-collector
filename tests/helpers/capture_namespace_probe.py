"""Disposable Windows probe process, NOT a capture/recovery implementation.

Only tests pass synthetic paths here. Buffers live until native overlapped I/O
has completed; on failed bounded cancellation the disposable process exits.
"""

import ctypes
from ctypes import wintypes as W
import json
import os
from pathlib import Path
import sys

from max_logistics_collector.access import _api, _Overlapped, freeze_files


class Input(ctypes.Structure):
    _fields_ = [('version', W.WORD), ('length', W.WORD),
                ('level', W.DWORD), ('flags', W.DWORD)]


class Output(ctypes.Structure):
    _fields_ = [('version', W.WORD), ('length', W.WORD), ('original', W.DWORD),
                ('new', W.DWORD), ('flags', W.DWORD), ('access', W.DWORD), ('share', W.WORD)]


def emit(value):
    print(json.dumps(value), flush=True)


def actor(main):
    """All mutations are explicit synthetic competitor operations, never placeholders."""
    journal, wal, shm = (Path(str(main) + suffix) for suffix in ('-journal', '-wal', '-shm'))
    emit({'ready': True})
    for line in sys.stdin:
        command = line.strip()
        if command == 'stop':
            return
        if command == 'create':
            with journal.open('xb') as stream:
                stream.write(b'synthetic actor journal')
        elif command == 'change':
            with journal.open('r+b') as stream:
                stream.write(b'CHANGED')
        elif command == 'wal_absent':
            # At least one unsupported sidecar exists throughout EVERY switch.
            shm.write_bytes(b'synthetic shm')
            wal.unlink(missing_ok=True)
        elif command == 'shm_absent':
            wal.write_bytes(b'synthetic wal')
            shm.unlink(missing_ok=True)
        else:
            raise ValueError(command)
        emit({'done': command, 'wal': wal.exists(), 'shm': shm.exists()})


def directory_guard(kind, main):
    api = _api()
    api.CreateEventW.argtypes = [ctypes.c_void_p, W.BOOL, W.BOOL, W.LPCWSTR]
    api.CreateEventW.restype = W.HANDLE
    api.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
    api.WaitForSingleObject.restype = W.DWORD
    api.DeviceIoControl.argtypes = [W.HANDLE, W.DWORD, ctypes.c_void_p, W.DWORD,
        ctypes.c_void_p, W.DWORD, ctypes.c_void_p, ctypes.POINTER(_Overlapped)]
    api.DeviceIoControl.restype = W.BOOL
    api.GetOverlappedResult.argtypes = [W.HANDLE, ctypes.POINTER(_Overlapped),
                                     ctypes.POINTER(W.DWORD), W.BOOL]
    api.GetOverlappedResult.restype = W.BOOL
    api.CancelIoEx.argtypes = [W.HANDLE, ctypes.POINTER(_Overlapped)]
    api.CancelIoEx.restype = W.BOOL
    event, handle, pending = None, None, False
    # Freeze existing files FIRST; request directory oplock only after those opens.
    with freeze_files(main) as frozen:
        try:
            flags = 0x02000000  # FILE_FLAG_BACKUP_SEMANTICS, no privilege elevation
            if kind != 'share':
                flags |= 0x40000000  # FILE_FLAG_OVERLAPPED
            handle = api.CreateFileW(str(main.parent), 0x80000000,
                                     1 if kind == 'share' else 7, None, 3, flags, None)
            if handle == ctypes.c_void_p(-1).value:
                handle = None
                raise ctypes.WinError(ctypes.get_last_error())
            if kind != 'share':
                event = api.CreateEventW(None, True, False, None)
                if not event:
                    raise ctypes.WinError(ctypes.get_last_error())
                overlap = _Overlapped()
                overlap.hEvent = event
                request = Input(1, ctypes.sizeof(Input), 1 if kind == 'R' else 3, 1)
                response = Output()
                result = api.DeviceIoControl(handle, 0x90240, ctypes.byref(request),
                    ctypes.sizeof(request), ctypes.byref(response), ctypes.sizeof(response),
                    None, ctypes.byref(overlap))
                error = ctypes.get_last_error()
                if result or error != 997:
                    raise RuntimeError(('oplock not granted', error))
                pending = True
                if api.WaitForSingleObject(event, 0) != 258:
                    raise RuntimeError('oplock was not quiet at readiness')
            emit({'ready': True, 'guard': kind,
                  'absent': [p.name for p in frozen.absent]})
            for line in sys.stdin:
                command = line.strip()
                if command == 'stop':
                    return
                if command != 'inspect':
                    raise ValueError(command)
                if event is None:
                    emit({'guard': kind, 'journal': Path(str(main) + '-journal').exists()})
                else:
                    state = api.WaitForSingleObject(event, 1000)
                    count = W.DWORD()
                    completed = bool(api.GetOverlappedResult(
                        handle, ctypes.byref(overlap), ctypes.byref(count), False))
                    emit({'guard': kind, 'event_signalled': state == 0, 'completed': completed,
                          'original': response.original, 'new': response.new,
                          'flags': response.flags, 'ack_required': bool(response.flags & 1)})
        finally:
            if pending:
                api.CancelIoEx(handle, ctypes.byref(overlap))
                if api.WaitForSingleObject(event, 5000) != 0:
                    # This helper owns only disposable synthetic handles. Never
                    # free buffers with an outstanding request and keep running.
                    os._exit(97)
                count = W.DWORD()
                api.GetOverlappedResult(handle, ctypes.byref(overlap), ctypes.byref(count), False)
            if handle is not None:
                api.CloseHandle(handle)
            if event:
                api.CloseHandle(event)


if __name__ == '__main__':
    mode, path = sys.argv[1:]
    if mode == 'actor':
        actor(Path(path))
    else:
        directory_guard(mode, Path(path))

"""One-shot epoch experiment. No production capture, manifest or recovery API."""
from contextlib import contextmanager
import ctypes
from ctypes import wintypes as W
import json
import os
from pathlib import Path
import sqlite3
import sys

from capture_namespace_probe import Input, Output
from max_logistics_collector.access import _api, _Overlapped, freeze_files, session_gate
from max_logistics_collector.managed import _load, _reference


def emit(value):
    print(json.dumps(value), flush=True)


def barrier(phase, **values):
    emit({'phase': phase, **values})
    if sys.stdin.readline().strip() != 'continue':
        raise RuntimeError('parent did not permit next phase')


@contextmanager
def epoch(directory):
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
    handle = api.CreateFileW(str(directory), 0x80000000, 7, None, 3,
                             0x02000000 | 0x40000000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    event, pending = None, False
    try:
        event = api.CreateEventW(None, True, False, None)
        if not event:
            raise ctypes.WinError(ctypes.get_last_error())
        overlap = _Overlapped()
        overlap.hEvent = event
        request = Input(1, ctypes.sizeof(Input), 1, 1)  # R only, no ACK/rearm
        response = Output()
        ok = api.DeviceIoControl(handle, 0x90240, ctypes.byref(request), ctypes.sizeof(request),
            ctypes.byref(response), ctypes.sizeof(response), None, ctypes.byref(overlap))
        if ok or ctypes.get_last_error() != 997:
            raise RuntimeError('no directory R epoch grant')
        pending = True

        def status():
            state = api.WaitForSingleObject(event, 0)
            count = W.DWORD()
            complete = bool(api.GetOverlappedResult(handle, ctypes.byref(overlap),
                                                    ctypes.byref(count), False))
            error = 0 if complete else ctypes.get_last_error()
            return {'pending': state == 258 and not complete and error == 996,
                    'complete': complete, 'error': error, 'event': state,
                    # Output data is diagnostic only after successful completion;
                    # never read a buffer the pending I/O can still be writing.
                    'original': response.original if complete else None,
                    'new': response.new if complete else None,
                    'flags': response.flags if complete else None}

        if not status()['pending']:
            raise RuntimeError('epoch invalid at grant')
        yield api, status
    finally:
        if pending:
            api.CancelIoEx(handle, ctypes.byref(overlap))
            if api.WaitForSingleObject(event, 5000) != 0:
                os._exit(97)  # disposable helper; do not free outstanding I/O buffers
            count = W.DWORD()
            complete = api.GetOverlappedResult(handle, ctypes.byref(overlap), ctypes.byref(count), False)
            if not complete and ctypes.get_last_error() != 995:  # completed cancellation
                os._exit(97)
        api.CloseHandle(handle)
        if event:
            api.CloseHandle(event)


def snapshot(main, profile, draft):
    """Exactly ONE attempt; parent owns all fixtures and verifies whole bundle."""
    draft.mkdir()
    with session_gate(mode='maintenance', profile_dir=profile):
        descriptor = _load(profile)
        if descriptor.active.path != str(main):
            raise RuntimeError('unexpected source path')
        barrier('before_epoch')
        with epoch(main.parent) as (api, status):
            # Discovery is deliberately outside freeze to expose the acquire gap.
            present = {suffix: Path(str(main) + suffix).exists()
                       for suffix in ('-journal', '-wal', '-shm')}
            barrier('discovered', present=present)
            if present['-wal'] or present['-shm']:
                emit({'verdict': 'refused', 'reason': 'unsupported-set'})
                return
            try:
                with freeze_files(main) as frozen:
                    source_ref = _reference(api, frozen._handles[main], main)
                    if source_ref != descriptor.active:
                        raise RuntimeError('source identity mismatch')
                    actual = {suffix: Path(str(main) + suffix) not in frozen.absent
                              for suffix in ('-journal', '-wal', '-shm')}
                    if actual != present:
                        emit({'verdict': 'refused', 'reason': 'presence-changed'})
                        return
                    selected = [main] + ([Path(str(main) + '-journal')] if actual['-journal'] else [])
                    references = {}
                    for path in selected:
                        reference = _reference(api, frozen._handles[path], path)
                        references[path.name] = {'volume': reference.volume_serial, 'id': reference.file_id}
                        with (draft / path.name).open('xb') as output:
                            chunk_index = 0
                            while True:
                                data = ctypes.create_string_buffer(32768)
                                count = W.DWORD()
                                if not api.ReadFile(frozen._handles[path], data, len(data), ctypes.byref(count), None):
                                    raise ctypes.WinError(ctypes.get_last_error())
                                if not count.value:
                                    break
                                output.write(data.raw[:count.value])
                                if path == main and chunk_index == 0:
                                    barrier('copying')
                                chunk_index += 1
                            output.flush()
                            os.fsync(output.fileno())
                    # Observe that this particular test was not already dirty;
                    # after this report there is no poll until parent permits C.
                    barrier('before_C', epoch_before=status())
                    at_c = status()
                    if not at_c['pending']:
                        emit({'verdict': 'refused', 'reason': 'epoch-invalid', 'epoch': at_c})
                        return
                    barrier('sealed_C', present=actual, references=references, epoch=at_c)
                    # No source reads or merging with any after-C sidecars here.
                    emit({'verdict': 'accepted-research-cut', 'present': actual,
                          'references': references, 'epoch_at_C': at_c, 'epoch_late': status()})
            except OSError as error:
                emit({'verdict': 'refused', 'reason': 'acquire-or-io',
                      'winerror': getattr(error, 'winerror', None)})


def competitor(main, material):
    """Explicit roles: SQLite updates or ordinary operations on genuine journal."""
    db = None
    emit({'phase': 'ready'})
    try:
        for line in sys.stdin:
            command = line.strip()
            if command == 'stop':
                return
            if command in ('install-journal', 'install-remove'):
                # The material is a real SQLite-produced journal, never a placeholder.
                with Path(str(main) + '-journal').open('xb') as output:
                    output.write(material.read_bytes())
                if command == 'install-remove':
                    Path(str(main) + '-journal').unlink()
                emit({'done': command})
            elif command == 'rewrite-journal':
                api = _api()
                from max_logistics_collector.access import _open
                handle = None
                try:
                    handle = _open(api, Path(str(main) + '-journal'), 0xC0000000, 3, 3)
                    with Path(str(main) + '-journal').open('r+b') as output:
                        output.write(material.read_bytes())
                        output.truncate()
                except OSError as error:
                    emit({'done': command, 'blocked': True, 'errno': error.errno,
                          'winerror': getattr(error, 'winerror', None)})
                else:
                    emit({'done': command, 'blocked': False})
                finally:
                    if handle is not None:
                        api.CloseHandle(handle)
            elif command == 'commit':
                from datetime import UTC, datetime
                from max_logistics_collector.storage import open_store, MessageKey, MessageObservation, TextReading
                with open_store(main, clock=lambda: datetime(2030, 1, 1, tzinfo=UTC)) as store:
                    store.observe(1, 'committed', MessageObservation(
                        MessageKey('max', 'max_link', 'EpochChat', 'EpochMessage'),
                        datetime(2030, 1, 1, tzinfo=UTC), TextReading('complete', 'committed')))
                emit({'done': command})
            elif command in ('begin', 'try-write'):
                try:
                    db = sqlite3.connect(main, timeout=0.1)
                    db.execute('PRAGMA cache_size=8')
                    db.execute('BEGIN IMMEDIATE')
                    db.execute('UPDATE message_versions SET text=?', ('z' * 2000000,))
                except sqlite3.Error as error:
                    emit({'done': command, 'sqlite_error': error.sqlite_errorcode})
                    if db is not None:
                        db.close()
                        db = None
                else:
                    emit({'done': command, 'sqlite_error': None})
                    if command == 'try-write':
                        db.rollback()
                        db.close()
                        db = None
            else:
                raise ValueError(command)
    finally:
        if db is not None:
            db.rollback()
            db.close()


if __name__ == '__main__':
    mode, main, profile_or_material, *rest = sys.argv[1:]
    if mode == 'snapshot':
        snapshot(Path(main), Path(profile_or_material), Path(rest[0]))
    else:
        competitor(Path(main), Path(profile_or_material))

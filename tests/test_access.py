"""Two-process Windows probes; all inputs are disposable synthetic files."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from max_logistics_collector.access import AccessBusyError, freeze_files, session_gate

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows handles required")

WORKER = r'''
import json, pathlib, sqlite3, sys
from max_logistics_collector.access import session_gate, freeze_files
kind, path = sys.argv[1:]
if kind in ('session', 'maintenance'):
    with session_gate(profile_dir=path, mode=kind):
        print('ready', flush=True)
        sys.stdin.readline()
elif kind == 'writer':
    db = sqlite3.connect(path)
    db.execute('BEGIN IMMEDIATE')
    db.execute('INSERT INTO items VALUES (2)')
    print('ready', flush=True)
    sys.stdin.readline()
    db.rollback()
    db.close()
elif kind == 'freeze':
    with freeze_files(path):
        print('ready', flush=True)
        sys.stdin.readline()
elif kind == 'operations':
    p = pathlib.Path(path)
    outcomes = []
    from max_logistics_collector.access import _api, _open
    api = _api()
    original = p.read_bytes()
    def write_open():
        handle = _open(api, p, 0xC0000000, 3, 3)
        assert api.CloseHandle(handle)
    def rename_restore():
        renamed = p.with_name(p.name + '.renamed')
        p.rename(renamed)
        renamed.rename(p)
    def unlink_restore():
        p.unlink()
        p.write_bytes(original)
    for action in (write_open, rename_restore, unlink_restore):
        try:
            action()
            outcomes.append('allowed')
        except OSError as error:
            outcomes.append([error.errno, getattr(error, 'winerror', None)])
    print(json.dumps(outcomes), flush=True)
elif kind == 'waiter':
    import ctypes
    import max_logistics_collector.access as access
    real_api = access._api()
    real_lock = real_api.LockFileEx
    signalled = False
    def observed_lock(*args):
        global signalled
        result = real_lock(*args)
        error = ctypes.get_last_error()
        if not result and error == 33 and not signalled:
            signalled = True
            print('contended', flush=True)
        ctypes.set_last_error(error)
        return result
    real_api.LockFileEx = observed_lock
    access._api = lambda: real_api
    with access.session_gate(profile_dir=path, mode='maintenance', timeout=5):
        print('ready', flush=True)
        sys.stdin.readline()
elif kind == 'trygate':
    from max_logistics_collector.access import AccessBusyError
    try:
        with session_gate(profile_dir=path, timeout=0.1):
            print('acquired', flush=True)
    except AccessBusyError:
        print('busy', flush=True)
elif kind == 'trywriter':
    try:
        db = sqlite3.connect(path, timeout=0.1)
        db.execute('BEGIN IMMEDIATE')
        db.execute('INSERT INTO items VALUES (3)')
    except sqlite3.OperationalError as error:
        print(json.dumps({'blocked': error.sqlite_errorcode}), flush=True)
    else:
        db.rollback()
        print('acquired', flush=True)
    finally:
        db.close()
'''


@pytest.fixture
def child():
    children = []

    def start(kind, path, expected='ready'):
        process = subprocess.Popen([sys.executable, '-u', '-c', WORKER, kind, str(path)],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True)
        children.append(process)
        # communicate/read readiness in a bounded thread, never unbounded readline.
        import concurrent.futures
        pool = concurrent.futures.ThreadPoolExecutor(1)
        future = pool.submit(process.stdout.readline)
        try:
            assert future.result(timeout=10).strip() == expected
        except BaseException:
            process.kill()
            process.wait(timeout=5)
            raise
        finally:
            pool.shutdown(wait=True)
        return process

    yield start
    for process in children:
        if process.poll() is None:
            process.kill()
        process.communicate(timeout=5)


def release(process):
    process.stdin.write('\n')
    process.stdin.flush()
    assert process.wait(timeout=5) == 0


@pytest.mark.parametrize('owner', ['session', 'maintenance'])
@pytest.mark.parametrize('contender', ['session', 'maintenance'])
@pytest.mark.parametrize('kill', [False, True])
def test_gate_busy_and_release(tmp_path, child, owner, contender, kill):
    process = child(owner, tmp_path)
    with pytest.raises(AccessBusyError):
        with session_gate(profile_dir=tmp_path, mode=contender, timeout=0.08):
            pytest.fail('concurrent owner')
    if kill:
        process.kill()
        process.wait(timeout=5)
    else:
        release(process)
    with session_gate(profile_dir=tmp_path, mode=contender, timeout=0.5):
        assert (tmp_path / 'access.lock').exists()


def test_exception_transition_and_nested_gate(tmp_path):
    with pytest.raises(LookupError):
        with session_gate(profile_dir=tmp_path, mode='maintenance') as token:
            token.resume_session()
            assert token.mode == 'session'
            result = subprocess.run([sys.executable, '-c', WORKER, 'trygate', str(tmp_path)],
                                    capture_output=True, text=True, timeout=10, check=True)
            assert result.stdout.strip() == 'busy'
            with pytest.raises(AccessBusyError):
                with session_gate(profile_dir=tmp_path, mode='maintenance', timeout=0):
                    pytest.fail('nested gate')
            raise LookupError()
    with session_gate(profile_dir=tmp_path, timeout=0):
        pass
    with pytest.raises(RuntimeError):
        token.resume_session()


def snapshot(directory):
    return {p.name: p.read_bytes() for p in directory.iterdir() if p.is_file()}


@pytest.mark.parametrize('sidecars', [False, True])
def test_freeze_blocks_other_process_file_operations(tmp_path, child, sidecars):
    main = tmp_path / 'synthetic.db'
    main.write_bytes(b'synthetic main')
    paths = [main]
    if sidecars:
        for suffix in ('-journal', '-wal', '-shm'):
            path = Path(str(main) + suffix)
            path.write_bytes(suffix.encode())
            paths.append(path)
    before = snapshot(tmp_path)
    process = child('freeze', main)
    for path in paths:
        probe = subprocess.run([sys.executable, '-c', WORKER, 'operations', str(path)],
                               capture_output=True, text=True, timeout=10, check=True)
        outcomes = json.loads(probe.stdout)
        assert len(outcomes) == 3
        assert all(value != 'allowed' and value[1] == 32 for value in outcomes)
    assert snapshot(tmp_path) == before
    release(process)
    assert snapshot(tmp_path) == before
    for path in paths:
        probe = subprocess.run([sys.executable, '-c', WORKER, 'operations', str(path)],
                               capture_output=True, text=True, timeout=10, check=True)
        assert json.loads(probe.stdout) == ['allowed'] * 3
    assert snapshot(tmp_path) == before


def test_partial_acquisition_cleanup_and_absence(tmp_path, child):
    main = tmp_path / 'synthetic.db'
    main.write_bytes(b'main')
    journal = Path(str(main) + '-journal')
    journal.write_bytes(b'journal')
    # Hold journal with a write handle in another process; main acquisition succeeds first.
    script = "import sys; f=open(sys.argv[1], 'r+b'); print('ready',flush=True); sys.stdin.readline()"
    process = subprocess.Popen([sys.executable, '-u', '-c', script, str(journal)],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        import concurrent.futures
        pool = concurrent.futures.ThreadPoolExecutor(1)
        try:
            assert pool.submit(process.stdout.readline).result(timeout=10).strip() == 'ready'
        except BaseException:
            process.kill()
            process.wait(timeout=5)
            raise
        finally:
            pool.shutdown(wait=True)
        before = snapshot(tmp_path)
        with pytest.raises(OSError) as error:
            with freeze_files(main):
                pytest.fail('journal writer not excluded')
        assert error.value.winerror == 32
        assert snapshot(tmp_path) == before
        # Main handle acquired before failure was released.
        with main.open('r+b'):
            pass
    finally:
        process.kill()
        process.communicate(timeout=5)
    journal.unlink()
    with freeze_files(main) as frozen:
        assert len(frozen.absent) == 3
        assert frozen.read_bytes(main) == b'main'
        # Explicit POC boundary: absent names are not locked by existing-file handles.
        journal.write_bytes(b'new sidecar')


def test_active_sqlite_writer_conflicts_with_freeze(tmp_path, child):
    import sqlite3
    main = tmp_path / 'synthetic.db'
    with sqlite3.connect(main) as db:
        db.execute('CREATE TABLE items(value INTEGER)')
    db.close()
    writer = child('writer', main)
    before = snapshot(tmp_path)
    with pytest.raises(OSError) as error:
        with freeze_files(main):
            pytest.fail('active writer accepted')
    assert error.value.winerror == 32
    assert snapshot(tmp_path) == before
    release(writer)
    with freeze_files(main):
        probe = subprocess.run([sys.executable, '-c', WORKER, 'trywriter', str(main)],
                               capture_output=True, text=True, timeout=10, check=True)
        assert json.loads(probe.stdout) == {'blocked': sqlite3.SQLITE_READONLY}
    probe = subprocess.run([sys.executable, '-c', WORKER, 'trywriter', str(main)],
                           capture_output=True, text=True, timeout=10, check=True)
    assert probe.stdout.strip() == 'acquired'


def test_waiter_acquires_after_release(tmp_path, child):
    owner = child('session', tmp_path)
    # Report comes only AFTER real LockFileEx failed with ERROR_LOCK_VIOLATION.
    waiter = child('waiter', tmp_path, expected='contended')
    release(owner)
    import concurrent.futures
    pool = concurrent.futures.ThreadPoolExecutor(1)
    try:
        assert pool.submit(waiter.stdout.readline).result(timeout=6).strip() == 'ready'
    except BaseException:
        waiter.kill()
        waiter.wait(timeout=5)
        raise
    finally:
        pool.shutdown(wait=True)
    release(waiter)


def test_freeze_kill_releases_handles(tmp_path, child):
    main = tmp_path / 'synthetic.db'
    main.write_bytes(b'synthetic')
    process = child('freeze', main)
    process.kill()
    process.wait(timeout=5)
    # TerminateProcess may signal termination before filesystem teardown completes.
    import time
    deadline = time.monotonic() + 3
    while True:
        try:
            with main.open('r+b'):
                pass
            break
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.02)


def test_crashed_rollback_bundle_never_opened_by_freeze(tmp_path):
    import sqlite3
    main = tmp_path / 'crashed.db'
    with sqlite3.connect(main) as db:
        db.execute('CREATE TABLE items(value BLOB)')
        db.execute("INSERT INTO items VALUES ('original')")
    db.close()
    script = '''
import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute('PRAGMA cache_size=8')
db.execute('BEGIN IMMEDIATE')
db.execute('UPDATE items SET value=?', (b'x' * 2000000,))
os._exit(91)
'''
    crash = subprocess.run([sys.executable, '-c', script, str(main)], timeout=10)
    assert crash.returncode == 91
    assert Path(str(main) + '-journal').exists()
    before = snapshot(tmp_path)
    with freeze_files(main) as frozen:
        for name, content in before.items():
            assert frozen.read_bytes(tmp_path / name) == content
    assert snapshot(tmp_path) == before

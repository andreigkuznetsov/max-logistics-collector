"""P2: only synthetic local files/profiles; no real MAX or user database."""

from dataclasses import asdict
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from max_logistics_collector.access import AccessBusyError, session_gate
from max_logistics_collector.managed import (
    ManagedCleanupError, RegistrationError, bootstrap_store, managed_open,
    pending_managed_closes, rebind_store,
)
from max_logistics_collector.storage import (
    MessageKey, MessageObservation, RunScope, StorageError, TextReading, open_store,
)

pytestmark = pytest.mark.skipif(os.name != 'nt', reason='Windows managed access')
T = datetime(2030, 1, 1, tzinfo=UTC)
KEY = MessageKey('max', 'max_link', 'Chat', 'Message')


@pytest.fixture
def database(tmp_path):
    path = tmp_path / 'data' / 'synthetic.db'
    path.parent.mkdir()
    with open_store(path, create=True, clock=lambda: T) as store:
        run = store.start_run(RunScope('max', 'max_link', 'Chat'), 'browser')
        store.observe(run, 'first', MessageObservation(KEY, T, TextReading('complete', 'one')))
        store.observe(run, 'second', MessageObservation(KEY, T, TextReading('complete', 'two')))
        store.observe(run, 'same', MessageObservation(KEY, T, TextReading('partial', 't')))
        store.observe(run, 'third', MessageObservation(KEY, T, TextReading('complete', 'three')))
    return path


@pytest.fixture
def profile(tmp_path):
    return tmp_path / 'profile'


def files(path):
    return {p.name: p.read_bytes() for p in path.iterdir() if p.is_file()}


def write_descriptor(profile, descriptor):
    (profile / 'store.json').write_text(json.dumps(descriptor), encoding='utf-8')


def test_bootstrap_managed_roundtrip(database, profile):
    before = files(database.parent)
    descriptor = bootstrap_store(database, profile_dir=profile)
    storage_id = descriptor.storage_id
    raw = json.loads((profile / 'store.json').read_text())
    assert raw == asdict(descriptor)
    assert raw['format'] == raw['generation'] == 1
    assert raw['phase'] == 'active' and raw['switch'] is None
    assert raw['active']['path'] == str(database.resolve())
    assert len(raw['active']['volume_serial']) == 8 and len(raw['active']['file_id']) == 16
    assert files(database.parent) == before
    for _ in range(2):
        with managed_open(storage_id, profile_dir=profile, clock=lambda: T) as store:
            assert store.get_message(KEY).current_version.text == 'three'
            assert [v.text for v in store.list_versions(KEY)] == ['one', 'two', 'three']
            assert [o.effective_revision for o in store.list_run_observations(1)] == [1, 2, 2, 3]
            assert store.get_run(1).status == 'running'
    assert files(database.parent) == before


def test_managed_writes_and_closes_before_gate_release(database, profile, monkeypatch):
    import max_logistics_collector.managed as module
    from max_logistics_collector.storage.sqlite import Store
    storage_id = bootstrap_store(database, profile_dir=profile).storage_id
    original = Store.close
    events = []
    def close(store):
        # Also called by temporary memory validation? health doesn't close the wrapper.
        with pytest.raises(AccessBusyError):
            with session_gate(profile_dir=profile, timeout=0):
                pytest.fail('gate released before SQLite close')
        original(store)
        events.append('closed')
    monkeypatch.setattr(Store, 'close', close)
    with managed_open(storage_id, profile_dir=profile, clock=lambda: T) as store:
        run = store.start_run(RunScope('max', 'max_link', 'OtherChat'), 'bot')
    assert events == ['closed']
    with pytest.raises(StorageError) as closed:
        store.get_run(run)
    with pytest.raises(sqlite3.ProgrammingError):
        store._connection.execute('SELECT 1')
    with session_gate(profile_dir=profile, timeout=0):
        pass
    monkeypatch.setattr(Store, 'close', original)
    with managed_open(storage_id, profile_dir=profile) as reopened:
        assert reopened.get_run(run).status == 'running'


def test_repeated_bootstrap_and_other_database_conflict(database, profile, tmp_path):
    storage_id = bootstrap_store(database, profile_dir=profile).storage_id
    descriptor = (profile / 'store.json').read_bytes()
    other = tmp_path / 'other.db'
    with open_store(other, create=True):
        pass
    before = files(database.parent)
    for path in (database, other):
        with pytest.raises(RegistrationError):
            bootstrap_store(path, profile_dir=profile)
        assert (profile / 'store.json').read_bytes() == descriptor
        assert files(database.parent) == before


@pytest.mark.parametrize('mutation', [
    lambda d: d.update(format=2), lambda d: d.update(format=True),
    lambda d: d.update(generation=0), lambda d: d.update(generation=True),
    lambda d: d.update(storage_id='bad'), lambda d: d.update(phase='switch_pending'),
    lambda d: d.update(switch={}), lambda d: d.update(profile='other'),
    lambda d: d.update(extra=1), lambda d: d['active'].update(file_id='bad'),
    lambda d: d['active'].update(path='relative.db'), lambda d: d['active'].update(extra=1),
])
def test_invalid_descriptor_fails_unchanged(database, profile, mutation):
    descriptor = asdict(bootstrap_store(database, profile_dir=profile))
    storage_id = descriptor['storage_id']
    mutation(descriptor)
    write_descriptor(profile, descriptor)
    before, registered = files(database.parent), files(profile)
    with pytest.raises(RegistrationError):
        with managed_open(storage_id, profile_dir=profile):
            pytest.fail('invalid descriptor accepted')
    assert files(database.parent) == before and files(profile) == registered
    with session_gate(profile_dir=profile, timeout=0):
        pass


@pytest.mark.parametrize('raw', [b'{', b'[]', b'{"format":1,"format":1}', b'\xff', b' ' * 65537],
                         ids=['truncated', 'array', 'duplicate', 'encoding', 'oversized'])
def test_corrupt_descriptor_no_fallback(database, profile, raw):
    storage_id = bootstrap_store(database, profile_dir=profile).storage_id
    (profile / 'store.json').rename(profile / 'old.tmp')
    (profile / 'store.json').write_bytes(raw)
    before = files(database.parent)
    with pytest.raises(RegistrationError):
        with managed_open(storage_id, profile_dir=profile):
            pytest.fail('fallback')
    assert (profile / 'store.json').read_bytes() == raw
    assert files(database.parent) == before


def test_missing_registration_and_explicit_new_identity(database, profile):
    first = bootstrap_store(database, profile_dir=profile)
    storage_id = first.storage_id
    (profile / 'store.json').unlink()
    with pytest.raises(RegistrationError):
        with managed_open(storage_id, profile_dir=profile):
            pytest.fail('automatic registration')
    second = bootstrap_store(database, profile_dir=profile)
    assert first.storage_id != second.storage_id
    assert first.active == second.active
    with pytest.raises(RegistrationError):
        with managed_open(first.storage_id, profile_dir=profile):
            pytest.fail('old logical identity reused')
    with managed_open(second.storage_id, profile_dir=profile) as store:
        assert store.get_run(1).status == 'running'


def test_rename_rebind_same_identity_and_generation(database, profile):
    first = bootstrap_store(database, profile_dir=profile)
    storage_id = first.storage_id
    moved = database.with_name('renamed.db')
    database.rename(moved)
    with pytest.raises(FileNotFoundError):
        with managed_open(storage_id, profile_dir=profile):
            pytest.fail('old path exists')
    second = rebind_store(moved, profile_dir=profile)
    assert second.storage_id == first.storage_id and second.generation == 2
    assert second.active.file_id == first.active.file_id
    assert second.active.path == str(moved.resolve())
    with managed_open(storage_id, profile_dir=profile) as store:
        assert store.get_message(KEY).current_version.text == 'three'
    with pytest.raises(RegistrationError):
        rebind_store(moved, profile_dir=profile)


def test_replacement_and_copy_cannot_rebind(database, profile):
    storage_id = bootstrap_store(database, profile_dir=profile).storage_id
    registered = (profile / 'store.json').read_bytes()
    original = database.with_name('original.db')
    database.rename(original)
    database.write_bytes(original.read_bytes())
    before = files(database.parent)
    with pytest.raises(RegistrationError):
        with managed_open(storage_id, profile_dir=profile):
            pytest.fail('replacement accepted')
    with pytest.raises(RegistrationError):
        rebind_store(database, profile_dir=profile)
    assert files(database.parent) == before
    assert (profile / 'store.json').read_bytes() == registered


@pytest.mark.parametrize('suffix', ['-journal', '-wal', '-shm'])
@pytest.mark.parametrize('registered', [False, True])
def test_sidecars_rejected_without_changes(database, profile, suffix, registered):
    if registered:
        storage_id = bootstrap_store(database, profile_dir=profile).storage_id
    Path(str(database) + suffix).write_bytes(b'synthetic sidecar')
    before = files(database.parent)
    with pytest.raises(RegistrationError):
        if registered:
            with managed_open(storage_id, profile_dir=profile):
                pytest.fail('sidecar accepted')
        else:
            storage_id = bootstrap_store(database, profile_dir=profile).storage_id
    assert files(database.parent) == before
    assert (profile / 'store.json').exists() == registered
    with session_gate(profile_dir=profile, timeout=0):
        pass


@pytest.mark.parametrize('kind', ['missing', 'empty', 'foreign', 'newer', 'corrupt'])
def test_unhealthy_bootstrap_no_creation_or_mutation(tmp_path, profile, kind):
    path = tmp_path / 'input.db'
    if kind == 'empty':
        path.touch()
    elif kind == 'foreign':
        with sqlite3.connect(path) as db:
            db.execute('CREATE TABLE other(value)')
        db.close()
    elif kind == 'newer':
        with open_store(path, create=True):
            pass
        with sqlite3.connect(path) as db:
            db.execute('PRAGMA user_version=2')
        db.close()
    elif kind == 'corrupt':
        path.write_bytes(b'not a SQLite database')
    before = {p.name: p.read_bytes() for p in tmp_path.glob('input.db*')}
    with pytest.raises((RegistrationError, StorageError, FileNotFoundError)):
        bootstrap_store(path, profile_dir=profile)
    assert {p.name: p.read_bytes() for p in tmp_path.glob('input.db*')} == before
    assert not (profile / 'store.json').exists()


@pytest.mark.parametrize('operation', ['rename', 'fsync', 'replace'])
def test_publication_failure_preserves_database_and_registration(database, profile, monkeypatch, operation):
    import max_logistics_collector.managed as module
    old = bootstrap_store(database, profile_dir=profile) if operation == 'replace' else None
    before = files(database.parent)
    raw = (profile / 'store.json').read_bytes() if old else None
    def fail(*args, **kwargs):
        raise OSError('synthetic publication error')
    monkeypatch.setattr(module.os, operation, fail)
    with pytest.raises(OSError):
        if old:
            moved = database.with_name('renamed.db')
            # pathlib.rename uses patched os.rename only for the 'rename' case,
            # which never enters this branch.
            database.rename(moved)
            before = files(database.parent)
            rebind_store(moved, profile_dir=profile)
        else:
            storage_id = bootstrap_store(database, profile_dir=profile).storage_id
    assert files(database.parent) == before
    assert ((profile / 'store.json').read_bytes() if old else None) == raw
    assert not list(profile.glob('.store-*.tmp'))
    with session_gate(profile_dir=profile, timeout=0):
        pass


def test_error_inside_managed_closes_and_preserves_run(database, profile):
    storage_id = bootstrap_store(database, profile_dir=profile).storage_id
    with pytest.raises(LookupError):
        with managed_open(storage_id, profile_dir=profile) as store:
            raise LookupError('synthetic')
    with pytest.raises(StorageError) as closed:
        store.get_run(1)
    with pytest.raises(sqlite3.ProgrammingError):
        store._connection.execute('SELECT 1')
    with managed_open(storage_id, profile_dir=profile) as again:
        assert again.get_run(1).status == 'running'


def test_error_opening_sqlite_releases_pin_and_gate(database, profile, monkeypatch):
    import max_logistics_collector.managed as module
    storage_id = bootstrap_store(database, profile_dir=profile).storage_id
    before = files(database.parent)
    original = module.open_store
    def fail(*args, **kwargs):
        raise StorageError('synthetic open error')
    monkeypatch.setattr(module, 'open_store', fail)
    with pytest.raises(StorageError):
        with managed_open(storage_id, profile_dir=profile):
            pytest.fail('success')
    assert files(database.parent) == before
    moved = database.with_name('rename-test.db')
    database.rename(moved)
    moved.rename(database)
    monkeypatch.setattr(module, 'open_store', original)
    with managed_open(storage_id, profile_dir=profile) as store:
        assert store.get_run(1).status == 'running'


def gate_probe(profile):
    # One-shot child signals only the result of the real lock attempt. The parent
    # retains the tested state until communicate completes (no startup race).
    script = r'''
import sys
from max_logistics_collector.access import session_gate, AccessBusyError
try:
    with session_gate(profile_dir=sys.argv[1], timeout=0.05):
        print('acquired', flush=True)
except AccessBusyError:
    print('busy', flush=True)
'''
    return subprocess.run([sys.executable, '-u', '-c', script, str(profile)],
                          capture_output=True, text=True, check=True, timeout=10).stdout.strip()


def assert_revoked(store):
    operations = [
        lambda: store.get_run(1), lambda: store.get_message(KEY),
        lambda: store.list_versions(KEY), lambda: store.list_run_observations(1),
        lambda: store.start_run(RunScope('max', 'max_link', 'Chat'), 'browser'),
        lambda: store.observe(1, 'after-exit', MessageObservation(KEY, T, TextReading('complete', 'bad'))),
        lambda: store.finish_run(1, 'succeeded'), lambda: store.mark_interrupted(1),
        store.close, store.__enter__, lambda: store.__exit__(None, None, None),
    ]
    for operation in operations:
        with pytest.raises(StorageError):
            operation()


@pytest.mark.parametrize('scenario', ['normal', 'before-close', 'after-close',
                                     'final-fails', 'body-and-close', 'body-and-final'])
def test_managed_cleanup_faults(database, profile, monkeypatch, scenario):
    """Real connection; Store.close/final close failures below are INJECTIONS."""
    import max_logistics_collector.managed as module
    from max_logistics_collector.storage.sqlite import Store
    storage_id = bootstrap_store(database, profile_dir=profile).storage_id
    baseline_pending = pending_managed_closes()
    original_close = Store.close
    final_close = module._final_close
    calls = []
    primary_error = StorageError('injected primary close error')
    final_error = sqlite3.OperationalError('injected final close error')
    body_error = LookupError('original body failure')
    view = None

    def primary(store):
        calls.append('primary')
        assert gate_probe(profile) == 'busy'
        if scenario == 'after-close':
            original_close(store)
        if scenario != 'normal':
            raise primary_error
        original_close(store)

    def final(connection):
        calls.append('final')
        assert gate_probe(profile) == 'busy'
        if scenario in ('final-fails', 'body-and-final'):
            raise final_error
        final_close(connection)

    monkeypatch.setattr(Store, 'close', primary)
    monkeypatch.setattr(module, '_final_close', final)
    cleanup_error = None
    try:
        try:
            with managed_open(storage_id, profile_dir=profile) as view:
                assert view.get_run(1).status == 'running'
                if scenario.startswith('body-'):
                    raise body_error
        except BaseExceptionGroup as group:
            assert scenario.startswith('body-')
            assert group.exceptions[0] is body_error
            cleanup_error = group.exceptions[1]
        except ManagedCleanupError as error:
            assert scenario not in ('normal', 'body-and-close', 'body-and-final')
            cleanup_error = error
        else:
            assert scenario == 'normal'
        assert_revoked(view)
        if scenario == 'normal':
            assert cleanup_error is None
        else:
            assert isinstance(cleanup_error, ManagedCleanupError)
            assert cleanup_error.errors[0] is primary_error
        if scenario in ('final-fails', 'body-and-final'):
            assert calls == ['primary', 'final']
            owner = cleanup_error.pending_close
            assert owner in pending_managed_closes() and not owner.released
            assert cleanup_error.errors[1] is final_error
            assert view._connection.execute('SELECT 1').fetchone() == (1,)
            assert gate_probe(profile) == 'busy'
            # A failed explicit retry is bounded, does not repeat primary close,
            # and retains exactly the same owner/protection.
            with pytest.raises(ManagedCleanupError) as retry:
                owner.retry_close()
            assert retry.value.pending_close is owner
            assert calls == ['primary', 'final', 'final']
            assert gate_probe(profile) == 'busy'
            monkeypatch.setattr(module, '_final_close', final_close)
            owner.retry_close()
            assert owner.released and owner not in pending_managed_closes()
            owner.retry_close()  # confirmed/released handle is idempotent
        else:
            assert calls == (['primary'] if scenario in ('normal', 'after-close')
                             else ['primary', 'final'])
            if cleanup_error:
                assert cleanup_error.pending_close is None
        with pytest.raises(sqlite3.ProgrammingError):
            view._connection.execute('SELECT 1')
        assert gate_probe(profile) == 'acquired'
        assert pending_managed_closes() == baseline_pending
        monkeypatch.setattr(Store, 'close', original_close)
        monkeypatch.setattr(module, '_final_close', final_close)
        with managed_open(storage_id, profile_dir=profile) as reopened:
            assert reopened.get_run(1).status == 'running'
    finally:
        # Explicit deterministic cleanup even when an assertion fails. No GC.
        monkeypatch.setattr(Store, 'close', original_close)
        monkeypatch.setattr(module, '_final_close', final_close)
        for owner in pending_managed_closes():
            if owner not in baseline_pending:
                owner.retry_close()
        if view is not None and not module._is_closed(view._connection):
            final_close(view._connection)


def test_pending_cleanup_retains_identity_pin_until_explicit_completion(database, profile, monkeypatch):
    import max_logistics_collector.managed as module
    from max_logistics_collector.storage.sqlite import Store
    storage_id = bootstrap_store(database, profile_dir=profile).storage_id
    original_close, final_close = Store.close, module._final_close
    def fail(*args):
        raise StorageError('injected close error')
    monkeypatch.setattr(Store, 'close', fail)
    monkeypatch.setattr(module, '_final_close', fail)
    owner = None
    try:
        with pytest.raises(ManagedCleanupError) as failed:
            with managed_open(storage_id, profile_dir=profile) as view:
                pass
        owner = failed.value.pending_close
        assert owner in pending_managed_closes()
        # Isolate the identity pin from SQLite's own handles: complete the native
        # close, but leave ownership with the pending owner until explicit retry.
        final_close(view._connection)
        with pytest.raises(OSError) as blocked:
            database.rename(database.with_name('must-not-rename.db'))
        assert blocked.value.winerror == 32
        assert gate_probe(profile) == 'busy'
        owner.retry_close()  # probe sees already closed; injected final is not called
        assert owner.released
        moved = database.with_name('rename-probe.db')
        database.rename(moved)
        moved.rename(database)
        assert gate_probe(profile) == 'acquired'
    finally:
        monkeypatch.setattr(Store, 'close', original_close)
        monkeypatch.setattr(module, '_final_close', final_close)
        if owner is not None and not owner.released:
            owner.retry_close()


def test_bootstrap_rejects_broken_history_not_just_sqlite_integrity(database, profile):
    with sqlite3.connect(database, autocommit=True) as db:
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('BEGIN')
        observation_id = db.execute('SELECT created_by_observation_id FROM message_versions WHERE revision=2').fetchone()[0]
        db.execute('DELETE FROM observations WHERE result=?', ('no_change',))
        db.execute('DELETE FROM message_versions WHERE revision=2')
        db.execute('DELETE FROM observations WHERE id=?', (observation_id,))
        db.execute('COMMIT')
        assert db.execute('PRAGMA integrity_check').fetchone() == ('ok',)
        assert db.execute('PRAGMA foreign_key_check').fetchall() == []
    db.close()
    before = files(database.parent)
    with pytest.raises(StorageError):
        storage_id = bootstrap_store(database, profile_dir=profile).storage_id
    assert files(database.parent) == before


@pytest.mark.parametrize('corruption', ['seen', 'effective', 'creator', 'payload', 'time', 'noop-version'])
def test_bootstrap_rejects_application_corruption(database, profile, corruption):
    with sqlite3.connect(database) as db:
        if corruption == 'seen':
            db.execute("UPDATE messages SET last_seen_at='2031-01-01T00:00:00+00:00'")
        elif corruption == 'effective':
            db.execute("UPDATE observations SET effective_revision=3 WHERE result='no_change'")
        elif corruption == 'creator':
            # Valid FK, but no_change cannot be the creator of revision 2.
            db.execute("UPDATE message_versions SET created_by_observation_id="
                       "(SELECT id FROM observations WHERE result='no_change') WHERE revision=2")
        elif corruption == 'payload':
            db.execute("UPDATE observations SET payload_json='{}' WHERE id=1")
        elif corruption == 'time':
            db.execute("UPDATE message_versions SET message_time_raw='bad',"
                       "message_time_value='2030-02-30',message_time_precision='date' WHERE revision=1")
        else:
            db.execute("UPDATE message_versions SET text='two',last_content_change_detected_at="
                       "(SELECT last_content_change_detected_at FROM message_versions WHERE revision=2) "
                       "WHERE revision=3")
        assert db.execute('PRAGMA integrity_check').fetchone() == ('ok',)
        assert db.execute('PRAGMA foreign_key_check').fetchall() == []
    db.close()
    before = files(database.parent)
    with pytest.raises(StorageError):
        storage_id = bootstrap_store(database, profile_dir=profile).storage_id
    assert files(database.parent) == before
    assert not (profile / 'store.json').exists()


def test_complex_valid_history_not_rejected(database, profile):
    from datetime import timedelta
    from max_logistics_collector.storage import (
        AuthorReading, AvailabilityReading, MessageTimeReading, SourceEditEvidence,
    )
    # Different run, same observed_at, backward service clocks, author/time-only
    # updates, conflicts, unknown last edited time and availability transitions.
    with open_store(database, clock=lambda: T - timedelta(days=20)) as store:
        run = store.start_run(RunScope('max', 'max_link', 'Chat'), 'bot')
        readings = [
            dict(text=TextReading('absent'), author=AuthorReading('Synthetic', 'profile')),
            dict(text=TextReading('complete', ''), author=AuthorReading('Conflict', 'message_header'),
                 message_time=MessageTimeReading('minute', '2029-12-31T12:00', 'minute')),
            dict(text=TextReading('complete', ''), source_edit=SourceEditEvidence(
                'e1', 'synthetic evidence', MessageTimeReading('known', '2029-12-31T12:01', 'minute', '+03:00'))),
            dict(text=TextReading('partial', 'part'), source_edit=SourceEditEvidence(
                'e2', 'new evidence', MessageTimeReading('unknown'))),
            dict(text=TextReading('absent'), availability=AvailabilityReading('unavailable', 'no_access')),
            dict(text=TextReading('absent'), availability=AvailabilityReading('not_in_selection')),
            dict(text=TextReading('complete', 'returned')),
        ]
        for index, fields in enumerate(readings):
            store.observe(run, f'complex-{index}', MessageObservation(KEY, T, **fields))
        store.finish_run(run, 'succeeded')
        before_record = store.get_message(KEY)
        before_versions = store.list_versions(KEY)
    before = files(database.parent)
    storage_id = bootstrap_store(database, profile_dir=profile).storage_id
    with managed_open(storage_id, profile_dir=profile) as store:
        assert store.get_message(KEY) == before_record
        assert store.list_versions(KEY) == before_versions
    assert files(database.parent) == before


def test_initial_publication_never_overwrites_racing_registration(database, profile, monkeypatch):
    import max_logistics_collector.managed as module
    rename = module.os.rename
    def conflicting(source, target):
        Path(target).write_bytes(b'existing registration')
        return rename(source, target)
    monkeypatch.setattr(module.os, 'rename', conflicting)
    before = files(database.parent)
    with pytest.raises(FileExistsError):
        storage_id = bootstrap_store(database, profile_dir=profile).storage_id
    assert (profile / 'store.json').read_bytes() == b'existing registration'
    assert not list(profile.glob('.store-*.tmp'))
    assert files(database.parent) == before


def test_default_profile_without_touching_user_localappdata(database, tmp_path, monkeypatch):
    local = tmp_path / 'synthetic-localappdata'
    monkeypatch.setenv('LOCALAPPDATA', str(local))
    storage_id = bootstrap_store(database).storage_id
    assert (local / 'max-logistics-collector' / 'store.json').exists()
    with managed_open(storage_id) as store:
        assert store.get_message(KEY).current_version.text == 'three'


@pytest.mark.parametrize('storage_id', [None, True, 'not-a-uuid', 'AAAAAAAA-AAAA-AAAA-AAAA-AAAAAAAAAAAA'])
def test_invalid_logical_identity_fails_before_profile_creation(profile, storage_id):
    with pytest.raises(RegistrationError):
        with managed_open(storage_id, profile_dir=profile):
            pytest.fail('invalid logical identity')
    assert not profile.exists()


@pytest.mark.parametrize('point', ['before', 'after'])
def test_process_crash_publication_boundary(database, profile, point):
    storage_id = '00000000-0000-0000-0000-000000000001'
    script = r'''
import sys
import max_logistics_collector.managed as module
point, profile, database = sys.argv[1:]
rename = module.os.rename
def barrier_rename(source, target):
    if point == 'after':
        rename(source, target)
    print('ready', flush=True)
    sys.stdin.readline()
    if point == 'before':
        rename(source, target)
module.os.rename = barrier_rename
module.bootstrap_store(database, profile_dir=profile)
'''
    before = files(database.parent)
    process = subprocess.Popen([sys.executable, '-u', '-c', script, point, str(profile), str(database)],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    import concurrent.futures
    pool = concurrent.futures.ThreadPoolExecutor(1)
    try:
        assert pool.submit(process.stdout.readline).result(timeout=10).strip() == 'ready'
        process.kill()
        process.wait(timeout=5)
        assert files(database.parent) == before
        if point == 'before':
            assert not (profile / 'store.json').exists()
            assert list(profile.glob('.store-*.tmp'))
            with pytest.raises(RegistrationError):
                with managed_open(storage_id, profile_dir=profile):
                    pytest.fail('orphan tmp selected')
            storage_id = bootstrap_store(database, profile_dir=profile).storage_id
        storage_id = json.loads((profile / 'store.json').read_text())['storage_id']
        with managed_open(storage_id, profile_dir=profile) as store:
            assert store.get_run(1).status == 'running'
            assert store.get_message(KEY).current_version.text == 'three'
        assert files(database.parent) == before
    finally:
        if process.poll() is None:
            process.kill()
        process.communicate(timeout=5)
        pool.shutdown(wait=True)


WORKER = r'''
import sys
from max_logistics_collector.managed import bootstrap_store, managed_open
from max_logistics_collector.access import session_gate
kind, profile, database = sys.argv[1:]
if kind == 'managed':
    import json
    from pathlib import Path
    storage_id = json.loads((Path(profile) / 'store.json').read_text())['storage_id']
    with managed_open(storage_id, profile_dir=profile):
        print('ready', flush=True)
        sys.stdin.readline()
elif kind == 'bootstrap':
    import max_logistics_collector.managed as module
    publish = module._publish
    def held_publish(*args, **kwargs):
        print('ready', flush=True)
        sys.stdin.readline()
        return publish(*args, **kwargs)
    module._publish = held_publish
    storage_id = bootstrap_store(database, profile_dir=profile).storage_id
'''


@pytest.mark.parametrize('owner', ['bootstrap', 'managed'])
def test_competing_processes_gate_until_full_operation_finishes(database, profile, owner):
    storage_id = '00000000-0000-0000-0000-000000000001'
    if owner == 'managed':
        storage_id = bootstrap_store(database, profile_dir=profile).storage_id
    process = subprocess.Popen([sys.executable, '-u', '-c', WORKER, owner, str(profile), str(database)],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    import concurrent.futures
    pool = concurrent.futures.ThreadPoolExecutor(1)
    try:
        assert pool.submit(process.stdout.readline).result(timeout=10).strip() == 'ready'
        before = files(database.parent)
        with pytest.raises(AccessBusyError):
            bootstrap_store(database, profile_dir=profile, timeout=0.05)
        with pytest.raises(AccessBusyError):
            with managed_open(storage_id, profile_dir=profile, timeout=0.05):
                pytest.fail('concurrent opening')
        assert files(database.parent) == before
        process.stdin.write('\n')
        process.stdin.flush()
        assert process.wait(timeout=5) == 0
        storage_id = json.loads((profile / 'store.json').read_text())['storage_id']
        with managed_open(storage_id, profile_dir=profile) as store:
            assert store.get_run(1).status == 'running'
    finally:
        if process.poll() is None:
            process.kill()
        process.communicate(timeout=5)
        pool.shutdown(wait=True)

"""Research-only epoch protocol; no production capture or source-journal recovery."""
import concurrent.futures
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys

import pytest

from max_logistics_collector.access import session_gate
from max_logistics_collector.managed import bootstrap_store
from max_logistics_collector.storage import MessageKey, MessageObservation, RunScope, TextReading, open_store

pytestmark = pytest.mark.skipif(os.name != 'nt', reason='Real local Windows NTFS probes')
HELPER = Path(__file__).parent / 'helpers' / 'capture_epoch_probe.py'
T = datetime(2030, 1, 1, tzinfo=UTC)
KEY = MessageKey('max', 'max_link', 'EpochChat', 'EpochMessage')
BASE = 'synthetic-' + 'a' * 180000
TABLES = ('runs', 'messages', 'observations', 'message_versions', 'sqlite_sequence')


class Peer:
    def __init__(self, process):
        self.process = process

    def read(self):
        pool = concurrent.futures.ThreadPoolExecutor(1)
        try:
            line = pool.submit(self.process.stdout.readline).result(timeout=10)
            assert line, 'helper exited before expected phase'
            return json.loads(line)
        except BaseException:
            if self.process.poll() is None:
                self.process.kill()
            self.process.wait(timeout=5)
            raise
        finally:
            pool.shutdown(wait=True)

    def command(self, command):
        self.process.stdin.write(command + '\n')
        self.process.stdin.flush()
        return self.read()

    def stop(self):
        self.process.stdin.write('stop\n')
        self.process.stdin.flush()
        assert self.process.wait(timeout=6) == 0


@pytest.fixture
def peers():
    children = []
    def start(*args):
        process = subprocess.Popen([sys.executable, '-u', str(HELPER), *map(str, args)],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True)
        children.append(process)
        return Peer(process)
    yield start
    for process in children:
        if process.poll() is None:
            process.kill()
        process.communicate(timeout=5)


def logical_rows(connection):
    return {table: connection.execute(f'SELECT * FROM {table} ORDER BY 1,2').fetchall()
            for table in TABLES}


def crash_sqlite(path, extra_page=False):
    """Real SQLite writes to a HEALTHY disposable fixture, then exits before COMMIT."""
    script = '''
import os, sqlite3, sys
db=sqlite3.connect(sys.argv[1], autocommit=True)
db.execute('PRAGMA cache_size=8')
db.execute('BEGIN IMMEDIATE')
if sys.argv[2]=='1':
    db.execute("UPDATE messages SET last_seen_at='2030-01-02T00:00:00.000000Z'")
db.execute('UPDATE message_versions SET text=?', ('x'*2000000,))
os._exit(91)
'''
    completed = subprocess.run([sys.executable, '-c', script, str(path), str(int(extra_page))], timeout=10)
    assert completed.returncode == 91
    journal = Path(str(path) + '-journal')
    assert journal.exists() and journal.stat().st_size > 512


@pytest.fixture
def fixture(tmp_path):
    source_dir = tmp_path / 'source'
    source_dir.mkdir()
    main = source_dir / 'synthetic.db'
    with open_store(main, create=True, clock=lambda: T) as store:
        run = store.start_run(RunScope('max', 'max_link', KEY.chat_id), 'browser')
        store.observe(run, 'first', MessageObservation(KEY, T, TextReading('complete', BASE)))
        oracle = logical_rows(store._connection)
    profile = tmp_path / 'profile'
    bootstrap_store(main, profile_dir=profile)
    # Matching, genuine journal material for explicitly arbitrary-file fault probes.
    material_dir = tmp_path / 'material'
    material_dir.mkdir()
    material_main = material_dir / main.name
    shutil.copyfile(main, material_main)
    crash_sqlite(material_main, extra_page=True)
    return main, profile, Path(str(material_main) + '-journal'), oracle


def bundle(main):
    return {p.name: p.read_bytes() for p in main.parent.iterdir() if p.is_file()}


def assert_accepted(result, draft, expected_bundle, oracle, source, profile):
    assert result['verdict'] == 'accepted-research-cut'
    assert result['epoch_at_C']['pending']
    expected_presence = {suffix: source.name + suffix in expected_bundle
                         for suffix in ('-journal', '-wal', '-shm')}
    assert result['present'] == expected_presence
    assert set(result['references']) == set(expected_bundle)
    volume = json.loads((profile / 'store.json').read_text())['active']['volume_serial']
    # All fixtures are ordinary files in the same canonical directory. stat is
    # independent of the helper's ctypes file-ID conversion; actors never replace
    # an accepted pre-C file after C.
    assert result['references'] == {
        name: {'id': format((source.parent / name).stat().st_ino, '016x'), 'volume': volume}
        for name in expected_bundle
    }
    # Whole-set oracle: exact names + simultaneous presence + full bytes, not
    # independently matching digests from potentially different source moments.
    assert {p.name: p.read_bytes() for p in draft.iterdir()} == expected_bundle
    before = bundle(source)
    # ONLY the disposable draft copy is opened by SQLite. Native rollback here
    # is an independent oracle experiment, never source or a production worker.
    verification = draft.with_name(draft.name + '-verification')
    shutil.copytree(draft, verification)
    connection = sqlite3.connect(verification / source.name)
    try:
        assert connection.execute('PRAGMA integrity_check').fetchone() == ('ok',)
        assert connection.execute('PRAGMA foreign_key_check').fetchall() == []
        assert logical_rows(connection) == oracle
    finally:
        connection.close()
    assert bundle(source) == before
    assert {p.name: p.read_bytes() for p in draft.iterdir()} == expected_bundle


def drive(snapshot, action=None):
    seen = []
    value = snapshot.read()
    while 'phase' in value:
        seen.append(value['phase'])
        if action:
            action(value)
        value = snapshot.command('continue')
    assert snapshot.process.wait(timeout=6) == 0
    print(json.dumps({'phases': seen, 'verdict': value.get('verdict'),
                      'reason': value.get('reason'), 'winerror': value.get('winerror'),
                      'late_complete': value.get('epoch_late', {}).get('complete')}, sort_keys=True))
    return value, seen


@pytest.mark.parametrize('hot', [False, True])
def test_quiet_epoch_accepts_whole_healthy_or_hot_bundle(fixture, tmp_path, peers, hot):
    main, profile, material, oracle = fixture
    if hot:
        crash_sqlite(main)  # source becomes hot NOW; never open it via SQLite again
    expected = bundle(main)
    draft = tmp_path / 'draft'
    result, seen = drive(peers('snapshot', main, profile, draft))
    assert seen == ['before_epoch', 'discovered', 'copying', 'before_C', 'sealed_C']
    assert bundle(main) == expected
    assert_accepted(result, draft, expected, oracle, main, profile)
    with session_gate(profile_dir=profile, timeout=0):
        pass


@pytest.mark.parametrize('phase', ['before_epoch', 'discovered', 'copying', 'sealed_C'])
def test_genuine_journal_namespace_install_across_windows(fixture, tmp_path, peers, phase):
    main, profile, material, oracle = fixture
    original = bundle(main)
    actor = peers('actor', main, material)
    assert actor.read()['phase'] == 'ready'
    expected = original
    installed = False
    def action(value):
        nonlocal expected, installed
        if value['phase'] == phase:
            assert actor.command('install-journal')['done'] == 'install-journal'
            installed = True
            if phase == 'before_epoch':
                expected = bundle(main)  # genuine matching journal already present at E start
    draft = tmp_path / 'draft'
    result, seen = drive(peers('snapshot', main, profile, draft), action)
    assert installed
    if phase in ('discovered', 'copying'):
        assert result['verdict'] == 'refused'
        assert 'sealed_C' not in seen
    else:
        assert_accepted(result, draft, expected, oracle, main, profile)
        if phase == 'sealed_C':
            assert result['epoch_late']['complete']
            assert source_journal_name(main) not in expected
    actor.stop()
    assert main.read_bytes() == original[main.name]
    assert Path(str(main) + '-journal').read_bytes() == material.read_bytes()
    assert not (profile / 'recovery').exists()


def source_journal_name(main):
    return main.name + '-journal'


@pytest.mark.parametrize('phase', ['before_epoch', 'discovered', 'copying', 'sealed_C'])
def test_real_sqlite_writer_across_windows(fixture, tmp_path, peers, phase):
    main, profile, material, oracle = fixture
    expected = bundle(main)
    actor = peers('actor', main, material)
    assert actor.read()['phase'] == 'ready'
    response = None
    def action(value):
        nonlocal response, expected, oracle
        if value['phase'] == phase:
            command = 'commit' if phase == 'before_epoch' else ('begin' if phase == 'discovered' else 'try-write')
            response = actor.command(command)
            if phase == 'before_epoch':
                expected = bundle(main)
                # Source remains healthy here: commit completed before epoch.
                with open_store(main) as store:
                    oracle = logical_rows(store._connection)
                    assert [v.text for v in store.list_versions(KEY)] == [BASE, 'committed']
    draft = tmp_path / 'draft'
    result, seen = drive(peers('snapshot', main, profile, draft), action)
    assert response is not None
    if phase == 'discovered':
        assert response['sqlite_error'] is None  # real active writer, real journal
        assert result['verdict'] == 'refused'
        assert result['reason'] == 'acquire-or-io' and result['winerror'] == 32
    else:
        if phase != 'before_epoch':
            assert response['sqlite_error'] == sqlite3.SQLITE_READONLY
        if result['verdict'] == 'accepted-research-cut':
            assert_accepted(result, draft, expected, oracle, main, profile)
        else:
            assert result['reason'] == 'epoch-invalid'  # conservative notification refusal
    actor.stop()  # rolls back its OWN active transaction after the snapshot refused
    assert bundle(main) == expected
    with session_gate(profile_dir=profile, timeout=0):
        pass


@pytest.mark.parametrize('phase', ['discovered', 'copying', 'sealed_C'])
def test_existing_genuine_journal_is_frozen_or_epoch_rejected(fixture, tmp_path, peers, phase):
    main, profile, material, oracle = fixture
    crash_sqlite(main)
    expected = bundle(main)
    actor = peers('actor', main, material)
    assert actor.read()['phase'] == 'ready'
    response = None
    def action(value):
        nonlocal response
        if value['phase'] == phase:
            response = actor.command('rewrite-journal')
    draft = tmp_path / 'draft'
    result, seen = drive(peers('snapshot', main, profile, draft), action)
    assert response is not None
    if phase == 'discovered':
        assert response['blocked'] is False
        assert result['verdict'] == 'refused' and result['reason'] == 'epoch-invalid'
        assert material.read_bytes() != expected[source_journal_name(main)]
        expected[source_journal_name(main)] = material.read_bytes()
    else:
        assert response['blocked'] is True and response['winerror'] == 32
        if result['verdict'] == 'accepted-research-cut':
            assert_accepted(result, draft, expected, oracle, main, profile)
        else:
            assert result['reason'] == 'epoch-invalid'
    actor.stop()
    assert bundle(main) == expected  # any modification is solely the explicit synthetic actor


def test_namespace_ABA_does_not_restore_a_broken_epoch(fixture, tmp_path, peers):
    main, profile, material, oracle = fixture
    before = bundle(main)
    actor = peers('actor', main, material)
    assert actor.read()['phase'] == 'ready'
    def action(value):
        if value['phase'] == 'discovered':
            assert actor.command('install-remove')['done'] == 'install-remove'
            assert bundle(main) == before  # presence and ALL current bytes restored
    result, seen = drive(peers('snapshot', main, profile, tmp_path / 'draft'), action)
    assert result['verdict'] == 'refused' and result['reason'] == 'epoch-invalid'
    assert 'sealed_C' not in seen
    assert bundle(main) == before
    actor.stop()


def test_completed_mutation_before_C_is_rejected_without_application_notification_poll(fixture, tmp_path, peers):
    """App-level notification handling is delayed; this is NOT kernel completion delay."""
    main, profile, material, oracle = fixture
    original = bundle(main)
    actor = peers('actor', main, material)
    assert actor.read()['phase'] == 'ready'
    completed_before_poll = False
    def action(value):
        nonlocal completed_before_poll
        if value['phase'] == 'before_C':
            assert value['epoch_before']['pending']
            assert all(value['epoch_before'][field] is None for field in ('original', 'new', 'flags'))
            # Both the write and close completed in the other process. Capture
            # remains blocked in its pipe barrier, with no status() call yet.
            assert actor.command('install-journal')['done'] == 'install-journal'
            assert Path(str(main) + '-journal').read_bytes() == material.read_bytes()
            completed_before_poll = True
    draft = tmp_path / 'draft'
    result, seen = drive(peers('snapshot', main, profile, draft), action)
    assert completed_before_poll
    assert seen[-1] == 'before_C' and 'sealed_C' not in seen
    assert result['verdict'] == 'refused' and result['reason'] == 'epoch-invalid'
    assert result['epoch']['complete'] and result['epoch']['event'] == 0
    assert not result['epoch']['pending']
    assert result['epoch']['original'] == 1 and result['epoch']['new'] == 0
    assert result['epoch']['flags'] & 1 == 0  # R break has no ACK gate
    assert {p.name: p.read_bytes() for p in draft.iterdir()} == original
    assert main.read_bytes() == original[main.name]
    actor.stop()

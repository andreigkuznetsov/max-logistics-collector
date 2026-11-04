"""P3 prerequisite research: reproduce limitations, NOT successful capture tests."""

import concurrent.futures
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from max_logistics_collector import access
from max_logistics_collector.access import freeze_files, session_gate
from max_logistics_collector.managed import bootstrap_store
from max_logistics_collector.storage import open_store

pytestmark = pytest.mark.skipif(os.name != 'nt', reason='Real Windows namespace probes')
HELPER = Path(__file__).parent / 'helpers' / 'capture_namespace_probe.py'


class Probe:
    def __init__(self, process):
        self.process = process

    def receive(self):
        pool = concurrent.futures.ThreadPoolExecutor(1)
        try:
            line = pool.submit(self.process.stdout.readline).result(timeout=10)
            if not line:
                raise AssertionError('Probe exited before expected signal')
            return json.loads(line)
        except BaseException:
            if self.process.poll() is None:
                self.process.kill()
            self.process.wait(timeout=5)
            raise
        finally:
            pool.shutdown(wait=True)

    def send(self, command):
        self.process.stdin.write(command + '\n')
        self.process.stdin.flush()
        return self.receive()

    def stop(self):
        self.process.stdin.write('stop\n')
        self.process.stdin.flush()
        assert self.process.wait(timeout=7) == 0


@pytest.fixture
def probes():
    processes = []

    def start(mode, path):
        process = subprocess.Popen([sys.executable, '-u', str(HELPER), mode, str(path)],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True)
        processes.append(process)
        probe = Probe(process)
        ready = probe.receive()
        assert ready['ready'] is True
        return probe

    yield start
    for process in processes:
        if process.poll() is None:
            process.kill()
        process.communicate(timeout=5)


@pytest.fixture
def source(tmp_path):
    directory = tmp_path / 'synthetic-source'
    directory.mkdir()
    path = directory / 'synthetic.db'
    with open_store(path, create=True):
        pass
    profile = tmp_path / 'synthetic-profile'
    bootstrap_store(path, profile_dir=profile)
    return path, profile


@pytest.mark.parametrize('guard_kind', ['share', 'R', 'RH'])
def test_directory_guards_do_not_reserve_absent_sidecar(source, probes, guard_kind):
    main, profile = source
    before = main.read_bytes()
    actor = probes('actor', main)
    with session_gate(mode='maintenance', profile_dir=profile):
        guard = probes(guard_kind, main)
        created = actor.send('create')  # completes WHILE guard is still held
        assert created['done'] == 'create'
        evidence = guard.send('inspect')
        if guard_kind != 'share':
            assert evidence['event_signalled'] and evidence['completed']
            if guard_kind == 'R':
                assert not evidence['ack_required']
        changed = actor.send('change')
        assert changed['done'] == 'change'
        assert Path(str(main) + '-journal').read_bytes().startswith(b'CHANGED')
        assert main.read_bytes() == before
        print(json.dumps({'research': 'not-a-namespace-barrier', **evidence}, sort_keys=True))
        guard.stop()
    actor.stop()
    # The actor changed only its synthetic sidecar; no source SQLite open/recovery.
    assert main.read_bytes() == before
    assert not list(profile.rglob('CAPTURED*'))
    with main.open('r+b'):
        pass


@pytest.mark.parametrize('rechecks', [1, 3])
def test_repeated_presence_checks_can_report_a_set_that_never_existed(source, probes, monkeypatch, rechecks):
    main, profile = source
    before = main.read_bytes()
    actor = probes('actor', main)
    history = []

    def swap(command):
        state = actor.send(command)
        assert state['wal'] or state['shm']
        history.append((state['wal'], state['shm']))

    swap('wal_absent')  # SHM exists before source freeze starts
    real_open = access._open
    wal, shm = (Path(str(main) + suffix) for suffix in ('-wal', '-shm'))

    def observed_open(api, path, desired, sharing, disposition):
        try:
            return real_open(api, path, desired, sharing, disposition)
        except OSError as error:
            if Path(path) == wal and error.winerror == 2:
                # Observe REAL file-not-found; change names before the next lookup.
                swap('shm_absent')
            raise

    with session_gate(mode='maintenance', profile_dir=profile):
        with monkeypatch.context() as patch:
            patch.setattr(access, '_open', observed_open)
            with freeze_files(main) as frozen:
                assert wal in frozen.absent and shm in frozen.absent
                # This map NEVER existed as a simultaneous source state.
                assert wal.exists() and not shm.exists()
                exists = Path.exists

                def observed_exists(path):
                    result = exists(path)
                    if path == wal and not result:
                        swap('shm_absent')
                    return result

                for _ in range(rechecks):
                    swap('wal_absent')
                    with monkeypatch.context() as check_patch:
                        check_patch.setattr(Path, 'exists', observed_exists)
                        claimed_absence = not any(Path(str(main) + suffix).exists()
                                                  for suffix in ('-journal', '-wal', '-shm'))
                    assert claimed_absence  # counterexample, NOT a capture success
                    assert exists(wal) and not exists(shm)
        assert main.read_bytes() == before
        assert all(w or s for w, s in history)
    actor.stop()
    assert not (profile / 'recovery').exists()

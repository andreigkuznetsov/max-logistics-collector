"""E1 synthetic Store integration; no MAX, browser login or user database."""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from max_logistics_collector import experiment as e1
from max_logistics_collector.access import AccessBusyError, session_gate
from max_logistics_collector.managed import ManagedCleanupError, managed_open
from max_logistics_collector.storage import (
    AvailabilityReading, MessageKey, MessageObservation, RequestedPeriod, RunScope, RunNotFoundError,
    StorageError, TextReading,
)
from max_logistics_collector.storage.sqlite import Store

pytestmark = pytest.mark.skipif(os.name != 'nt', reason='E1 requires Windows managed opening')
T = datetime(2030, 1, 1, tzinfo=UTC)
SCOPE = RunScope('max', 'max_link', 'SyntheticChat')
PERIOD = RequestedPeriod(T, T + timedelta(days=1))
KEY = MessageKey('max', 'max_link', 'SyntheticChat', 'MessageA')


def observation(text='Пример\n Юникод 🧪 ', key=KEY, state='complete'):
    return MessageObservation(key, datetime.now(UTC), TextReading(state, text))


class Adapter:
    def __init__(self, passes, callback=None):
        self.passes, self.callback = passes, callback
        self.keys, self.called = set(), []

    def preflight(self):
        pass

    def read_pass(self, number):
        self.called.append(number)
        if self.callback:
            self.callback(number)
        for value in self.passes[number - 1]:
            if isinstance(value, Exception):
                raise value
            result = value() if callable(value) else value
            self.keys.add(result.key)
            yield result


@pytest.fixture
def ready(tmp_path):
    profile = tmp_path / 'e1-control'
    database = tmp_path / 'store.sqlite3'
    return e1.prepare(database, profile), profile, database


def factory(adapter):
    @contextmanager
    def value():
        yield adapter
    return value


def child_gate(profile):
    code = '''
import sys
from max_logistics_collector.access import session_gate, AccessBusyError
print('ready',flush=True)
try:
 with session_gate(profile_dir=sys.argv[1], timeout=0): print('acquired',flush=True)
except AccessBusyError: print('busy',flush=True)
'''
    process = subprocess.Popen([sys.executable, '-c', code, str(profile)], stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True)
    try:
        out, err = process.communicate(timeout=10)
        assert process.returncode == 0, err
        assert out.splitlines()[0] == 'ready'
        return out.splitlines()[1]
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate(timeout=5)


def test_two_passes_no_change_and_reopen(ready):
    sid, profile, database = ready
    adapter = Adapter([[observation], [observation]])
    result = e1.run_experiment(sid, profile, factory(adapter), SCOPE, PERIOD)
    assert result.first_count == result.second_count == result.common_count == 1
    assert result.second_results == {'no_change': 1}
    with managed_open(sid, profile_dir=profile) as store:
        assert len(store.list_versions(KEY)) == 1
        assert [store.get_run(r).coverage_status for r in result.run_ids] == ['unknown', 'unknown']
        assert [store.get_run(r).status for r in result.run_ids] == ['succeeded', 'succeeded']
        first, second = [store.list_run_observations(r)[0] for r in result.run_ids]
        assert first.id != second.id
        assert first.effective_revision == second.effective_revision == 1
        assert store.get_message(KEY).current_version.text == 'Пример\n Юникод 🧪 '
    with pytest.raises(FileExistsError):
        e1.run_experiment(sid, profile, factory(adapter), SCOPE, PERIOD)
    assert adapter.called == [1, 2]


def test_real_competitor_busy_both_passes_then_released(ready):
    sid, profile, _ = ready
    def check(number):
        assert child_gate(profile) == 'busy'
    result = e1.run_experiment(sid, profile, factory(Adapter([[observation], [observation]], check)), SCOPE, PERIOD)
    assert result.common_count == 1
    assert child_gate(profile) == 'acquired'


def test_changed_and_new_source_are_counted_separately(ready):
    sid, profile, _ = ready
    other = MessageKey('max', 'max_link', 'SyntheticChat', 'messagea')
    adapter = Adapter([[observation], [lambda: observation('changed'), lambda: observation('new', other)]])
    result = e1.run_experiment(sid, profile, factory(adapter), SCOPE, PERIOD)
    assert result.second_results == {'updated': 1, 'inserted': 1}
    with managed_open(sid, profile_dir=profile) as store:
        assert [v.text for v in store.list_versions(KEY)] == ['Пример\n Юникод 🧪 ', 'changed']
        assert store.list_run_observations(result.run_ids[0])[0].effective_revision == 1
        assert store.list_run_observations(result.run_ids[1])[0].effective_revision == 2
        assert store.get_message(other).id != store.get_message(KEY).id


def test_partial_does_not_erase_or_claim_complete(ready):
    sid, profile, _ = ready
    adapter = Adapter([[lambda: observation('full')], [lambda: observation('f', state='partial')]])
    result = e1.run_experiment(sid, profile, factory(adapter), SCOPE, PERIOD)
    assert result.second_results == {'no_change': 1}
    with managed_open(sid, profile_dir=profile) as store:
        assert store.get_message(KEY).current_version.text == 'full'
        assert store.get_run(result.run_ids[1]).coverage_status == 'unknown'


@pytest.mark.parametrize('failed_text,recovered_text', [('failed reading', ''), ('', 'recovered')])
def test_two_passes_preserve_extraction_error_then_accept_success(ready, failed_text, recovered_text):
    """Main #34 must hold through E1's managed passes and public reopen checks."""
    sid, profile, _ = ready
    failed = MessageObservation(
        KEY, datetime.now(UTC), TextReading('complete', failed_text),
        availability=AvailabilityReading('present', 'extraction_error'),
    )
    adapter = Adapter([[failed], [lambda: observation(recovered_text)]])
    result = e1.run_experiment(sid, profile, factory(adapter), SCOPE, PERIOD)
    assert result.second_results == {'updated': 1}
    with managed_open(sid, profile_dir=profile) as store:
        assert [v.text for v in store.list_versions(KEY)] == [None, recovered_text]
        first, second = [store.list_run_observations(run)[0] for run in result.run_ids]
        assert first.payload == json.loads(failed.payload())
        assert first.effective_revision == 1
        assert second.effective_revision == 2
        assert store.get_message(KEY).current_version.text == recovered_text
        assert [store.get_run(run).coverage_status for run in result.run_ids] == ['unknown', 'unknown']


@pytest.mark.parametrize('pass_number', [1, 2])
def test_storage_failure_after_commit_stops_no_recovery(ready, monkeypatch, pass_number):
    sid, profile, _ = ready
    original = Store.observe
    count = 0
    def fail(store, *args):
        nonlocal count
        count += 1
        result = original(store, *args)
        if count == pass_number:
            raise StorageError('SECRET-after-commit')
        return result
    monkeypatch.setattr(Store, 'observe', fail)
    adapter = Adapter([[observation], [observation]])
    with pytest.raises(StorageError):
        e1.run_experiment(sid, profile, factory(adapter), SCOPE, PERIOD)
    assert adapter.called == list(range(1, pass_number + 1))
    with managed_open(sid, profile_dir=profile) as store:
        assert store.get_message(KEY) is not None
        assert store.get_run(pass_number).status == 'running'
        with pytest.raises(RunNotFoundError):
            store.get_run(pass_number + 1)
    assert child_gate(profile) == 'acquired'


def test_adapter_failure_finishes_unknown_failed_then_stops(ready):
    sid, profile, _ = ready
    adapter = Adapter([[observation, RuntimeError('sensitive')], [observation]])
    with pytest.raises(RuntimeError):
        e1.run_experiment(sid, profile, factory(adapter), SCOPE, PERIOD)
    with managed_open(sid, profile_dir=profile) as store:
        assert store.get_run(1).status == 'failed'
        assert store.get_run(1).coverage_status == 'unknown'
        with pytest.raises(RunNotFoundError):
            store.get_run(2)
    assert adapter.called == [1]


def test_cleanup_failure_does_not_return_success_or_live_view(ready, monkeypatch):
    sid, profile, _ = ready
    views = []
    original_collect = e1.collect_two_passes
    def capture(store, *args):
        views.append(store)
        return original_collect(store, *args)
    monkeypatch.setattr(e1, 'collect_two_passes', capture)
    original = Store.close
    def fail(store):
        assert child_gate(profile) == 'busy'
        raise RuntimeError('injected before close')
    monkeypatch.setattr(Store, 'close', fail)
    with pytest.raises(ManagedCleanupError):
        e1.run_experiment(sid, profile, factory(Adapter([[observation], [observation]])), SCOPE, PERIOD)
    with pytest.raises(StorageError):
        views[0].get_run(1)
    monkeypatch.setattr(Store, 'close', original)
    assert child_gate(profile) == 'acquired'
    with managed_open(sid, profile_dir=profile) as store:
        assert store.get_run(2).status == 'succeeded'


def test_setup_never_overwrites_or_adopts_existing_profile(ready):
    sid, profile, database = ready
    before = database.read_bytes()
    with pytest.raises(e1.ExperimentError):
        e1.prepare(database, profile)
    assert database.read_bytes() == before
    assert e1.browser_path(profile) == profile.resolve() / 'browser-profile-e1'


@pytest.mark.parametrize('secret', ['PRIVATE-MESSAGE', 'cookie=SECRET', 'https://max.ru/SECRET', 'Автор-SECRET'])
def test_diagnostics_do_not_stringify_sensitive_exceptions(capsys, monkeypatch, secret):
    def fail(*args, **kwargs):
        raise RuntimeError(secret)
    monkeypatch.setattr(e1, 'prepare', fail)
    assert e1.main(['prepare', '--database', 'unused', '--profile', 'unused']) == 1
    captured = capsys.readouterr()
    assert secret not in captured.out + captured.err
    assert json.loads(captured.err) == {'code': 'e1_stopped_preserve_files'}


def test_parser_error_does_not_echo_sensitive_value(capsys):
    with pytest.raises(SystemExit) as caught:
        e1.main(['PRIVATE-TOKEN'])
    assert caught.value.code == 2
    assert 'PRIVATE-TOKEN' not in capsys.readouterr().err


@pytest.mark.parametrize('operation', ['start_run', 'finish_run'])
def test_lost_write_response_never_starts_next_pass(ready, monkeypatch, operation):
    sid, profile, _ = ready
    original = getattr(Store, operation)
    def lost(store, *args, **kwargs):
        original(store, *args, **kwargs)
        raise StorageError('response lost')
    monkeypatch.setattr(Store, operation, lost)
    adapter = Adapter([[observation], [observation]])
    with pytest.raises(StorageError):
        e1.run_experiment(sid, profile, factory(adapter), SCOPE, PERIOD)
    assert adapter.called == ([] if operation == 'start_run' else [1])
    with managed_open(sid, profile_dir=profile) as store:
        assert store.get_run(1).status == ('running' if operation == 'start_run' else 'succeeded')
        with pytest.raises(RunNotFoundError):
            store.get_run(2)


def test_body_and_unconfirmed_close_keep_gate_until_explicit_retry(ready, monkeypatch):
    import max_logistics_collector.managed as managed
    sid, profile, _ = ready
    close, final = Store.close, managed._final_close
    def fail(*args):
        raise RuntimeError('injected close failure')
    monkeypatch.setattr(Store, 'close', fail)
    monkeypatch.setattr(managed, '_final_close', fail)
    try:
        with pytest.raises(BaseExceptionGroup) as caught:
            e1.run_experiment(sid, profile,
                factory(Adapter([[observation, RuntimeError('original source failure')], [observation]])), SCOPE, PERIOD)
        assert any(isinstance(e, RuntimeError) and str(e) == 'original source failure' for e in caught.value.exceptions)
        pending = managed.pending_managed_closes()
        assert len(pending) == 1
        assert child_gate(profile) == 'busy'
    finally:
        monkeypatch.setattr(Store, 'close', close)
        monkeypatch.setattr(managed, '_final_close', final)
        for owner in managed.pending_managed_closes():
            owner.retry_close()
    assert child_gate(profile) == 'acquired'
    with managed_open(sid, profile_dir=profile) as store:
        assert store.get_run(1).status == 'failed'


def test_separate_sibling_browser_directory(tmp_path):
    browser=tmp_path/'browser-profile'
    profile=tmp_path/'managed-profile'
    sid=e1.prepare(tmp_path/'store'/'test.sqlite3', profile, browser_profile=browser)
    assert e1.browser_path(profile)==browser
    assert browser.is_dir()
    with managed_open(sid,profile_dir=profile):
        pass


def test_wrong_chat_preflight_creates_no_run(ready):
    sid,profile,_=ready
    adapter=Adapter([[observation],[observation]])
    def reject():
        raise e1.ExperimentError('wrong chat')
    adapter.preflight=reject
    with pytest.raises(e1.ExperimentError):
        e1.run_experiment(sid,profile,factory(adapter),SCOPE,PERIOD)
    with managed_open(sid,profile_dir=profile) as store:
        with pytest.raises(RunNotFoundError): store.get_run(1)
    assert adapter.called==[]
    assert not (profile/'e1-attempt.json').exists()


def test_experimental_help_is_utf8_even_with_legacy_powershell_encoding(tmp_path):
    result = subprocess.run([sys.executable,'-m','max_logistics_collector.experiment','--help'],
        cwd=tmp_path,env=os.environ|{'PYTHONIOENCODING':'cp1251'},capture_output=True,timeout=10)
    assert result.returncode==0
    assert 'разовый тест Playwright → SQLite' in result.stdout.decode('utf-8')
    assert result.stderr==b''
    assert not list(tmp_path.iterdir())


def test_competing_actual_entrypoint_reports_busy_without_browser_or_data(ready):
    sid,profile,_=ready
    # This really invokes E1, not just its underlying lock primitive. The engine
    # directory is intentionally invalid: acquiring busy must precede browser I/O.
    def check(number):
        result=subprocess.run([sys.executable,'-m','max_logistics_collector.experiment','login',
            '--storage-id',sid,'--profile',str(profile),'--browsers',str(profile),
            '--chat-url','https://max.ru/c/SyntheticChat'],capture_output=True,timeout=10,
            env={k:v for k,v in os.environ.items() if k not in ('DEBUG','PWDEBUG')})
        assert result.returncode==3
        assert result.stdout==b''
        assert json.loads(result.stderr.decode('utf-8'))=={'code':'e1_busy'}
    e1.run_experiment(sid,profile,factory(Adapter([[observation],[observation]],check)),SCOPE,PERIOD)


def test_busy_diagnostic_never_prints_exception_message(capsys,monkeypatch):
    def busy(*args,**kwargs): raise AccessBusyError('PRIVATE-BUSY-VALUE')
    monkeypatch.setattr(e1,'prepare',busy)
    assert e1.main(['prepare','--database','unused','--profile','unused'])==3
    out=capsys.readouterr()
    assert out.out=='' and json.loads(out.err)=={'code':'e1_busy'}


def test_prepare_rejects_database_appearing_after_initial_check(tmp_path, monkeypatch):
    database = tmp_path/'store'/'foreign.sqlite3'
    profile = tmp_path/'profile'
    mkdir = Path.mkdir
    state = {}
    def race(path, *args, **kwargs):
        result = mkdir(path, *args, **kwargs)
        if path == database.parent and not state:
            state['created'] = True
            # Real supported SQLite file appears at the exact race boundary.
            with e1.open_store(database, create=True) as foreign:
                foreign.start_run(RunScope('max','max_link','ForeignChat'),'browser')
            state['bytes'] = database.read_bytes()
        return result
    monkeypatch.setattr(Path, 'mkdir', race)
    with pytest.raises(FileExistsError):
        e1.prepare(database, profile)
    assert database.read_bytes() == state['bytes']
    assert not (profile/'store.json').exists()
    assert not (profile/'e1-profile.json').exists()


def test_failed_initialization_releases_exclusive_reservation(tmp_path,monkeypatch):
    database=tmp_path/'store'/'new.sqlite3'
    profile=tmp_path/'profile'
    def fail(*args,**kwargs):
        raise StorageError('synthetic initialization failure')
    monkeypatch.setattr(e1,'open_store',fail)
    with pytest.raises(StorageError): e1.prepare(database,profile)
    assert database.read_bytes()==b''  # Incomplete new file preserved, never adopted.
    renamed=database.with_name('preserved.sqlite3')
    database.rename(renamed)  # Windows rejects this if our reservation is leaked.
    assert renamed.read_bytes()==b''
    assert child_gate(profile)=='acquired'
    assert not (profile/'store.json').exists()

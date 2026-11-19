"""Isolated native Windows lifecycle and actual managed DB failures; no MAX profile."""
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
import json
import os
import sqlite3
import subprocess
import sys
import time

import pytest

from max_logistics_collector.background import (AttemptState, launch_period, make_host,
    acquire_instance, startup_command, set_startup)
from max_logistics_collector.message_refresh import execute, Batch
from max_logistics_collector.refresh_state import summarize
from max_logistics_collector.offline_snapshot import read_saved
from max_logistics_collector.desktop_workspace import DesktopSession
from tests.statistics_exclusion_fixture import prepare_workspace
from tests.test_message_refresh import Script, state

NOW = datetime(2026, 11, 19, 0, 34, 56, tzinfo=UTC)


@pytest.fixture
def saved(tmp_path):return prepare_workspace(tmp_path/'autocollect')


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    from max_logistics_collector.application_ui import configure_application
    app = QApplication.instance() or QApplication([])
    configure_application()
    assert app.platformName() == 'windows'
    return app


def wait(app, predicate):
    until = time.monotonic() + 40
    while not predicate() and time.monotonic() < until:
        app.processEvents();time.sleep(.01)
    assert predicate()


@pytest.fixture
def hosts(app):
    created = []
    def create(saved, source):
        baseline = len(read_saved(saved).collection_runs)
    host = hosts(saved, source);created.append(host);return host
    yield create
    for host in created:
        if host.busy:
            host.cancel();wait(app, lambda:not host.busy)
        host.quitting = True
        if host.window is not None:
            host.window.close();host.controller.close()
        host.tray.hide();host.hide();host.deleteLater()
    app.processEvents()


def test_moscow_calendar_window_frozen_at_launch():
    period = launch_period(NOW)
    assert period.requested_from == datetime(2026, 11, 9, 21, tzinfo=UTC)
    assert period.requested_to == NOW
    midnight = datetime(2026, 12, 31, 21, tzinfo=UTC)
    assert launch_period(midnight).requested_from == datetime(2026, 12, 22, 21, tzinfo=UTC)
    assert launch_period(midnight).requested_to == midnight


def test_skipped_launch_preserves_earlier_gap(saved):
    first = launch_period(NOW-timedelta(days=15))
    assert execute(saved, Script([Batch(checked=((first.requested_from, first.requested_to),))]), first).status == 'success'
    next_period = launch_period(NOW)
    assert execute(saved, Script([Batch(checked=((next_period.requested_from, next_period.requested_to),))]), next_period).status == 'success'
    current = state(saved)
    assert current['frontier'] == first.requested_to
    assert next_period.requested_from > first.requested_to
    assert not list(saved.rglob('*.xlsx'))


@pytest.mark.parametrize('failure', [ConnectionError('synthetic network offline'), type('AuthRequired', (Exception,), {})('synthetic auth expired')])
def test_network_and_auth_never_claim_coverage(saved, failure):
    result = execute(saved, Script([failure]), launch_period(NOW))
    assert result.status == 'error' and not result.checked
    assert state(saved)['frontier'] is None
    assert state(saved)['last_attempt'].status == 'failed'
    assert not list(saved.rglob('*.xlsx'))


def test_real_sqlite_exclusive_lock_fails_without_claim(saved):
    with sqlite3.connect(saved/'messages.sqlite3', timeout=0) as lock:
        lock.execute('BEGIN EXCLUSIVE')
        result = execute(saved, Script([]), launch_period(NOW))
        assert result.status == 'error' and result.run_id is None and not result.checked
    lock.close()
    assert state(saved)['frontier'] is None


def test_interrupted_journal_is_not_completed(saved):
    journal = AttemptState(saved);journal.save('running', launch_period(NOW))
    reopened = AttemptState(saved)
    assert reopened.value['state'] == 'interrupted'
    journal.path.write_text('{invalid', encoding='utf8')
    assert AttemptState(saved).value['state'] == 'unknown'


def test_native_background_hide_open_once_and_cancel(app, saved, hosts):
    from threading import Event
    entered = Event()
    class Blocking(Script):
        @contextmanager
        def open(self, period, cancel, progress):
            def batches():
                entered.set()
                while not cancel.wait(.01):pass
                from max_logistics_collector.message_refresh import RefreshCancelled
                raise RefreshCancelled()
                yield
            yield batches()
    baseline = len(read_saved(saved).collection_runs)
    host = hosts(saved, Blocking([]))
    host.auto_start(NOW)
    wait(app, entered.is_set)
    assert host.busy and not host.isVisible()
    assert host.tray.isVisible()
    host.open_window();assert host.window is None
    host.close();assert not host.isVisible() and host.busy
    host.auto_start(NOW);assert host.period.requested_to == NOW
    host.cancel();wait(app, lambda:not host.busy)
    assert host.journal.value['state'] == 'cancelled'
    host.open_window();assert host.window is not None
    host.window.close();assert not host.window.isVisible()
    host.open_window();assert host.window.isVisible() and not host.window.refresh_busy
    assert len(host.window.refresh_runs()) == baseline + 1


def test_background_success_and_manual_refresh_share_busy(app, saved, hosts):
    period = launch_period(NOW)
    source = Script([Batch(checked=((period.requested_from, period.requested_to),))])
    baseline = len(read_saved(saved).collection_runs)
    host = hosts(saved, source)
    host.auto_start(NOW);wait(app, lambda:not host.busy)
    assert host.journal.value['state'] == 'success'
    host.open_window()
    window = host.window
    window.launch_refresh(lambda cancel, progress:execute(saved, source, period, cancel=cancel, progress=progress))
    assert host.busy and window.refresh_busy and not window.refresh_button.isEnabled()
    window.open_refresh() # guarded before creating a second request
    wait(app, lambda:not host.busy)
    assert len(window.refresh_runs()) == baseline + 2


def test_second_native_process_signals_owner_without_db(app, saved):
    baseline = len(read_saved(saved).collection_runs)
    owner = acquire_instance(saved, show=False)
    assert owner is not None
    lock, server = owner
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]/'src'), PYTHONDONTWRITEBYTECODE='1')
    script = 'from PySide6.QtCore import QCoreApplication; from max_logistics_collector.background import acquire_instance; import sys; app=QCoreApplication([]); assert acquire_instance(sys.argv[1],True) is None'
    process = subprocess.Popen([sys.executable, '-B', '-c', script, str(saved)], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    wait(app, lambda:server.hasPendingConnections())
    socket = server.nextPendingConnection()
    wait(app, lambda:socket.bytesAvailable()>0)
    assert bytes(socket.readAll()) == b'show'
    process.wait(timeout=10)
    assert process.returncode == 0, process.stderr.read().decode()
    socket.close();server.close();lock.unlock()
    assert len(read_saved(saved).collection_runs) == baseline


def test_windows_startup_command_quotes_and_explicit_registry_only(saved):
    command = startup_command(saved)
    assert 'pythonw.exe' in command and '-I -B' in command
    assert '--autostart' in command and str(saved) in command
    assert 'background_entry.py' in command
    class Registry:
        HKEY_CURRENT_USER = 1;KEY_SET_VALUE = 2;REG_SZ = 3
        def __init__(self):self.values = {}
        def CreateKeyEx(self,*args):return self
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def SetValueEx(self,key,name,unused,kind,value):self.values[name] = value
        def DeleteValue(self,key,name):del self.values[name]
    registry = Registry();set_startup(saved,True,registry=registry)
    assert list(registry.values.values()) == [command]
    set_startup(saved,False,registry=registry);assert not registry.values


@pytest.mark.parametrize('value', [
    {'state':'success','start':'x'},
    {'state':'running','at':NOW.isoformat(),'start':NOW.isoformat()},
    {'state':'success','at':'broken','start':NOW.isoformat(),'end':NOW.isoformat()},
    {'state':'success','at':NOW.isoformat()},
    {'state':'error','at':12},
    {'state':'success','at':NOW.isoformat(),'start':NOW.isoformat(),'end':(NOW-timedelta(days=1)).isoformat()},
])
def test_corrupt_journal_still_starts_native_host(app, tmp_path, hosts, value):
    # Minimal synthetic status directory; no DB/profile needed to show an error.
    (tmp_path/'autocollect-state.json').write_text(json.dumps(value), encoding='utf8')
    host = hosts(tmp_path, Script([]))
    assert host.journal.value == {'state':'unknown'}
    assert host.tray.isVisible()
    host.show_status();assert host.isVisible()


def test_backup_maintenance_never_becomes_collection_success(app, saved, hosts):
    from max_logistics_collector.message_refresh import retry_backup
    host = hosts(saved, Script([]))
    host.period = launch_period(NOW);host.journal.save('error', host.period)
    before = dict(host.journal.value)
    host.open_window();window = host.window
    window.launch_refresh(lambda cancel,progress:retry_backup(saved,cancel=cancel,progress=progress),collection=False)
    assert host.busy and not host.busy_collection
    assert host.journal.value == before
    wait(app, lambda:not host.busy)
    assert window.last_refresh_result.status == 'success'
    assert host.journal.value == before
    assert 'Покрытие сообщений не повышалось' in host.maintenance_notice

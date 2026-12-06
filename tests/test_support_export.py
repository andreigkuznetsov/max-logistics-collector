"""Synthetic acceptance of safe ZIP, native refresh outcomes and owned retention."""
from dataclasses import replace
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import pytest
from max_logistics_collector import support_export as support
from max_logistics_collector.message_refresh import execute, Batch, RefreshResult
from tests.test_message_refresh import Script, P, obs
from max_logistics_collector.refresh_state import ZONE
from tests.statistics_exclusion_fixture import prepare_workspace


def unpack(data, target):
    with ZipFile(BytesIO(data)) as z:
        assert z.testzip() is None
        assert set(z.namelist()) == {'metadata.json', 'operations.jsonl', 'README.txt'}
        z.extractall(target)
    meta = json.loads((target/'metadata.json').read_text())
    rows = [json.loads(line) for line in (target/'operations.jsonl').read_text().splitlines()]
    assert (target/'README.txt').read_text()
    return meta, rows


def assert_exported_diagnostic_errors(tmp_path, primary, secondary):
    workspace = prepare_workspace(tmp_path/'saved')
    result = execute(workspace, Script([primary]), P)
    assert result.status == 'error' and result.technical_journal_saved and not result.checked
    destination = tmp_path/'operation.zip'
    subprocess.run([sys.executable, '-B', '-c',
        'from max_logistics_collector.support_export import save; import sys; save(sys.argv[1], sys.argv[2])',
        str(workspace), str(destination)], check=True)
    _, rows = unpack(destination.read_bytes(), tmp_path/'unpacked')
    row, = rows
    assert row['status'] == 'error' and row['checked_intervals'] == 0
    error = row['exception']
    assert error['type'] == type(primary).__name__
    assert error['frames'] and any(frame['module'] == 'message_refresh' for frame in error['frames'])
    nested, = error['secondary_diagnostic_errors']
    assert nested['type'] == type(secondary).__name__ and nested['frames']
    with ZipFile(destination) as archive:
        payloads = [archive.read(name).decode('utf-8') for name in archive.namelist()]
    for payload in payloads:
        assert 'PRIVATE_DIAGNOSTIC_CANARY' not in payload
        for path in (str(workspace), workspace.as_posix()):
            assert path not in payload
            assert json.dumps(path)[1:-1] not in payload


@pytest.mark.parametrize('case,events,status', [
    ('success', [Batch((obs(),), ((P.requested_from, P.requested_to),))], 'success'),
    ('partial', [Batch((obs(),))], 'incomplete'),
    ('error', [RuntimeError('PRIVATE_MESSAGE https://example.invalid/?token=SECRET C:/Users/PRIVATE_USER')], 'error'),
])
def test_real_collection_export_after_restart(tmp_path, case, events, status):
    workspace = prepare_workspace(tmp_path/'saved')
    result = execute(workspace, Script(events), P)
    assert result.status == status and result.technical_journal_saved
    # Deliberate canaries: none are material for ordinary export.
    for name in ('messages-copy.sqlite3','conversation.txt','photo.png','DOM.html','cookies.json','token.txt'):
        (workspace/name).write_text('PRIVATE_MESSAGE SECRET C:/Users/PRIVATE_USER/chat')
    (workspace/'browser-profile').mkdir()
    (workspace/'browser-profile'/'Cookies').write_text('SECRET')
    dest=tmp_path/(case+'.zip')
    subprocess.run([sys.executable,'-c',
        'from max_logistics_collector.support_export import save; import sys; save(sys.argv[1],sys.argv[2])',
        str(workspace),str(dest)],check=True)
    meta,rows=unpack(dest.read_bytes(),tmp_path/'unpacked')
    assert len(rows)==1 and rows[0]['status']==status
    assert rows[0]['checked_intervals']==(1 if case=='success' else 0)
    row = rows[0]
    assert row['requested_timezone'] == 'Europe/Moscow'
    assert row['requested_period'] == [a.astimezone(ZONE).isoformat()
        for a in (P.requested_from, P.requested_to)]
    assert row['confirmed_bounds'] == ([row['requested_period']] if case == 'success' else [])
    assert row['stop_stage'] == {'success':'completed','partial':'verify_coverage','error':'read'}[case]
    assert row['stop_reason'] == {'success':None,'partial':'coverage_not_confirmed','error':'operation_exception'}[case]
    assert row['attempts_unavailable'] == 'no_supervisor_attempt_reached'
    if case == 'error':
        assert row['exception']['type'] == 'RuntimeError'
        assert any(frame['module'] == 'message_refresh' for frame in row['exception']['frames'])
    assert meta['data_directory']=='<DATA>'
    all_text=''.join(p.read_text() for p in (tmp_path/'unpacked').iterdir())
    assert not any(secret in all_text for secret in ('PRIVATE_MESSAGE','SECRET','PRIVATE_USER',str(workspace)))


def test_rotation_is_bounded_owned_and_preserves_other_material(tmp_path,monkeypatch):
    from max_logistics_collector.private_files import private_directory
    workspace=tmp_path/'saved';private_directory(workspace)
    # Version 3 adds explicit counter units: one valid record needs >1 KiB.
    monkeypatch.setattr(support,'SLOTS',2);monkeypatch.setattr(support,'SLOT_BYTES',2048)
    keep={workspace/'messages.sqlite3':b'DB',workspace/'backup.sqlite3':b'BACKUP',workspace/'export.zip':b'EXPORT'}
    for p,b in keep.items():p.write_bytes(b)
    result=RefreshResult('success',P)
    support.append(workspace,result)
    foreign=workspace/support.DIRECTORY/'unrelated.txt';foreign.write_bytes(b'KEEP');keep[foreign]=b'KEEP'
    for i in range(40):support.append(workspace,replace(result,messages_read=i))
    root=workspace/support.DIRECTORY
    assert len(list(root.glob('slot-*.jsonl')))==2
    assert all(p.stat().st_size<=2048 for p in root.glob('slot-*.jsonl'))
    assert all(p.read_bytes()==b for p,b in keep.items())
    _,rows=unpack(support.export_bytes(workspace),tmp_path/'unpacked')
    assert rows[-1]['messages_read']==39 and len(rows)<40


def test_missing_corrupt_and_injected_material_never_exports_raw_bytes(tmp_path):
    from max_logistics_collector.private_files import private_directory
    workspace=tmp_path/'saved';private_directory(workspace)
    meta,rows=unpack(support.export_bytes(workspace),tmp_path/'empty')
    assert not rows and meta['warning']
    support.append(workspace,RefreshResult('error',P))
    p=workspace/support.DIRECTORY/'slot-0.jsonl'
    lines=p.read_text().splitlines();row=json.loads(lines[1]);row['text']='SECRET';row['stop_reason']='SECRET'
    p.write_text(lines[0]+'\n'+json.dumps(row)+'\n')
    _,rows=unpack(support.export_bytes(workspace),tmp_path/'filtered')
    assert 'text' not in rows[0] and rows[0]['stop_reason'] is None
    p.write_text('SECRET invalid diagnostic material')
    meta,rows=unpack(support.export_bytes(workspace),tmp_path/'corrupt')
    assert not rows and meta['unavailable_slots']==['slot-0']
    with pytest.raises((ValueError,KeyError,TypeError)):
        support.append(workspace,RefreshResult('success',P))
    assert p.read_text()=='SECRET invalid diagnostic material'


def test_unknown_owner_and_hardlink_are_never_overwritten(tmp_path):
    from max_logistics_collector.private_files import private_directory
    w=tmp_path/'saved';private_directory(w);private_directory(w/support.DIRECTORY)
    other=w/support.DIRECTORY/'slot-0.jsonl';other.write_text('USER FILE')
    with pytest.raises((OSError,ValueError)):support.append(w,RefreshResult('success',P))
    assert other.read_text()=='USER FILE'
    w2=tmp_path/'owned';private_directory(w2);support.append(w2,RefreshResult('error',P))
    slot=w2/support.DIRECTORY/'slot-0.jsonl';alias=tmp_path/'alias';os.link(slot,alias);before=alias.read_bytes()
    with pytest.raises(ValueError):support.append(w2,RefreshResult('success',P))
    assert alias.read_bytes()==before


def test_existing_destination_and_unavailable_folder_are_safe(tmp_path):
    from max_logistics_collector.private_files import private_directory
    w=tmp_path/'saved';private_directory(w)
    old=tmp_path/'existing.zip';old.write_bytes(b'EXISTING')
    with pytest.raises(FileExistsError):support.save(w,old)
    assert old.read_bytes()==b'EXISTING'
    with pytest.raises(OSError):support.save(w,tmp_path/'missing'/'export.zip')


def test_gui_cancel_and_write_failure(tmp_path,monkeypatch):
    from PySide6.QtWidgets import QApplication,QWidget,QFileDialog,QMessageBox
    from max_logistics_collector.support_dialog import export_support
    app=QApplication.instance() or QApplication([])
    parent=QWidget();calls=[]
    monkeypatch.setattr(QMessageBox,'warning',lambda *a:calls.append('warning'))
    monkeypatch.setattr(QMessageBox,'information',lambda *a:calls.append('information'))
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a:('',''))
    export_support(parent,tmp_path)
    assert not calls
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a:(str(tmp_path/'missing'/'file.zip'),''))
    export_support(parent,tmp_path)
    assert calls==['warning']
    parent.close()


def test_hung_worker_is_reaped_and_exportable(tmp_path):
    from tests.test_refresh_process import source,fault,attempts
    from tests.test_grouped_refresh_author import PERIOD
    from max_logistics_collector.synthetic_demo import prepare_workspace as prepare
    s=source(tmp_path,fault('before'));w=prepare(tmp_path/'data')
    result=execute(w,s,PERIOD)
    assert result.status=='incomplete' and not result.checked and result.technical_journal_saved
    assert all(json.loads(p.read_text())['worker_reaped'] for p in attempts(s))
    _,rows=unpack(support.export_bytes(w),tmp_path/'unpacked')
    row = rows[-1]
    assert row['status'] == 'incomplete'
    assert row['stop_stage'] == 'period_reading'
    assert row['stop_reason'] == 'browser_call_stalled'
    assert row['confirmed_bounds'] == []
    assert row['attempt_count'] == 4
    assert [a['recovery_scheduled'] for a in row['attempts']] == [True, True, True, False]
    assert all(a['worker_reaped'] and a['checkpoint_before']==a['checkpoint_after']
               and a['committed_observations']==0 for a in row['attempts'])
    assert all(a['exception']['type_unavailable']=='worker_no_exception_packet' for a in row['attempts'])


def test_busy_journal_fails_without_wait_and_reports_unavailable(tmp_path):
    from max_logistics_collector.private_files import private_directory
    w=tmp_path/'saved';private_directory(w);support.append(w,RefreshResult('error',P))
    with support._guard(w/support.DIRECTORY):
        with pytest.raises(OSError):support.append(w,RefreshResult('success',P))
        meta,rows=unpack(support.export_bytes(w),tmp_path/'busy')
        assert not rows and meta['unavailable_slots']==['journal_unavailable']
    _,rows=unpack(support.export_bytes(w),tmp_path/'released')
    assert len(rows)==1


def test_journal_failure_does_not_change_committed_collection(tmp_path,monkeypatch):
    w=prepare_workspace(tmp_path/'saved')
    def fail(*args, **kwargs):raise OSError('SECRET')
    monkeypatch.setattr(support,'append_bounded',fail)
    result=execute(w,Script([Batch(checked=((P.requested_from,P.requested_to),))]),P)
    assert result.status=='success' and result.checked and result.technical_journal_saved is False
    from tests.test_message_refresh import state
    assert state(w)['frontier']==P.requested_to


def test_journal_timeout_and_writer_error_preserve_observations(tmp_path, monkeypatch):
    from max_logistics_collector.desktop_workspace import DesktopSession
    from max_logistics_collector.refresh_state import receipt
    from max_logistics_collector.refresh_presentation import journal_warning

    workspace = prepare_workspace(tmp_path/'saved')
    support.append(workspace, RefreshResult('error', P))
    checked = ((P.requested_from, P.requested_to),)
    popen = subprocess.Popen

    def delay_writer(command, *args, **kwargs):
        if len(command) > 4 and '_writer_main(sys.argv[2])' in command[4]:
            command = [*command[:4], 'import time; time.sleep(3); ' + command[4], *command[5:]]
        return popen(command, *args, **kwargs)

    with monkeypatch.context() as context:
        context.setattr(subprocess, 'Popen', delay_writer)
        timed_out = execute(workspace, Script([Batch((obs(),), checked)]), P)
    with support._guard(workspace/support.DIRECTORY):
        failed = execute(workspace, Script([Batch((obs(),), checked)]), P)
        exported_while_locked = support.export_bytes(workspace)

    with DesktopSession(workspace) as session:
        for result, reason, outcome in ((timed_out, 'timeout', 'inserted'), (failed, 'writer_error', 'no_change')):
            assert result.status == 'success' and result.checked == checked
            assert result.technical_journal_saved is False and result.technical_journal_failure == reason
            saved = session.store.get_run(result.run_id)
            assert saved.status == 'succeeded' and receipt(saved)['counts'] == {outcome: 1}
            observation, = session.store.list_run_observations(result.run_id)
            assert observation.result == outcome
    assert 'Истекло время записи' in journal_warning(timed_out)
    assert 'Ошибка процесса записи' in journal_warning(failed)

    with ZipFile(BytesIO(exported_while_locked)) as archive:
        assert archive.read('operations.jsonl') == b''
        first, second = json.loads(archive.read('journal-write-failures.json'))['records']
    assert first['run_id'] == timed_out.run_id and first['reason'] == 'timeout' and first['duration_ms'] >= 1950
    assert second['run_id'] == failed.run_id and second['reason'] == 'writer_error'
    assert second['exit_code'] == 1 and second['errno'] > 0
    assert len(list((workspace/support.WRITE_FAILURES).glob('*.json'))) == 2
    assert all(row.get('run_id') not in (timed_out.run_id, failed.run_id) for row in support.read(workspace)[0])


def test_write_failure_export_survives_refused_journal_and_invalid_fallback(tmp_path, monkeypatch):
    from max_logistics_collector.private_files import private_directory

    workspace = tmp_path/'saved'
    private_directory(workspace)
    support._save_write_failure(workspace, RefreshResult('error', P, run_id=12), 'timeout', 2000, {})
    fallback = workspace/support.WRITE_FAILURES
    (fallback/('9'*20+'-'+'0'*32+'.json')).write_text(json.dumps(
        dict(time='0001-01-01T00:00:00+01:00', reason='writer_error', run_id=13, duration_ms=1)),
        encoding='utf-8')

    real_safe_path = support._safe_path

    def refuse_primary(path):
        if Path(path) == workspace/support.DIRECTORY:
            raise ValueError('journal_link_refused')
        return real_safe_path(path)

    monkeypatch.setattr(support, '_safe_path', refuse_primary)
    with ZipFile(BytesIO(support.export_bytes(workspace))) as archive:
        assert json.loads(archive.read('metadata.json'))['unavailable_slots'] == ['journal_unavailable']
        only, = json.loads(archive.read('journal-write-failures.json'))['records']
        assert (only['run_id'], only['reason']) == (12, 'timeout')


def test_native_about_button_exports_synthetic_workspace(tmp_path,monkeypatch):
    from PySide6.QtWidgets import QApplication,QDialog,QFileDialog,QMessageBox,QPushButton
    from PySide6.QtTest import QTest
    from PySide6.QtCore import Qt
    from max_logistics_collector.flight_corrections import CorrectionSession
    from max_logistics_collector.offline_desktop import make_window
    from max_logistics_collector.offline_snapshot import read_saved
    app=QApplication.instance() or QApplication([])
    saved=prepare_workspace(tmp_path/'saved')
    execute(saved,Script([Batch(checked=((P.requested_from,P.requested_to),))]),P)
    controller=CorrectionSession(saved,ui_offset='+03:00')
    projection=controller.projection()
    w=make_window(projection,controller=controller);w.resize(1000,720);w.show();app.processEvents()
    dest=tmp_path/'native.zip'
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *args:(str(dest),''))
    notices=[];monkeypatch.setattr(QMessageBox,'information',lambda *args:notices.append(True))
    from PySide6.QtCore import QTimer
    assert w.findChild(QPushButton, 'exportSupportDiagnostics') is None
    geometry = []
    def from_about():
        dialog = app.activeModalWidget()
        try:
            backups = dialog.findChild(QPushButton, 'openBackups')
            button = dialog.findChild(QPushButton, 'exportSupportDiagnostics')
            close = dialog.findChild(QPushButton, 'closeAbout')
            geometry.extend([button.isVisible(), backups.geometry().right() < button.geometry().left(),
                             backups.y() == button.y(), button.geometry().right() < close.geometry().left(),
                             dialog.rect().contains(close.geometry()), dialog.devicePixelRatioF()])
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
            dialog.grab().save(str(tmp_path/'native-about.png'))
        finally:
            if isinstance(dialog, QDialog):
                dialog.reject()
    QTimer.singleShot(0, from_about)
    QTest.mouseClick(w.about_button,Qt.MouseButton.LeftButton);app.processEvents()
    assert geometry[:5] == [True]*5
    assert geometry[5] == float(os.environ.get('QT_SCALE_FACTOR','1'))
    assert notices and dest.is_file()
    _,rows=unpack(dest.read_bytes(),tmp_path/'native-unpacked');assert rows[-1]['status']=='success'
    w.close();controller.close();app.processEvents()


def test_writer_startup_deadline_leaves_collection_and_foreign_files_untouched(tmp_path):
    import time
    from max_logistics_collector.private_files import private_directory
    w=tmp_path/'saved';private_directory(w)
    foreign=w/'messages.sqlite3';foreign.write_bytes(b'UNCHANGED')
    start=time.monotonic()
    assert support.append_bounded(w,RefreshResult('error',P),timeout=0) is False
    assert time.monotonic()-start<3
    assert foreign.read_bytes()==b'UNCHANGED'


@pytest.mark.parametrize('remaining', ['older', 'newer'])
def test_known_missing_slot_is_reported_without_removing_files(tmp_path,monkeypatch,remaining):
    from max_logistics_collector.private_files import private_directory
    w=tmp_path/'saved';private_directory(w)
    # Version 3 adds explicit counter units: one valid record needs >1 KiB.
    monkeypatch.setattr(support,'SLOTS',2);monkeypatch.setattr(support,'SLOT_BYTES',2048)
    for n in range(8):support.append(w,replace(RefreshResult('error',P),messages_read=n))
    original=w/support.DIRECTORY
    owner,generation=support._owner(original)
    latest=generation % 2
    index=(latest+1)%2 if remaining=='older' else latest
    # Construct another partial operation directory; no deletion/move of originals.
    copy=tmp_path/'partial';private_directory(copy);private_directory(copy/support.DIRECTORY)
    for name in ('owner.json','lock.bin','slot-'+str(index)+'.jsonl'):
        (copy/support.DIRECTORY/name).write_bytes((original/name).read_bytes())
    meta,rows=unpack(support.export_bytes(copy),tmp_path/'partial-unpacked')
    assert meta['unavailable_slots']==['slot-'+str((index+1)%2)]
    assert rows and meta['operations']==len(rows)
    assert all(p.is_file() for p in original.glob('slot-*.jsonl'))


def test_writer_does_not_reexecute_portable_host_main(tmp_path):
    # A portable GUI host is not a safe multiprocessing __mp_main__ module.
    # Journal writing must not re-enter its argument parsing, login or Qt loop.
    script=tmp_path/'portable_host.py'
    script.write_text("""import sys
from pathlib import Path
from max_logistics_collector.support_export import append_bounded
from max_logistics_collector.message_refresh import RefreshResult
from max_logistics_collector.private_files import private_directory
if __name__ != '__main__':
    raise RuntimeError('portable_host_must_not_be_reexecuted')
w=Path(sys.argv[1]);private_directory(w)
assert append_bounded(w,RefreshResult('error',None)) is True
""",encoding='utf8')
    result=subprocess.run([sys.executable,str(script),str(tmp_path/'saved')],capture_output=True,text=True,timeout=10)
    assert result.returncode==0,result.stderr
    _,rows=unpack(support.export_bytes(tmp_path/'saved'),tmp_path/'unpacked')
    assert rows[-1]['status']=='error'


def test_portable_entrypoint_is_inert_for_actual_windows_spawn_fixup(tmp_path):
    launcher=Path(__file__).resolve().parents[1]/'tools/launch_portable.py'
    probe=tmp_path/'spawn_probe.py'
    probe.write_text("""from multiprocessing.spawn import _fixup_main_from_path
import sys
from pathlib import Path
# Real stdlib preparation must return without source path pinning or Qt main.
_fixup_main_from_path(sys.argv[1])
assert hasattr(sys.modules['__mp_main__'], 'main')
assert 'PySide6.QtWidgets' not in sys.modules
assert not (Path(sys.argv[1]).parent/'user-data').exists()
""",encoding='utf8')
    result=subprocess.run([sys.executable,'-I','-B',str(probe),str(launcher)],capture_output=True,text=True,timeout=10)
    assert result.returncode==0,result.stderr


def test_nested_diagnostics_reproject_untrusted_strings():
    from uuid import uuid4
    record = support._record(dict(operation=str(uuid4()), time='2026-11-19T00:00:00Z',
        status='error', stop_reason='SECRET', diagnostic_version=2, stop_stage='PRIVATE_USER',
        requested_timezone='https://secret.example', attempts=[dict(stage='PRIVATE_USER',
        reason='PASSWORD', exception=dict(type='TOKEN', frames=[
            dict(module='C:/Users/PRIVATE_USER', line=123, text='SECRET')]))]))
    assert record['stop_reason'] is None
    assert record['attempts'][0]['exception']['frames'] == []
    assert not any(s in json.dumps(record) for s in ('SECRET','PRIVATE_USER','PASSWORD','TOKEN'))


def test_restart_export_keeps_legacy_missing_reasons():
    from uuid import uuid4
    record = support._record(dict(operation=str(uuid4()), time='2026-11-19T00:00:00Z',
        status='incomplete', stop_reason=None, checked_intervals=1))
    assert support._record(record) == record
    assert record['confirmed_bounds_unavailable'] == 'legacy_record'
    assert record['stop_reason_unavailable'] == 'legacy_record'


@pytest.mark.parametrize('mode,reasons', [
    ('support_crash', ['browser_worker_interrupted']*4),
    ('support_exception_capture', ['RuntimeError']),
    ('after', ['browser_call_stalled', 'completed']),
    ('progress', ['browser_call_stalled']*5),
    ('support_author_failure', ['ValueError']),
    ('support_startup_failure', ['RuntimeError']),
    ('support_primary_and_cleanup', ['ValueError']),
    ('support_close_hang', ['browser_call_stalled']*4),
    ('support_auth_capture', ['authorization_required']),
])
def test_supervisor_support_timeline(tmp_path, mode, reasons):
    from tests.test_refresh_process import source, fault
    workspace = prepare_workspace(tmp_path/'saved')
    result = execute(workspace, source(tmp_path, fault(mode)), P)
    assert result.technical_journal_saved
    _,rows = unpack(support.export_bytes(workspace),tmp_path/'unpacked')
    record = rows[-1]
    assert [a['reason'] for a in record['attempts']] == reasons
    assert all(a['worker_reaped'] for a in record['attempts'])
    if mode == 'support_crash':
        assert record['stop_reason'] == reasons[-1]
        assert all(a['worker_exitcode']==17 for a in record['attempts'])
    elif mode == 'support_exception_capture':
        assert record['stop_reason'] == 'RuntimeError'
        assert record['exception']['type'] == 'RuntimeError'
        assert record['exception']['frames']
        assert 'PRIVATE_MESSAGE' not in json.dumps(record)
    elif mode == 'progress':
        attempts = record['attempts']
        assert attempts[0]['checkpoint_after'] > attempts[0]['checkpoint_before']
        assert all(a['checkpoint_after']==b['checkpoint_before'] for a,b in zip(attempts, attempts[1:]))
        assert sum(a['recovery_scheduled'] for a in attempts) == 4
    elif mode == 'support_author_failure':
        assert record['stop_stage'] == 'author_enrichment' and record['exception']['type'] == 'ValueError'
    elif mode == 'support_startup_failure':
        assert record['stop_stage'] == 'browser_launch'
        assert record['exception']['type'] == 'RuntimeError'
    elif mode == 'support_primary_and_cleanup':
        assert record['stop_stage'] == 'period_reading'
        assert record['exception']['type'] == 'ValueError'
    elif mode == 'support_close_hang':
        assert record['stop_stage'] == 'browser_close'
    elif mode == 'support_auth_capture':
        assert record['stop_stage'] == 'readiness_wait' and record['exception']['type'] == 'ValueError'
        assert record['exception']['frames']
    else:
        first, recovered = record['attempts']
        assert first['recovery_scheduled'] and first['committed_observations'] == 1
        assert first['checkpoint_after'] == recovered['checkpoint_before']
        assert first['checkpoint_after'] == first['checkpoint_before']
        assert record['status'] == 'success' and record['confirmed_bounds']


def test_result_io_failure_has_distinct_stage_and_reason(tmp_path):
    from tests.test_refresh_process import source, fault
    workspace = prepare_workspace(tmp_path/'saved')
    result = execute(workspace, source(tmp_path, dict(fault('after'), _result_io_hang='write_result')), P)
    assert result.status == 'error' and result.technical_journal_saved
    _, rows = unpack(support.export_bytes(workspace), tmp_path/'unpacked')
    row = rows[-1]
    assert row['stop_stage'] == 'supervisor_finalize'
    assert row['stop_reason'] == 'refresh_diagnostics_unconfirmed'
    assert row['attempts'] and row['attempts'][-1]['worker_reaped']
    assert not row['confirmed_bounds']


def test_primary_diagnostic_phase_ignores_earlier_handled_exception():
    import multiprocessing
    import time
    from max_logistics_collector.diagnostic_trace import Channel, Collector, Trace
    from max_logistics_collector.refresh_process import _attempt_phase
    deadline = time.monotonic() + 5
    channel = Channel(multiprocessing.get_context('spawn'))
    trace = Trace(channel, deadline)
    with trace.span('phase', 'period_reading'):
        try:
            with trace.span('phase', 'history_transition_wait'):
                raise TimeoutError()
        except TimeoutError:
            pass
        with trace.span('diagnostic', 'failure_capture'):
            trace.emit('point', 'outcome', 'ValueError')
    with trace.span('phase', 'browser_close'):
        pass
    collector = Collector(channel, deadline)
    collector.poll()
    assert _attempt_phase(collector, collector.outcome) == 'period_reading'

@pytest.mark.parametrize('status',['success','incomplete','error','cancelled'])
def test_qt_both_report_entries_use_safe_zip_after_reopen(status,tmp_path,monkeypatch):
    from threading import Event
    from PySide6.QtWidgets import QApplication,QPushButton,QFileDialog,QMessageBox
    from max_logistics_collector.about_dialog import make_about_dialog
    from max_logistics_collector.refresh_dialog import request_dialog
    from max_logistics_collector.support_dialog import export_support
    from max_logistics_collector.private_files import private_directory

    app=QApplication.instance() or QApplication([])
    workspace=tmp_path/'saved';private_directory(workspace)
    result=RefreshResult(status,P)
    support.append(workspace,result)
    notices=[];errors=[];selected=[]
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *args:(selected[-1],''))
    monkeypatch.setattr(QMessageBox,'information',lambda *args:notices.append(args[2]))
    monkeypatch.setattr(QMessageBox,'warning',lambda *args:errors.append(args[2]))
    def export(dialog):
        export_support(dialog,workspace)

    def check(button,name):
        selected.append('')
        button.click()
        assert len(notices)==0 and len(errors)==0
        selected.append(str(tmp_path/'missing'/'report.zip'))
        button.click()
        assert len(errors)==1 and not notices
        output=tmp_path/name
        selected.append(str(output))
        button.click()
        assert notices==['Отчёт сохранён. Передайте этот файл в поддержку\n\n'+str(output)]
        with ZipFile(output) as archive:
            assert set(archive.namelist())=={'metadata.json','operations.jsonl','README.txt'}
            record=json.loads(archive.read('operations.jsonl').splitlines()[-1])
            assert record['status']==status
        notices.clear();errors.clear()

    refresh=request_dialog(None,(),None,on_report=export)
    refresh.begin(Event());refresh.finish(result,(),None)
    report=refresh.findChild(QPushButton,'reportRefreshProblem')
    if status=='success':
        assert not report.isEnabled()
    else:
        check(report,'refresh.zip')
    refresh.reject()
    # Re-create the dialog without any operation object. The report comes from disk.
    about=make_about_dialog(None,open_support=export)
    check(about.findChild(QPushButton,'exportSupportDiagnostics'),'about.zip')
    about.reject();app.processEvents()

def test_about_export_reads_previous_operation_in_new_process(tmp_path):
    import subprocess
    import sys
    from max_logistics_collector.private_files import private_directory

    workspace = tmp_path/'saved'
    private_directory(workspace)
    support.append(workspace, RefreshResult('success', P))
    output = tmp_path/'after-restart.zip'
    code = """
import sys
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QPushButton
from max_logistics_collector.about_dialog import make_about_dialog
from max_logistics_collector.support_dialog import export_support
app = QApplication([])
QFileDialog.getSaveFileName = lambda *args: (sys.argv[2], '')
notices = []
QMessageBox.information = lambda *args: notices.append(args[2])
dialog = make_about_dialog(None, open_support=lambda parent: export_support(parent, sys.argv[1]))
dialog.findChild(QPushButton, 'exportSupportDiagnostics').click()
assert len(notices) == 1 and sys.argv[2] in notices[0]
"""
    subprocess.run([sys.executable,'-B','-c',code,str(workspace),str(output)],check=True,timeout=25)
    with ZipFile(output) as archive:
        assert json.loads(archive.read('operations.jsonl').splitlines()[-1])['status']=='success'


@pytest.mark.parametrize(('build', 'expected'), [
    ('passive-stand.6', 'passive-stand.6'),
    ('passive-stand.7-rc1', 'passive-stand.7-rc1'),
    ('passive-stand.7-rc1-extra', None),
])
def test_source_stand_build_and_sha_in_support_zip(build, expected, tmp_path):
    from io import BytesIO
    from max_logistics_collector.app_identity import Identity

    sha = 'a' * 40
    data = support.export_bytes(tmp_path, identity=Identity('0.1.0', build, sha, source_stand=True))
    with ZipFile(BytesIO(data)) as archive:
        metadata = json.loads(archive.read('metadata.json'))
    assert metadata['build'] == expected
    assert metadata['source_sha'] == sha
    assert metadata['artifact_kind'] == 'source_stand'


def test_source_mode_is_allowlisted_at_both_journal_boundaries():
    result = RefreshResult('error', P)
    for mode in ('max_network', 'max', 'synthetic'):
        row = support._result_record(result, source_mode=mode)
        assert support._record(row)['source_mode'] == mode
    legacy = support._result_record(result)
    assert support._record(legacy)['source_mode'] is None
    forged = dict(legacy, source_mode='wss://private.invalid/path?key=secret')
    assert support._record(forged)['source_mode'] is None

from datetime import UTC, datetime
from hashlib import sha256
from uuid import uuid4

import pytest

from max_logistics_collector.collection_workflow import CollectionSession
from max_logistics_collector.desktop_workspace import DesktopSession
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.offline_desktop import main, make_window
from max_logistics_collector.offline_snapshot import read_saved
from max_logistics_collector.restore_activation import ActivationError, activate_candidate
from max_logistics_collector.restore_candidate import restore_preparation
from max_logistics_collector.synthetic_demo import chat_fixture, prepare_workspace
from max_logistics_collector.refresh_sources import SyntheticSource


def op():
    return str(uuid4())


def test_initialize_pair_activate_and_reopen(tmp_path):
    workspace = prepare_workspace(tmp_path/'fixture')
    control = workspace/'control'
    assert main(['--workspace',str(workspace),'--prepare-manual-authors',str(tmp_path/'v10.sqlite3')]) == 0
    with CorrectionSession(workspace,ui_offset='+03:00') as session:
        config=chat_fixture()
        source=SyntheticSource(config)
        message=next(m for m in config['messages'] if m['id']=='A1')
        run=session.store.start_run(source.scope,'browser')
        version=dict(message,text='Updated synthetic text 0311GOJMOI1')
        session.store.observe(run,'second-version',source.observation(version,datetime.now(UTC)))
        session.store.finish_run(run,'succeeded')
        row=next(r for r in session.projection().accepted if r.key[-1]=='A1')
        session.set_manual_author(row,'Synthetic author')
        row=next(r for r in session.projection().accepted if r.key[-1]=='A1')
        session.exclude(row,'Synthetic exclusion',op())
        row=next(r for r in session.projection().excluded if r.key[-1]=='A1')
        session.undo_exclusion(row,'Synthetic undo',op())
        versions={key:session.store.list_versions(key) for key in session.store.list_message_keys()}
        assert any(len(rows)>1 for rows in versions.values())
        cases=session.store.case_snapshot()
        snapshot=session.store.saved_flight_snapshot()
        assert snapshot.decisions['history']
        collection=CollectionSession(session.store)
        pair=collection.retry_backup()
        state=collection.backup_status(read_only=True)
        assert state.state=='ready' and state.verified_copies==2
        assert pair.latest and pair.previous and pair.latest!=pair.previous
        sid=session.store.storage_identity()['storage_id']
    original=workspace/'messages.sqlite3'
    original_hash=sha256(original.read_bytes()).hexdigest()
    with restore_preparation(sid,profile_dir=control) as restore:
        candidate=restore.prepare_backup(restore.inspect_backup(pair.previous),op(),confirm_data_loss=True)
    with pytest.raises(ActivationError):
        activate_candidate(sid,candidate.attempt_id,op(),'0'*64,confirm_restore=True,
                           confirm_format_migration=True,profile_dir=control)
    with DesktopSession(workspace) as session:
        assert session.store.saved_flight_snapshot()==snapshot
        assert session.store.storage_identity()['active']['path']==str(original)
    activated=activate_candidate(sid,candidate.attempt_id,op(),candidate.report_sha256,
                                 confirm_restore=True,confirm_format_migration=True,profile_dir=control)
    assert activated.state=='active'
    with DesktopSession(workspace) as session:
        assert session.store.saved_flight_snapshot()==snapshot
        assert session.store.storage_identity()['active']['path']==str(candidate.path)
        assert {key:session.store.list_versions(key) for key in session.store.list_message_keys()}==versions
        assert session.store.case_snapshot()==cases
    assert read_saved(workspace).messages==snapshot.messages
    assert sha256(original.read_bytes()).hexdigest()==original_hash

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from max_logistics_collector.message_refresh import RefreshResult
    from max_logistics_collector.refresh_dialog import request_dialog

    app=QApplication.instance() or QApplication([])
    controller=CorrectionSession(workspace,ui_offset='+03:00')
    window=make_window(controller.projection(),controller)
    window.show()
    dialog=request_dialog(window,snapshot.collection_runs,None)
    def operation(cancel,progress):
        with CorrectionSession(workspace,ui_offset='+03:00') as session:
            row=next(r for r in session.projection().accepted if r.key[-1]=='A1')
            session.set_manual_author(row,'After activation')
        return RefreshResult('success',None)
    loop_finished=[]
    def poll():
        if window.refresh_busy:
            QTimer.singleShot(20,poll)
        else:
            loop_finished.append(True)
            dialog.reject()
    QTimer.singleShot(100,poll)
    window.launch_refresh(operation,dialog=dialog)
    dialog.exec()
    try:
        assert loop_finished and window.export_button.isEnabled()
        assert window._reopened_controller.active_database==candidate.path
        window.search.setText('After activation')
        assert window.tables[0].rowCount()==1
        assert sha256(original.read_bytes()).hexdigest()==original_hash
    finally:
        window.close()

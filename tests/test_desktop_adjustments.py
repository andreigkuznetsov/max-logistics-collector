"""Native Qt acceptance of reversible membership changes on synthetic copies."""
import sqlite3
import pytest
pytest.importorskip('PySide6')
from PySide6.QtCore import QTimer,Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QDialog,QPlainTextEdit,QTextEdit,QLabel
from max_logistics_collector.desktop_workspace import DesktopSession
from tests.test_desktop import app,workspace,show,select,click,undo_dialog
from tests.test_cases import KEYS,sources


def adjust_dialog(w,kind,reason,*,accept=True,check=None):
    def answer():
        d=QApplication.activeModalWidget();assert isinstance(d,QDialog) and d.objectName()=='caseAdjustment'
        if check:check(d)
        d.findChild(QPlainTextEdit,'adjustmentReason').setPlainText(reason)
        d.accept() if accept else d.reject()
    QTimer.singleShot(100,answer)
    click(w.split_button if kind=='split' else w.unlink_button)


def test_four_split_reopen_undo_and_unlink_without_new_case(app,workspace):
    source,target=workspace
    with DesktopSession(target,enable_cases=True,enable_case_adjustments=True) as s:
        original=sources(s.store);w=show(app,s)
        try:
            select(w,['A','B','C','REPLY']);w.reason.setText('One report');click(w.link_button)
            before=s.cases();cid=next(iter(before['groups']));select(w,['A','B'])
            def check(d):
                assert 'выбрано 2 из 4; останется 2' in d.findChild(QLabel,'affectedSummary').text()
                preview=d.findChild(QTextEdit,'affectedMessages').toPlainText()
                assert 'https://max.ru/c/TEST/A' in preview and 'https://max.ru/c/TEST/B' in preview
                assert 'https://max.ru/c/TEST/C' not in preview
            adjust_dialog(w,'split','Independent reports',check=check)
            split=s.cases();assert len(split['groups'])==2 and split['groups'][cid]==tuple(KEYS[2:])
            assert split['decisions'][-1]['reason']=='Independent reports' and 'Выделение' in w.decision_detail.toPlainText()
            assert sources(s.store)==original
        finally:w.close()
    with DesktopSession(target) as s:
        w=show(app,s)
        try:
            assert s.schema_version==6 and s.cases()==split
            undo_dialog(w,'Undo split after restart');assert s.cases()['groups']==before['groups']
            select(w,['A','B']);adjust_dialog(w,'unlink','Clarify these messages')
            snap=s.cases();assert len(snap['groups'])==1 and snap['groups'][cid]==tuple(KEYS[2:])
            assert len(snap['numbers'])==2 # Only archived split UUID, no new UUID for unlink.
            select(w,['A']);assert 'не связан; требует уточнения' in w.detail.toPlainText()
            assert 'https://max.ru/c/TEST/A' in w.detail.toPlainText()
            select(w,['REPLY']);assert 'Это ответ на: https://max.ru/c/TEST/A' in w.detail.toPlainText()
            assert sources(s.store)==original
            undo_dialog(w,'Restore removed links');assert s.cases()['groups']==before['groups']
        finally:w.close()


@pytest.mark.parametrize('kind',['split','unlink'])
def test_dialog_cancel_empty_and_commit_failure_retry_same_operation(app,workspace,kind):
    _,target=workspace
    with DesktopSession(target,enable_cases=True,enable_case_adjustments=True) as s:
        w=show(app,s)
        try:
            select(w,['A','B','C','REPLY']);w.reason.setText('One report');click(w.link_button);before=s.cases()
            select(w,['A','B']);adjust_dialog(w,kind,'Cancel',accept=False);assert s.cases()==before
            adjust_dialog(w,kind,'  ');assert s.cases()==before and 'Укажите причину' in w.status.text()
            def deny(what,a,b,db,trigger):
                return sqlite3.SQLITE_DENY if what==sqlite3.SQLITE_TRANSACTION and a=='COMMIT' else sqlite3.SQLITE_OK
            s.store._connection.set_authorizer(deny)
            adjust_dialog(w,kind,'Separate reason');s.store._connection.set_authorizer(None)
            assert w.pending and not w.split_button.isEnabled() and not w.unlink_button.isEnabled()
            key=w.pending[1];click(w.reload_button);assert s.cases()==before
            select(w,['A','B'])
            def check(d):assert d.findChild(QPlainTextEdit,'adjustmentReason').toPlainText()=='Separate reason'
            adjust_dialog(w,kind,'Separate reason',check=check)
            snap=s.cases();assert snap['revision']==2 and snap['decisions'][-1]['operation_key']==key
            assert snap['decisions'][-1]['reason']=='Separate reason' and w.reason.text()=='One report'
        finally:s.store._connection.set_authorizer(None);w.close()


def test_invalid_selection_and_whole_unlink_no_empty_active_case(app,workspace):
    _,target=workspace
    with DesktopSession(target,enable_cases=True,enable_case_adjustments=True) as s:
        w=show(app,s)
        try:
            click(w.split_button);assert 'Выберите' in w.status.text()
            select(w,['A']);click(w.unlink_button);assert 'несвязанные' in w.status.text()
            for ids in (['A','B'],['C','REPLY']):
                select(w,ids);w.reason.setText('Independent');click(w.link_button)
            before=s.cases();select(w,['A','C']);click(w.split_button)
            assert 'разные случаи' in w.status.text() and s.cases()==before
            click(w.unlink_button);assert 'разные случаи' in w.status.text() and s.cases()==before
            select(w,['A','B']);click(w.split_button);assert 'весь состав' in w.status.text() and s.cases()==before
            adjust_dialog(w,'unlink','Remove all from first case')
            assert len(s.cases()['groups'])==1 and all(s.cases()['groups'].values())
            assert len(s.cases()['numbers'])==2
        finally:w.close()


def test_v5_read_does_not_migrate_or_enable_adjustment_buttons(app,workspace):
    _,target=workspace
    with DesktopSession(target,enable_cases=True):pass
    before=(target/'messages.sqlite3').read_bytes()
    with DesktopSession(target) as s:
        w=show(app,s)
        try:assert s.schema_version==5 and not w.split_button.isEnabled() and not w.unlink_button.isEnabled()
        finally:w.close()
    assert (target/'messages.sqlite3').read_bytes()==before


@pytest.mark.parametrize('kind',['split','unlink'])
def test_lost_ack_retry_confirms_previous_action_after_membership_changed(app,workspace,kind,monkeypatch):
    _,target=workspace
    with DesktopSession(target,enable_cases=True,enable_case_adjustments=True) as s:
        w=show(app,s)
        try:
            select(w,['A','B','C','REPLY']);w.reason.setText('One report');click(w.link_button)
            name='split_case_messages' if kind=='split' else 'unlink_case_messages'
            original=getattr(s.store,name);calls=[]
            def lost_ack(*args,**kw):
                result=original(*args,**kw);calls.append(kw['operation_key'])
                if len(calls)==1:raise RuntimeError('lost acknowledgement')
                return result
            monkeypatch.setattr(s.store,name,lost_ack)
            select(w,['A','B']);adjust_dialog(w,kind,'Separate reason');snap=s.cases()
            assert snap['revision']==2 and w.pending
            def check(d):
                assert 'Повтор команды' in d.findChild(QLabel,'affectedSummary').text()
                assert d.findChild(QPlainTextEdit,'adjustmentReason').toPlainText()=='Separate reason'
            adjust_dialog(w,kind,'Separate reason',check=check)
            assert calls[0]==calls[1] and s.cases()==snap and w.pending is None
        finally:w.close()

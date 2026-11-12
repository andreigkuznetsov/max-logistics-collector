"""Native Qt UI tests on temporary saved-data copies; never launch MAX."""
from hashlib import sha256
import json,sqlite3
import pytest
pytest.importorskip('PySide6',reason='Install desktop extra for native Qt tests')
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QApplication,QLabel
from PySide6.QtTest import QTest
from max_logistics_collector.desktop import make_window
from max_logistics_collector.desktop_widgets import ActionDialog,MessageCard
from max_logistics_collector.desktop_workspace import DesktopSession,create_copy
from tests.test_cases import populate,KEYS


@pytest.fixture(scope='session')
def app():
    value=QApplication.instance() or QApplication([]);value.setQuitOnLastWindowClosed(False);return value


@pytest.fixture
def workspace(tmp_path):
    source=tmp_path/'original.sqlite3';populate(source);before=source.read_bytes();target=tmp_path/'desktop'
    create_copy(source,target);yield source,target
    assert source.read_bytes()==before


def show(app,session):
    w=make_window(session);w.show();assert QTest.qWaitForWindowExposed(w,5000);app.processEvents();return w


def select(w,ids):
    w.table.clearSelection()
    for number,value in enumerate(ids):
        row=next(r for r in range(w.table.rowCount()) if tuple(w.table.item(r,0).data(Qt.ItemDataRole.UserRole))[3]==value)
        w.table.scrollToItem(w.table.item(row,0));QApplication.processEvents()
        rect=w.table.visualItemRect(w.table.item(row,0))
        QTest.mouseClick(w.table.viewport(),Qt.MouseButton.LeftButton,Qt.KeyboardModifier.ControlModifier if number else Qt.KeyboardModifier.NoModifier,rect.center())
    assert {k.source_message_id for k in w.selected_keys()}==set(ids)


def click(button):QTest.mouseClick(button,Qt.MouseButton.LeftButton)


def perform(w,button,reason,*,accept=True,check=None):
    failures=[]
    def answer():
        dialog=QApplication.activeModalWidget()
        try:
            assert isinstance(dialog,ActionDialog)
            if check:check(dialog)
            dialog.reason.setPlainText(reason)
            if accept:
                assert dialog.apply_button.isEnabled();click(dialog.apply_button)
            else:dialog.reject()
        except BaseException as e:
            failures.append(e)
            if dialog:dialog.reject()
    QTimer.singleShot(60,answer);click(button)
    if failures:raise failures[0]


def undo_dialog(w,reason,*,accept=True):perform(w,w.undo_button,reason,accept=accept)


def details(w,value):
    select(w,[value]);w.table.setFocus();QTest.keyClick(w.table,Qt.Key.Key_Return);QApplication.processEvents()
    return w.details_windows[next(k for k in w.details_windows if k[3]==value)]


def card_text(dialog):return '\n'.join(card.text.text() for card in dialog.findChildren(MessageCard))


def test_actual_window_two_messages_create_close_reopen_and_undo(app,workspace):
    _,target=workspace
    with DesktopSession(target,enable_cases=True) as s:
        w=show(app,s)
        try:
            d=details(w,'A');assert 'Repeated source text' in card_text(d) and 'Reply text' in card_text(d);d.close();app.processEvents()
            select(w,['A','B']);perform(w,w.link_button,'One incident')
            assert len(s.cases()['groups'])==1 and 'Связанных случаев набора: 1' in w.counts.text()
            perform(w,w.link_button,'Same composition');assert len(s.cases()['decisions'])==1
        finally:w.close();app.processEvents()
    with DesktopSession(target) as s:
        w=show(app,s)
        try:
            assert len(s.cases()['groups'])==1;undo_dialog(w,'Undo grouping')
            assert not s.cases()['groups'];assert 'Reply text' in card_text(details(w,'A'))
        finally:w.close();app.processEvents()


def test_empty_selection_and_invalid_reason_without_writes(app,workspace):
    _,target=workspace
    with DesktopSession(target,enable_cases=True) as s:
        w=show(app,s)
        try:
            click(w.link_button);assert 'Выберите' in w.status.text()
            select(w,['A','B'])
            def check(d):
                assert d.reason.toPlainText()=='' and not d.apply_button.isEnabled()
                d.reason.setPlainText('   ');assert not d.apply_button.isEnabled()
            perform(w,w.link_button,'',accept=False,check=check);assert s.cases()['revision']==0
            select(w,['REPLY']);perform(w,w.link_button,'Not an incident');assert 'Ответы' in w.status.text() and not s.cases()['groups']
        finally:w.close()


def test_merge_preview_includes_entire_cases_and_undo(app,workspace):
    _,target=workspace
    with DesktopSession(target,enable_cases=True) as s:
        w=show(app,s)
        try:
            for ids in (['A','B'],['C']):
                select(w,ids);perform(w,w.link_button,'Independent report')
            select(w,['A','C'])
            def check(d):
                assert {c.key[3] for c in d.findChildren(MessageCard)}=={'A','B','C'}
                assert 'весь состав' in d.summary.text()
            perform(w,w.merge_button,'Cancel',accept=False,check=check);assert len(s.cases()['groups'])==2
            perform(w,w.merge_button,'Same event',check=check);assert len(s.cases()['groups'])==1
            undo_dialog(w,'Restore cases');assert len(s.cases()['groups'])==2
        finally:w.close()


def test_storage_error_retry_same_operation_and_lost_ack_merge(app,workspace,monkeypatch):
    _,target=workspace
    with DesktopSession(target,enable_cases=True) as s:
        w=show(app,s)
        try:
            select(w,['A','B'])
            def deny(a,t,*rest):return sqlite3.SQLITE_DENY if a==sqlite3.SQLITE_INSERT and t=='case_decisions' else sqlite3.SQLITE_OK
            s.store._connection.set_authorizer(deny);perform(w,w.link_button,'One incident');s.store._connection.set_authorizer(None)
            assert not s.cases()['groups'] and w.pending;operation=w.pending[1]
            perform(w,w.link_button,'One incident',check=lambda d:assert_retry(d,'One incident'))
            assert s.cases()['decisions'][0]['operation_key']==operation
            select(w,['C']);perform(w,w.link_button,'Second incident');select(w,['A','C'])
            original=s.store.merge_cases;calls=[]
            def lost(*a,**kw):
                result=original(*a,**kw);calls.append(kw['operation_key'])
                if len(calls)==1:raise RuntimeError('lost acknowledgement')
                return result
            monkeypatch.setattr(s.store,'merge_cases',lost)
            perform(w,w.merge_button,'Same event');snapshot=s.cases();assert len(snapshot['groups'])==1 and w.pending
            perform(w,w.merge_button,'Same event',check=lambda d:assert_retry(d,'Same event'))
            assert calls[0]==calls[1] and s.cases()==snapshot
        finally:s.store._connection.set_authorizer(None);w.close()


def assert_retry(dialog,reason):
    assert dialog.findChild(QLabel,'retryNotice') is not None and dialog.reason.toPlainText()==reason


def test_undo_lost_ack_retries_original_decision_not_next(app,workspace,monkeypatch):
    _,target=workspace
    with DesktopSession(target,enable_cases=True) as s:
        w=show(app,s)
        try:
            for value in ('A','B'):select(w,[value]);perform(w,w.link_button,'Independent '+value)
            original=s.store.undo_case_decision;calls=[]
            def lost(did,**kw):
                result=original(did,**kw);calls.append((did,kw['operation_key']))
                if len(calls)==1:raise RuntimeError('lost ack')
                return result
            monkeypatch.setattr(s.store,'undo_case_decision',lost)
            undo_dialog(w,'Undo latest');snapshot=s.cases();assert len(snapshot['groups'])==1 and w.history.currentData()==2
            undo_dialog(w,'Undo latest');assert calls[0]==calls[1] and s.cases()==snapshot
        finally:w.close()


def test_v4_is_readonly_and_cli_actual_event_loop(app,workspace):
    from max_logistics_collector.desktop import main
    _,target=workspace;before=(target/'messages.sqlite3').read_bytes()
    with DesktopSession(target) as s:
        w=show(app,s);assert not w.link_button.isEnabled() and w.table.rowCount()==4;w.close()
    assert (target/'messages.sqlite3').read_bytes()==before
    seen=[]
    def close():
        windows=[w for w in app.topLevelWidgets() if w.objectName()=='caseDesktop' and w.isVisible()]
        seen.extend(w.table.rowCount() for w in windows)
        for w in windows:w.close()
        app.quit()
    QTimer.singleShot(500,close);assert main(['--workspace',str(target)])==0 and seen==[4]


def test_verification_requires_exact_version_payload_and_hash(app,workspace,tmp_path):
    _,target=workspace
    with DesktopSession(target) as s:
        records=s.messages();r=records[0];v=r.current_version
        proof=dict(key={k:getattr(r,k) for k in ('source_system','identity_namespace','chat_id','source_message_id')},
            baseline_revision=v.revision,saved_text=v.text,saved_author=v.author_name,
            combined_id_status='confirmed',combined_text_status='matches',combined_author_status='confirmed_matches')
    path=tmp_path/'verification.json';path.write_text(json.dumps([proof]),encoding='utf8');h=sha256(path.read_bytes()).hexdigest()
    with pytest.raises(Exception):DesktopSession(target,verification=path,verification_sha256='0'*64)
    with DesktopSession(target,verification=path,verification_sha256=h) as s:
        assert 'ID: подтверждено' in s.verification_text(records[0])
        assert 'Нет сопоставления' in s.verification_text(records[1])
    proof['saved_text']='Wrong version';path.write_text(json.dumps([proof]),encoding='utf8')
    with DesktopSession(target,verification=path,verification_sha256=sha256(path.read_bytes()).hexdigest()) as s:
        assert 'не соответствует' in s.verification_text(records[0])


def test_registration_cannot_redirect_workspace_to_original(workspace):
    import shutil
    source,target=workspace;origin_control=source.parent/(source.stem+'-control')
    meta=json.loads((target/'workspace.json').read_text(encoding='utf8'))
    descriptor=json.loads((origin_control/'store.json').read_text(encoding='utf8'))
    meta['storage_id']=descriptor['storage_id']
    (target/'workspace.json').write_text(json.dumps(meta),encoding='utf8')
    shutil.copyfile(origin_control/'store.json',target/'control/store.json')
    with pytest.raises(Exception,match='не на рабочую копию'):DesktopSession(target,enable_cases=True)


@pytest.mark.parametrize('value,precision,zone,offset,expected',[
    ('2026-11-12T10:05:59','second',None,'+03:00',('2026-11-12','10:05')),
    ('2026-11-12T23:05:59','second','+00:00','+03:00',('2026-11-13','02:05')),
    ('2026-11-12T00:05','minute','+03:00','-04:00',('2026-11-11','17:05')),
    ('2026-11-12T10:05','minute',None,'+03:00',('2026-11-12','10:05')),
    ('2026-11-12','date',None,'+03:00',('2026-11-12','—')),
    (None,None,None,'+03:00',('—','—')),
])
def test_time_display_only_minutes_keeps_source_and_existing_conversion(value,precision,zone,offset,expected):
    from types import SimpleNamespace
    from datetime import timezone,timedelta
    from max_logistics_collector.desktop import display_time
    source=SimpleNamespace(message_time_value=value,message_time_precision=precision,message_time_zone=zone)
    before=vars(source).copy();sign=1 if offset[0]=='+' else -1
    target=timezone(sign*timedelta(hours=int(offset[1:3]),minutes=int(offset[4:6])))
    assert display_time(source,target)==expected and vars(source)==before

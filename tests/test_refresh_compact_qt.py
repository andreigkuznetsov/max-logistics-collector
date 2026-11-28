"""Small window and distinct backup outcomes on native Windows Qt, synthetic data."""
from threading import Event
from datetime import datetime,UTC,timedelta
import pytest
from PySide6.QtCore import QPoint,Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QLabel,QPushButton,QDateEdit,QPlainTextEdit,QScrollArea
from max_logistics_collector.refresh_dialog import request_dialog
from max_logistics_collector.refresh_presentation import result_lines,history,backup_notice
from max_logistics_collector.message_refresh import execute,retry_backup,RefreshResult,Batch
from max_logistics_collector.refresh_state import ZONE
from max_logistics_collector.storage import StorageError
from tests.test_message_refresh_qt import app,wait
from tests.test_refresh_ux_qt import R,NOW,run
from tests.test_message_refresh import Script,P,obs
from tests.statistics_exclusion_fixture import prepare_workspace
from tests.offline_fixture import SCOPE

def dialog(runs=(),backup=None):return request_dialog(None,runs,Script([]),clock=lambda:NOW,backup_state=backup)
def text(d,name):return d.findChild(QLabel,name).text()
def result(d):return d.findChild(QPlainTextEdit,'refreshResult').toPlainText()
def assert_buttons(d):
    for name in ('startMessageRefresh','cancelMessageRefresh'):
        b=d.findChild(QPushButton,name)
        assert b.isVisible() and d.rect().contains(b.geometry())


def test_native_compact_initial_height_dates_do_not_stretch_and_large_font(app):
    d=dialog([R(1,'01','03'),R(2,'04','06')]);d.show();app.processEvents()
    assert d.height()<=420 and d.height()<600
    fields=d.findChildren(QDateEdit)
    old=[(e.mapTo(d,QPoint()).x(),e.width()) for e in fields]
    labels={label.text():label for label in d.findChildren(QLabel) if label.text() in ('с','по')}
    assert set(labels)=={'с','по'}
    for label,field in zip((labels['с'],labels['по']),fields):
        assert 0<field.mapTo(d,QPoint()).x()-(label.mapTo(d,QPoint()).x()+label.width())<=10
    d.resize(d.width()+300,d.height());app.processEvents()
    assert old==[(e.mapTo(d,QPoint()).x(),e.width()) for e in fields]
    font=QFont(d.font());font.setPointSize(18);d.setFont(font);d.resize(780,450);app.processEvents()
    for field in fields:assert field.width()>=field.minimumSizeHint().width()
    assert_buttons(d)
    assert text(d,'refreshInterval')=='Будут проверены сообщения с 06.11.2026 по 15.11.2026 включительно'
    d.reject()


@pytest.mark.parametrize('state,word',[('initial_required','нужно создать'),('backup_required','создание'),('unknown','проверить')])
def test_native_backup_notice_once_on_reopen_and_start_blocked(app,state,word):
    r=R(2,'04','06')
    backup=dict(state=state,unbacked_run_ids=(2,))
    d=dialog([R(1,'01','03'),r],backup);d.show();app.processEvents()
    error=d.findChild(QLabel,'refreshRequestError')
    assert error.isVisible() and word in error.text()
    assert 'покрытие' not in error.text() and 'действуют' not in error.text()
    assert not text(d,'refreshLastAttempt')
    assert not d.findChild(QPushButton,'startMessageRefresh').isEnabled()
    assert not d.findChild(QPlainTextEdit,'refreshResult').isVisible()
    assert_buttons(d);d.reject()


def test_native_complete_read_backup_failure_is_not_partial_read_and_no_repeat(app):
    old=R(1,'01','03');current=R(2,'04','06')
    backup=dict(state='backup_required',unbacked_run_ids=(2,))
    value=RefreshResult('incomplete',P,((P.requested_from,P.requested_to),),{'inserted':1},run_id=2)
    d=dialog([old]);d.show();app.processEvents();d.begin(Event());d.finish(value,[old,current],backup);app.processEvents()
    output=result(d)
    assert 'Сообщения проверены и сохранены' in output and output.count('создание резервной копии')==1
    assert 'частично' not in output and 'ошибкой чтения' not in output
    assert 'Проверенный период: 04.11.2026 - 05.11.2026' in output
    assert not d.findChild(QLabel,'refreshRequestError').isVisible()
    assert not d.findChild(QLabel,'refreshLastAttempt').isVisible()
    assert not d.findChild(QPushButton,'startMessageRefresh').isEnabled()
    assert_buttons(d);d.resize(610,300);app.processEvents()
    assert d.findChild(QScrollArea).verticalScrollBar().maximum()>0
    assert_buttons(d);d.reject()


def test_native_partial_read_remains_partial_even_with_backup_debt(app):
    mid=P.requested_from+timedelta(days=2)
    r=run(2,P.requested_from,P.requested_to,result='incomplete',checked=((P.requested_from,mid),))
    backup=dict(state='backup_required',unbacked_run_ids=(2,))
    value=RefreshResult('incomplete',P,((P.requested_from,mid),),{'updated':1},('private',),run_id=2,read_errors=1)
    d=dialog([R(1,'01','03')]);d.show();app.processEvents();d.begin(Event());d.finish(value,[r],backup);app.processEvents()
    output=result(d)
    assert 'Обновление выполнено частично' in output and 'Проверены не все сообщения' in output
    assert 'Не проверены сообщения за' not in output
    assert 'Не удалось прочитать сообщений: 1' in output and 'Проверенный период:' not in output
    assert output.count('создание резервной копии')==1
    assert not d.findChild(QLabel,'refreshRequestError').isVisible()
    d.reject()


@pytest.mark.parametrize('stage,word',[('creation','создание'),('verification','проверить')])
def test_native_retry_failure_specific_and_single(app,stage,word):
    backup=dict(state='backup_required',unbacked_run_ids=(1,))
    d=dialog([R(1,'01','03')],backup);d.show();app.processEvents();d.begin(Event())
    value=RefreshResult('error',None,errors=('private-code',),backup_failure=stage)
    d.finish(value,[R(1,'01','03')],backup);app.processEvents()
    assert word in result(d) and 'Сообщения и история сохранены' in result(d)
    assert 'Служебная операция' not in result(d) and 'private-code' not in result(d)
    assert not d.findChild(QLabel,'refreshRequestError').isVisible()
    assert not d.findChild(QPushButton,'startMessageRefresh').isEnabled()
    d.reject()


def test_real_postbackup_fault_same_window_retry_preserves_data_and_unblocks(app,tmp_path,monkeypatch):
    from max_logistics_collector.managed import _ManagedStore
    from max_logistics_collector.flight_corrections import CorrectionSession
    from max_logistics_collector.offline_desktop import make_window
    from max_logistics_collector.offline_snapshot import read_saved
    saved=prepare_workspace(tmp_path/'postbackup')
    original=_ManagedStore.publish_backup
    # First fully successful source interval, then actual post-backup fault.
    assert execute(saved,Script([Batch(checked=((P.requested_from,P.requested_to),))]),P).status=='success'
    def fail(store,*args,**kw):
        if kw.get('trigger')=='run':raise StorageError('synthetic denied publication')
        return original(store,*args,**kw)
    monkeypatch.setattr(_ManagedStore,'publish_backup',fail)
    with CorrectionSession(saved,ui_offset='+03:00') as controller:
        window=make_window(controller.projection(),controller,refresh_source=Script([]));window.show()
        snap=controller.saved_snapshot();d=request_dialog(window,snap.collection_runs,Script([]),backup_state=snap.collection_backup)
        d.show();app.processEvents()
        window.launch_refresh(lambda cancel,progress:execute(saved,Script([Batch((obs('COMPACT'),),((P.requested_from,P.requested_to),))]),P,cancel=cancel,progress=progress),dialog=d)
        wait(app,lambda:not window.refresh_busy);app.processEvents()
        assert window.last_refresh_result.status=='incomplete'
        assert 'Сообщения проверены и сохранены' in result(d) and 'частично' not in result(d)
        assert not d.findChild(QLabel,'refreshRequestError').isVisible()
        assert not d.findChild(QPushButton,'startMessageRefresh').isEnabled()
        snapshot=window.refresh_snapshot();before=(snapshot.messages,snapshot.decisions,snapshot.collection_runs)
        monkeypatch.setattr(_ManagedStore,'publish_backup',original)
        retry=next(b for b in d.findChildren(QPushButton) if b.text()=='Повторить резервное копирование' and b.isVisible())
        retry.click();wait(app,lambda:not window.refresh_busy);app.processEvents()
        assert d.findChild(QPushButton,'startMessageRefresh').isEnabled()
        snapshot=window.refresh_snapshot();assert before==(snapshot.messages,snapshot.decisions,snapshot.collection_runs)
        assert snapshot.collection_backup['state']=='ready'
        d.reject();window.close();app.processEvents()


def test_retry_operation_reports_creation_vs_postpublication_verification(tmp_path,monkeypatch):
    from max_logistics_collector.collection_workflow import CollectionSession
    saved=prepare_workspace(tmp_path/'retry-stage')
    assert execute(saved,Script([Batch(checked=((P.requested_from,P.requested_to),))]),P).status=='success'
    original=CollectionSession.retry_backup
    def fail(*args,**kwargs):raise StorageError('synthetic create failure')
    monkeypatch.setattr(CollectionSession,'retry_backup',fail)
    assert retry_backup(saved).backup_failure=='creation'
    monkeypatch.setattr(CollectionSession,'retry_backup',original)
    original_status=CollectionSession.backup_status
    def bad_status(*args,**kwargs):raise StorageError('synthetic check failure')
    monkeypatch.setattr(CollectionSession,'backup_status',bad_status)
    # Existing ready retry first inspects through _inspect; explicit postcondition
    # calls backup_status, the only patched method in this second branch.
    assert retry_backup(saved).backup_failure=='verification'
    monkeypatch.setattr(CollectionSession,'backup_status',original_status)


def test_native_prebackup_creation_failure_does_not_start_source_or_mutate_history(app,tmp_path,monkeypatch):
    from max_logistics_collector.managed import _ManagedStore
    from max_logistics_collector.offline_snapshot import read_saved
    saved=prepare_workspace(tmp_path/'before-read');before=read_saved(saved)
    entered=[]
    class Source(Script):
        def open(self,*args):entered.append(True);return super().open(*args)
    def fail(*args,**kwargs):raise StorageError('synthetic backup create failure')
    monkeypatch.setattr(_ManagedStore,'backup_to',fail)
    value=execute(saved,Source([]),P)
    assert value.status=='error' and value.backup_failure=='creation' and value.run_id is None and not entered
    after=read_saved(saved)
    assert (before.messages,before.decisions,before.collection_runs)==(after.messages,after.decisions,after.collection_runs)
    d=dialog();d.show();app.processEvents();d.begin(Event());d.finish(value,after.collection_runs,after.collection_backup);app.processEvents()
    assert result(d).count('создание резервной копии')==1
    assert 'Обновление сообщений не запускалось' in result(d)
    assert not d.findChild(QLabel,'refreshRequestError').isVisible()
    d.reject()


def test_native_auto_grow_near_bottom_keeps_whole_frame_and_global_buttons_on_screen(app):
    from PySide6.QtCore import QRect
    old=R(1,'01','03');current=R(2,'04','06')
    d=dialog([old]);d.show();app.processEvents()
    available=d.screen().availableGeometry()
    d.move(available.left()+20,available.bottom()-d.frameGeometry().height()+1);app.processEvents()
    assert available.contains(d.frameGeometry())
    d.begin(Event());value=RefreshResult('incomplete',P,((P.requested_from,P.requested_to),),{'inserted':1},run_id=2)
    d.finish(value,[old,current],dict(state='backup_required',unbacked_run_ids=(2,)));app.processEvents()
    assert available.contains(d.frameGeometry())
    for name in ('startMessageRefresh','cancelMessageRefresh'):
        button=d.findChild(QPushButton,name)
        assert available.contains(QRect(button.mapToGlobal(QPoint()),button.size()))
    d.reject()


def test_screen_offset_supports_negative_desktop_coordinates():
    from PySide6.QtCore import QRect
    from max_logistics_collector.refresh_dialog import _screen_offset
    assert _screen_offset(QRect(-200,800,660,577),QRect(-1920,0,1920,1040))==(-460,-337)
    assert _screen_offset(QRect(-1900,20,660,315),QRect(-1920,0,1920,1040))==(0,0)
    assert _screen_offset(QRect(20,-50,660,315),QRect(0,-1040,1920,1040))==(0,-265)

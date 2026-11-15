"""Native Windows Qt UX scenarios; no browser or live source."""
from datetime import UTC,date,datetime,timedelta
from types import SimpleNamespace
from threading import Event
import json

import pytest
from PySide6.QtCore import QDate,Qt
from PySide6.QtWidgets import QLabel,QPushButton,QDateEdit,QComboBox,QPlainTextEdit,QDialog
from PySide6.QtTest import QTest

from max_logistics_collector.refresh_dialog import request_dialog
from max_logistics_collector.refresh_presentation import history
from max_logistics_collector.refresh_state import ZONE,ZONE_NAME,MARKER,selected_period
from max_logistics_collector.message_refresh import RefreshResult,execute,Batch
from max_logistics_collector.storage import RequestedPeriod
from tests.test_message_refresh import Script,obs
from tests.test_message_refresh_qt import app,wait
from tests.offline_fixture import SCOPE

NOW=datetime(2026,11,15,12,34,56,tzinfo=ZONE)
def run(i,left,right,*,result='success',checked=None,counts=None):
    period=RequestedPeriod(left,right)
    checked=checked if checked is not None else ((period.requested_from,period.requested_to),) if result=='success' else ()
    info=dict(format=MARKER,mode='selected',zone=ZONE_NAME,result=result,
              checked=[(a.isoformat(),b.isoformat()) for a,b in checked],counts=counts or {},errors=[])
    return SimpleNamespace(id=i,source_system=SCOPE.source_system,identity_namespace=SCOPE.identity_namespace,
        chat_id=SCOPE.chat_id,adapter='browser',requested_from=period.requested_from,requested_to=period.requested_to,
        finished_at=NOW+timedelta(minutes=i),status='succeeded' if result in ('success','incomplete') else 'failed',
        coverage_status='complete' if result=='success' else 'partial' if checked else 'unknown',coverage_reason=json.dumps(info))
def R(i,a,b,**kw):return run(i,'2026-11-'+a+'T00:00+03:00','2026-11-'+b+'T00:00+03:00',**kw)
def dialog(runs=(),**kw):return request_dialog(None,runs,Script([]),clock=lambda:NOW,**kw)
def text(d,name):return d.findChild(QLabel,name).text()
def click(d,name):d.findChild(QPushButton,name).click()


@pytest.mark.parametrize('today,first',[(date(2026,11,15),date(2026,11,6)),(date(2026,3,1),date(2026,2,20)),
    (date(2028,3,1),date(2028,2,21)),(date(2027,1,1),date(2026,12,23))])
def test_native_default_ten_days_every_open_and_calendar_boundaries(app,today,first):
    clock=lambda:datetime(today.year,today.month,today.day,12,34,56,tzinfo=ZONE)
    for _ in range(2):
        d=request_dialog(None,(),Script([]),clock=clock);d.show();app.processEvents()
        a=d.findChild(QDateEdit,'messageDateFrom');b=d.findChild(QDateEdit,'messageDateTo')
        assert (a.date().toPython(),b.date().toPython())==(first,today)
        assert b.maximumDate().toPython()==today
        assert text(d,'refreshHistory')=='Сообщения ещё не обновлялись успешно'
        assert not text(d,'refreshCurrentCounts') and not d.findChild(QPlainTextEdit,'refreshResult').isVisible()
        a.setDate(QDate(today.year,today.month,today.day));d.reject()


@pytest.mark.parametrize('past',[False,True])
def test_native_inclusive_short_preview_and_exact_cutoff_no_hidden_overlap(app,past):
    d=dialog();d.show();app.processEvents()
    if past:
        d.findChild(QDateEdit,'messageDateFrom').setDate(QDate(2026,11,1))
        d.findChild(QDateEdit,'messageDateTo').setDate(QDate(2026,11,2))
    preview=text(d,'refreshInterval')
    assert ('Сегодня - до момента запуска' in preview)==(not past)
    assert not any(s in preview for s in ('Фактический','не включая','12:34:56'))
    click(d,'startMessageRefresh')
    assert d.mode=='selected'
    assert d.period==selected_period(date(2026,11,1) if past else date(2026,11,6),date(2026,11,2) if past else NOW.date(),NOW)


@pytest.mark.parametrize('outcome,status',[('error','Последняя попытка завершилась с ошибкой'),
    ('cancelled','Обновление отменено'),('incomplete','Обновление выполнено частично')])
def test_native_success_history_survives_later_failure_without_old_counters(app,outcome,status):
    runs=[R(1,'01','03',counts={'inserted':17}),R(2,'04','06'),R(3,'07','09',result=outcome)]
    d=dialog(runs);d.show();app.processEvents()
    assert 'Проверенный период: 04.11.2026 - 05.11.2026' in text(d,'refreshHistory')
    assert 'Предыдущий проверенный период: 01.11.2026 - 02.11.2026' in text(d,'refreshHistory')
    assert '12:36' in text(d,'refreshHistory') and '12:36:56' not in text(d,'refreshHistory')
    assert text(d,'refreshLastAttempt')==status
    assert text(d,'refreshCurrentCounts')==''
    assert not d.findChild(QPlainTextEdit,'refreshResult').isVisible()
    d.reject()


def test_native_one_success_hides_previous_and_older_failure_status(app):
    d=dialog([R(1,'01','02',result='error'),R(2,'03','05')]);d.show();app.processEvents()
    assert 'Предыдущий' not in text(d,'refreshHistory') and not text(d,'refreshLastAttempt')
    d.reject()


def test_native_all_coverage_gaps_overlap_adjacency_and_fill_not_just_last_two(app):
    runs=[R(1,'01','03'),R(2,'05','07'),R(3,'09','11'),R(4,'10','12'),R(5,'12','13')]
    called=[];d=dialog(runs,on_start=lambda d:called.append(d.period));d.show();app.processEvents()
    picker=d.findChild(QComboBox,'refreshGapPicker')
    assert picker.count()==2 and picker.isVisible()
    for index,expected in enumerate([(date(2026,11,3),date(2026,11,4)),(date(2026,11,7),date(2026,11,8))]):
        picker.setCurrentIndex(index);click(d,'chooseRefreshGap')
        assert (d.findChild(QDateEdit,'messageDateFrom').date().toPython(),d.findChild(QDateEdit,'messageDateTo').date().toPython())==expected
        assert not called and not d.busy
    assert '#b42318' in d.findChild(QLabel,'refreshGapWarning').styleSheet()
    d.render_history(runs+[R(6,'03','05')],None)
    assert picker.count()==1 and '07.11.2026 - 08.11.2026' in text(d,'refreshGapWarning')
    d.render_history(runs+[R(6,'03','05'),R(7,'07','09')],None)
    assert not d.findChild(QPushButton,'chooseRefreshGap').isVisible()
    assert history(runs+[R(6,'03','05'),R(7,'07','09')],SCOPE)['gaps']==()
    d.reject()


def test_native_partial_day_gap_is_not_whole_day_and_partial_proof_counts(app):
    a=datetime(2026,11,3,10,tzinfo=ZONE);b=datetime(2026,11,3,12,tzinfo=ZONE)
    runs=[run(1,'2026-11-01T00:00+03:00',a),run(2,b,'2026-11-05T00:00+03:00')]
    d=dialog(runs);d.show();app.processEvents()
    assert 'часть' in text(d,'refreshGapWarning')
    click(d,'chooseRefreshGap')
    assert all(e.date().toPython()==date(2026,11,3) for e in d.findChildren(QDateEdit))
    proof=R(3,'03','04',result='incomplete',checked=((a,b),))
    d.render_history(runs+[proof],None)
    assert not d.findChild(QPushButton,'chooseRefreshGap').isVisible()
    d.reject()


@pytest.mark.parametrize('outcome',['success','incomplete','cancelled','error'])
def test_native_current_result_russian_counters_no_technical_codes_then_reopen_clears(app,outcome):
    d=dialog([R(1,'01','03')]);d.show();app.processEvents();d.begin(Event())
    period=RequestedPeriod('2026-11-05T00:00+03:00','2026-11-08T00:00+03:00')
    value=RefreshResult(outcome,period,((period.requested_from,period.requested_to),) if outcome=='success' else (),
                        {'inserted':2,'updated':1,'no_change':3},('private_error_code',) if outcome!='success' else (),read_errors=1)
    runs=[R(1,'01','03'),R(2,'05','08',result=outcome)]
    d.finish(value,runs,None);app.processEvents()
    output=d.findChild(QPlainTextEdit,'refreshResult').toPlainText()
    assert 'Новых сообщений: 2' in output and 'Изменённых сообщений: 1' in output
    assert 'Сообщений без изменений: 3' in output and 'Сообщений с ошибкой чтения: 1' in output
    assert not any(v in output for v in ('inserted','no_change','private_error_code','00:00:00','не включая'))
    assert ('Проверенный период:' in output)==(outcome=='success')
    assert d.findChild(QPushButton,'cancelMessageRefresh').text()=='Закрыть'
    d.reject();new=dialog(runs);new.show();app.processEvents()
    assert not text(new,'refreshCurrentCounts') and not new.findChild(QPlainTextEdit,'refreshResult').isVisible()
    new.reject()


def test_native_authoritative_empty_vs_unknown_and_escape_focus_screen(app):
    d=dialog();d.show();app.processEvents();d.begin(Event())
    p=RequestedPeriod('2026-11-01T00:00+03:00','2026-11-02T00:00+03:00')
    d.finish(RefreshResult('success',p,((p.requested_from,p.requested_to),),read_errors=0),[],None)
    result=d.findChild(QPlainTextEdit,'refreshResult')
    assert 'Сообщений за выбранный период не найдено' in result.toPlainText()
    assert 'Новых сообщений: 0' not in result.toPlainText()
    d.begin(Event());d.reject();assert d.isVisible() and d.cancel_event.is_set()
    d.finish(RefreshResult('incomplete',p,errors=('source_not_exhaustive',)),[],None)
    assert 'не найдено' not in result.toPlainText() and 'число сообщений с ошибкой чтения не установлено' in result.toPlainText()
    assert d.screen().availableGeometry().contains(d.frameGeometry())
    close=d.findChild(QPushButton,'cancelMessageRefresh');close.setFocus();assert close.hasFocus()
    QTest.keyClick(d,Qt.Key.Key_Escape);app.processEvents();assert not d.isVisible()


def test_real_worker_same_dialog_update_history_and_gap_fill(app,tmp_path):
    from tests.statistics_exclusion_fixture import prepare_workspace
    from max_logistics_collector.flight_corrections import CorrectionSession
    from max_logistics_collector.offline_desktop import make_window
    saved=prepare_workspace(tmp_path/'ux')
    p1=RequestedPeriod('2026-11-01T00:00+03:00','2026-11-03T00:00+03:00')
    p2=RequestedPeriod('2026-11-05T00:00+03:00','2026-11-07T00:00+03:00')
    for p in (p1,p2):assert execute(saved,Script([Batch(checked=((p.requested_from,p.requested_to),))]),p).status=='success'
    with CorrectionSession(saved,ui_offset='+03:00') as controller:
        source=Script([]);window=make_window(controller.projection(),controller,refresh_source=source);window.show()
        assert not window.findChild(QPushButton,'refreshDetailsButton')
        snap=controller.saved_snapshot();d=request_dialog(window,snap.collection_runs,source,clock=lambda:NOW)
        d.show();app.processEvents();click(d,'chooseRefreshGap')
        a=d.findChild(QDateEdit,'messageDateFrom').date().toPython();b=d.findChild(QDateEdit,'messageDateTo').date().toPython()
        p=selected_period(a,b,NOW);workspace=controller.workspace
        window.launch_refresh(lambda cancel,progress:execute(workspace,Script([Batch((obs(),),((p.requested_from,p.requested_to),))]),p,cancel=cancel,progress=progress),dialog=d)
        assert window._refresh_job[2] is d and d.busy and not window.export_button.isEnabled()
        wait(app,lambda:not window.refresh_busy);app.processEvents()
        assert d.isVisible() and not d.busy
        assert 'Обновление завершено' in d.findChild(QPlainTextEdit,'refreshResult').toPlainText()
        assert 'Новых сообщений: 1' in d.findChild(QPlainTextEdit,'refreshResult').toPlainText()
        assert not d.findChild(QPushButton,'chooseRefreshGap').isVisible()
        assert 'Проверенный период: 03.11.2026 - 04.11.2026' in text(d,'refreshHistory')
        assert window.export_button.isEnabled()
        d.reject();window.close();app.processEvents()


def test_confirmed_read_error_metric_does_not_claim_empty_success(tmp_path):
    from dataclasses import replace
    from tests.statistics_exclusion_fixture import prepare_workspace
    from max_logistics_collector.storage import TextReading
    saved=prepare_workspace(tmp_path/'read-error')
    p=RequestedPeriod('2026-11-01T00:00+03:00','2026-11-13T00:00+03:00')
    broken=replace(obs(),text=TextReading('absent',None))
    result=execute(saved,Script([Batch((broken,),((p.requested_from,p.requested_to),))]),p)
    assert result.status=='incomplete' and result.read_errors==1 and result.checked==()


def test_native_partial_checked_labels_and_many_gaps_stay_scrollable(app):
    runs=[R(i,str(i*2-1).zfill(2),str(i*2).zfill(2)) for i in range(1,7)]
    d=dialog(runs);d.show();app.processEvents();d.begin(Event())
    p=RequestedPeriod('2026-11-01T00:00+03:00','2026-11-14T00:00+03:00')
    checked=((datetime(2026,11,1,12,tzinfo=ZONE),datetime(2026,11,2,10,tzinfo=ZONE)),)
    value=RefreshResult('incomplete',p,checked,{'updated':1},('private',),read_errors=0)
    d.finish(value,runs,None);app.processEvents()
    result=d.findChild(QPlainTextEdit,'refreshResult')
    assert 'проверена часть указанного периода' in result.toPlainText()
    assert 'Проверенный период:' not in result.toPlainText()
    assert d.findChild(QComboBox,'refreshGapPicker').count()==5
    d.resize(610,430);app.processEvents()
    from PySide6.QtWidgets import QScrollArea
    area=d.findChild(QScrollArea)
    assert area.verticalScrollBar().maximum()>0
    for name in ('startMessageRefresh','cancelMessageRefresh'):
        button=d.findChild(QPushButton,name)
        assert button.isVisible() and d.rect().contains(button.geometry())
    d.reject()


def test_native_no_source_history_backup_retry_and_readonly_window_remain_accessible(app,tmp_path,monkeypatch):
    from PySide6.QtCore import QTimer
    from tests.statistics_exclusion_fixture import prepare_workspace
    from tests.test_refresh_audit_fixes import fault_after_success
    from max_logistics_collector.flight_corrections import CorrectionSession,project_snapshot
    from max_logistics_collector.offline_desktop import make_window
    from max_logistics_collector.offline_snapshot import read_saved
    saved=prepare_workspace(tmp_path/'no-source');fault_after_success(saved,monkeypatch)
    seen=[]
    with CorrectionSession(saved,ui_offset='+03:00') as controller:
        window=make_window(controller.projection(),controller);window.show()
        assert window.refresh_source is None and window.refresh_button.isEnabled()
        def inspect():
            d=window.findChild(QDialog,'messageRefreshRequest')
            try:
                assert d and d.isVisible()
                assert not d.findChild(QPushButton,'startMessageRefresh').isEnabled()
                retry=next(b for b in d.findChildren(QPushButton) if b.text()=='Повторить резервное копирование')
                retry.click();wait(app,lambda:not window.refresh_busy)
                assert not d.busy and d.isVisible()
                assert not d.findChild(QPushButton,'startMessageRefresh').isEnabled()
                assert 'источник обновления не настроен' in text(d,'refreshRequestError')
                assert not any(b.text()=='Повторить резервное копирование' and b.isVisible() for b in d.findChildren(QPushButton))
                seen.append(True)
            finally:
                if d:d.reject()
        QTimer.singleShot(0,inspect);window.refresh_button.click();assert seen
        window.close();app.processEvents()
    snapshot=read_saved(saved)
    window=make_window(project_snapshot(snapshot,ui_offset='+03:00'),snapshot_loader=lambda:read_saved(saved))
    window.show();assert window.refresh_button.isEnabled()
    def readonly():
        d=window.findChild(QDialog,'messageRefreshRequest')
        try:
            assert d and 'Проверенный период:' in text(d,'refreshHistory')
            assert not d.findChild(QPushButton,'startMessageRefresh').isEnabled()
            assert not any('резервное копирование' in b.text() for b in d.findChildren(QPushButton))
            seen.append(True)
        finally:
            if d:d.reject()
    QTimer.singleShot(0,readonly);window.refresh_button.click();assert len(seen)==2
    window.close();app.processEvents()


def test_native_no_source_multiple_scopes_do_not_invent_history_or_gaps(app):
    from copy import copy
    first=R(1,'01','03');other=copy(R(2,'05','07'));other.chat_id='OTHER-SYNTHETIC'
    d=request_dialog(None,[first,other],None,clock=lambda:NOW);d.show();app.processEvents()
    assert 'нескольких областей' in text(d,'refreshHistory')
    assert not d.findChild(QPushButton,'chooseRefreshGap').isVisible()
    assert not d.findChild(QPushButton,'startMessageRefresh').isEnabled()
    d.reject()


def test_native_initial_copy_retry_confirms_existing_b5_receipt_before_success(app,tmp_path):
    from tests.statistics_exclusion_fixture import prepare_workspace
    from max_logistics_collector.desktop_workspace import create_copy
    from max_logistics_collector.flight_corrections import CorrectionSession
    from max_logistics_collector.offline_desktop import make_window
    from max_logistics_collector.message_refresh import retry_backup
    from max_logistics_collector.offline_snapshot import read_saved
    original=prepare_workspace(tmp_path/'original')
    p=RequestedPeriod('2026-11-01T00:00+03:00','2026-11-13T00:00+03:00')
    assert execute(original,Script([Batch(checked=((p.requested_from,p.requested_to),))]),p).status=='success'
    copied=create_copy(original/'messages.sqlite3',tmp_path/'copy')
    before=read_saved(copied)
    assert before.collection_backup['state']=='initial_required'
    with CorrectionSession(copied,ui_offset='+03:00') as controller:
        window=make_window(controller.projection(),controller,refresh_source=Script([]));window.show()
        snap=controller.saved_snapshot();d=request_dialog(window,snap.collection_runs,Script([]),backup_state=snap.collection_backup)
        d.show();app.processEvents()
        assert not d.findChild(QPushButton,'startMessageRefresh').isEnabled()
        window.launch_refresh(lambda cancel,progress:retry_backup(copied,cancel=cancel,progress=progress),dialog=d)
        wait(app,lambda:not window.refresh_busy);app.processEvents()
        assert window.last_refresh_result.status=='success'
        assert d.findChild(QPushButton,'startMessageRefresh').isEnabled()
        assert 'Проверенный период:' in text(d,'refreshHistory')
        d.reject();window.close();app.processEvents()
    after=read_saved(copied)
    assert after.collection_backup['state']=='ready'
    assert (before.messages,before.decisions,before.collection_runs)==(after.messages,after.decisions,after.collection_runs)

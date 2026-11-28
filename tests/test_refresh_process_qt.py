import time
import pytest
pytest.importorskip('PySide6')
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QWidget,QApplication
from tests.test_refresh_process import source,fault,PERIOD
from max_logistics_collector.synthetic_demo import prepare_workspace
from max_logistics_collector.refresh_dialog import request_dialog,start_job
from max_logistics_collector.message_refresh import execute


def test_plain_progress_callback_is_delivered_on_gui_thread_without_cross_thread_widget_writes():
    from threading import get_ident
    from max_logistics_collector.message_refresh import RefreshResult
    app=QApplication.instance() or QApplication([])
    parent=QWidget();dialog=request_dialog(parent,(),None)
    ids={'gui':get_ident(),'progress':[],'finished':[]}
    # Record only: this test fails safely on the former implementation instead
    # of itself writing QWidget state from the wrong thread.
    def progress(value):ids['progress'].append(get_ident())
    def operation(cancel,callback):
        ids['operation']=get_ident();callback(dict(stage='Synthetic progress',counts={}))
        return RefreshResult('success',None)
    def finish(value):ids['finished'].append(get_ident());dialog.finish(value,(),None)
    dialog.progress=progress
    job=start_job(parent,operation,finish,dialog=dialog)
    until=time.monotonic()+10
    while not ids['finished'] and time.monotonic()<until:app.processEvents();time.sleep(.005)
    assert ids['operation']!=ids['gui']
    assert ids['progress']==ids['finished']==[ids['gui']]
    assert len(job)==4 and parent._refresh_delivery is None
    parent.close();dialog.close();app.processEvents()

def test_windows_qt_stays_responsive_during_worker_hang_and_recovery(tmp_path):
    app=QApplication.instance() or QApplication([])
    assert app.platformName()=='windows'
    s=source(tmp_path,fault('after'));w=prepare_workspace(tmp_path/'data')
    parent=QWidget();parent.show();dialog=request_dialog(parent,(),s)
    ticks=[];stages=[];done=[]
    timer=QTimer(parent);timer.setInterval(20);timer.timeout.connect(lambda:ticks.append(time.monotonic()));timer.start()
    original=dialog.progress
    def progress(value):stages.append(value['stage']);original(value)
    dialog.progress=progress
    def finish(r):done.append(r);dialog.finish(r,(),None)
    start_job(parent,lambda cancel,callback:execute(w,s,PERIOD,cancel=cancel,progress=callback),finish,dialog=dialog)
    deadline=time.monotonic()+40
    while not done and time.monotonic()<deadline:app.processEvents();time.sleep(.005)
    if not done:
        parent._refresh_job[3].set()
        until=time.monotonic()+8
        while not done and time.monotonic()<until:app.processEvents();time.sleep(.005)
    assert done and done[0].status=='success'
    assert len(ticks)>20 and max(b-a for a,b in zip(ticks,ticks[1:]))<1
    assert any('Восстанавливаем соединение с MAX. Попытка 1 из 3'==stage for stage in stages)
    dialog.grab().save(str(tmp_path/'qt-recovery-result.png'))
    dialog.reject();parent.close();app.processEvents()


def test_legacy_diagnostic_attribute_cannot_lock_user_dates_or_override_selection(tmp_path):
    from datetime import UTC,datetime,date
    from PySide6.QtCore import QDate
    from PySide6.QtWidgets import QLabel,QPushButton,QDateEdit
    from max_logistics_collector.storage import RequestedPeriod
    app=QApplication.instance() or QApplication([])
    s=source(tmp_path,fault('after'));s.diagnostic_period=PERIOD
    now=datetime(2026,11,17,9,12,34,tzinfo=UTC)
    d=request_dialog(None,(),s,clock=lambda:now);d.show();app.processEvents()
    left=d.findChild(QDateEdit,'messageDateFrom');right=d.findChild(QDateEdit,'messageDateTo')
    assert (left.date().toPython(),right.date().toPython())==(date(2026,11,8),date(2026,11,17))
    assert d.findChild(QLabel,'refreshDiagnosticInterval') is None
    for editor in (left,right):
        assert editor.minimumDate()<QDate(2026,11,1)
        assert editor.maximumDate()==editor.calendarWidget().maximumDate()==QDate(2026,11,17)
        assert editor.calendarWidget().minimumDate()<QDate(2026,11,1)
    left.setDate(QDate(2026,11,4));right.setDate(QDate(2026,11,7))
    assert d.findChild(QLabel,'refreshInterval').text()=='Будут проверены сообщения с 04.11.2026 по 07.11.2026 включительно'
    d.findChild(QPushButton,'startMessageRefresh').click()
    assert d.period==RequestedPeriod('2026-11-04T00:00:00+03:00','2026-11-08T00:00:00+03:00')
    d.close();app.processEvents()


def test_user_dates_error_and_today_cutoff_are_recomputed_at_click(tmp_path):
    from datetime import UTC,datetime
    from PySide6.QtCore import QDate
    from PySide6.QtWidgets import QLabel,QPushButton,QDateEdit
    from max_logistics_collector.storage import RequestedPeriod
    app=QApplication.instance() or QApplication([]);s=source(tmp_path,{})
    now=[datetime(2026,11,17,9,12,34,tzinfo=UTC)]
    d=request_dialog(None,(),s,clock=lambda:now[0]);d.show();app.processEvents()
    left=d.findChild(QDateEdit,'messageDateFrom');right=d.findChild(QDateEdit,'messageDateTo')
    left.setDate(QDate(2026,11,17));right.setDate(QDate(2026,11,16))
    button=d.findChild(QPushButton,'startMessageRefresh')
    assert not button.isEnabled() and 'Дата начала позже даты окончания' in d.findChild(QLabel,'refreshRequestError').text()
    button.click();assert d.period is None
    right.setDate(QDate(2026,11,17));left.setDate(QDate(2026,11,16))
    now[0]=datetime(2026,11,17,9,16,45,tzinfo=UTC)
    button.click()
    assert d.period==RequestedPeriod('2026-11-16T00:00:00+03:00',now[0])
    d.close();app.processEvents()


@pytest.mark.parametrize('cleanup_fails', [False, True])
def test_window_keeps_stale_rows_read_only_when_reopen_digest_changes(tmp_path, monkeypatch, cleanup_fails):
    from dataclasses import replace
    from max_logistics_collector import correction_dialog, offline_desktop as desktop
    from max_logistics_collector.flight_corrections import CorrectionSession
    from max_logistics_collector.message_refresh import RefreshResult
    from tests.statistics_exclusion_fixture import prepare_workspace as sample

    app = QApplication.instance() or QApplication([])
    workspace = sample(tmp_path / 'saved')
    controller = CorrectionSession(workspace, ui_offset='+03:00')
    window = desktop.make_window(controller.projection(), controller)
    dialog = request_dialog(window, (), None)
    original_close = CorrectionSession.close
    close_failures = []

    def close(candidate):
        original_close(candidate)
        if cleanup_fails and candidate is not controller and not close_failures:
            from max_logistics_collector.managed import ManagedCleanupError
            close_failures.append(True)
            raise ManagedCleanupError('Synthetic cleanup failure')

    monkeypatch.setattr(CorrectionSession, 'close', close)
    original_read = desktop.read_saved
    monkeypatch.setattr(desktop, 'read_saved', lambda *args: replace(original_read(*args), sha256='0'*64))
    original_finish = dialog.finish
    statuses = []

    def finish(*args, **kwargs):
        statuses.append(kwargs.get('safe', True))
        return original_finish(*args, **kwargs)

    dialog.finish = finish
    opened = []
    monkeypatch.setattr(correction_dialog, 'make_dialog', lambda *a, **kw: opened.append(a))
    window.launch_refresh(lambda *args: RefreshResult('success', None), dialog=dialog)
    deadline = time.monotonic() + 30
    while not statuses and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.005)
    assert statuses == [False]
    assert not window.refresh_busy
    assert bool(close_failures) is cleanup_fails
    assert ('Завершение работы с хранилищем не подтверждено' in window.freshness_label.text()) is cleanup_fails
    window.tabs.setCurrentIndex(1)
    assert window.tables[1].rowCount()
    window.tables[1].selectRow(0)
    assert not window.correct_button.isEnabled()
    assert not window.add_terminal_button.isEnabled()
    assert not window.export_button.isEnabled()
    assert not window.refresh_button.isEnabled()
    window.open_decision(False)
    window.open_exclusion(False)
    window.add_unknown_terminal()
    assert opened == []
    assert window._reopened_controller is None
    with CorrectionSession(workspace, ui_offset='+03:00') as fresh:
        assert not fresh.closed
    dialog.reject()
    window.close()
    app.processEvents()


def test_window_prepares_verified_saved_view_off_gui_thread_and_reuses_it(tmp_path,monkeypatch):
    from threading import get_ident
    import max_logistics_collector.offline_desktop as desktop
    from max_logistics_collector.flight_corrections import CorrectionSession
    from max_logistics_collector.message_refresh import RefreshResult
    from max_logistics_collector.desktop_workspace import digest
    app=QApplication.instance() or QApplication([]);w=prepare_workspace(tmp_path/'data')
    controller=CorrectionSession(w,ui_offset='+03:00')
    window=desktop.make_window(controller.projection(),controller=controller)
    window.show();dialog=request_dialog(window,(),None);dialog.show()
    gui=get_ident();reads=[];original=desktop.read_saved;finished=[];ticks=[]
    def read(*args):
        reads.append(get_ident());time.sleep(1.1);return original(*args)
    monkeypatch.setattr(desktop,'read_saved',read)
    finish=dialog.finish
    def done(*args,**kwargs):finished.append(True);return finish(*args,**kwargs)
    dialog.finish=done
    timer=QTimer(window);timer.setInterval(20);timer.timeout.connect(lambda:ticks.append(time.monotonic()));timer.start()
    window.launch_refresh(lambda *args:RefreshResult('success',None),dialog=dialog)
    deadline=time.monotonic()+30
    while not finished and time.monotonic()<deadline:app.processEvents();time.sleep(.005)
    assert finished and reads and reads==[reads[0]] and reads[0]!=gui
    assert max(b-a for a,b in zip(ticks,ticks[1:]))<2
    assert not window.refresh_busy and window.refresh_button.isEnabled()
    dialog.reject();window.close();app.processEvents()

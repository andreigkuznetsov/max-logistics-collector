"""Native Qt request/worker lifecycle; synthetic data, no live MAX."""
from contextlib import contextmanager
from datetime import UTC,datetime,date
from threading import Event
import json
import time

import pytest

from max_logistics_collector.refresh_dialog import request_dialog
from max_logistics_collector.message_refresh import execute,Batch
from max_logistics_collector.refresh_state import ZONE
from max_logistics_collector.refresh_sources import SyntheticSource
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.desktop_workspace import digest
from tests.test_message_refresh import Script,P,obs
from tests.statistics_exclusion_fixture import prepare_workspace
from tests.offline_fixture import SCOPE


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    from max_logistics_collector.application_ui import configure_application
    app=QApplication.instance() or QApplication([]);configure_application()
    assert app.platformName()=='windows'
    return app


def wait(app,predicate,timeout=30):
    deadline=time.monotonic()+timeout
    while not predicate() and time.monotonic()<deadline:
        app.processEvents();time.sleep(.01)
    assert predicate()


def test_first_request_defaults_message_dates_inclusive_preview_cancel_no_write(app,tmp_path):
    from PySide6.QtWidgets import QDateEdit,QRadioButton,QPushButton,QLabel
    from PySide6.QtCore import QDate
    saved=prepare_workspace(tmp_path/'request')
    before=digest(saved/'messages.sqlite3')
    source=Script([])
    fixed=lambda:datetime(2026,11,15,10,15,30,tzinfo=UTC)
    dialog=request_dialog(None,(),source,clock=fixed);dialog.show();app.processEvents()
    assert not dialog.findChildren(QRadioButton)
    left=dialog.findChild(QDateEdit,'messageDateFrom');right=dialog.findChild(QDateEdit,'messageDateTo')
    assert left.date().toPython()==date(2026,11,6) and right.date().toPython()==date(2026,11,15)
    assert right.maximumDate().toPython()==date(2026,11,15)
    text=dialog.findChild(QLabel,'refreshInterval').text()
    assert text=='Будут проверены сообщения с 06.11.2026 по 15.11.2026 включительно'
    assert '13:15:30' not in text
    left.setDate(QDate(2026,11,15));right.setDate(QDate(2026,11,14));app.processEvents()
    assert not dialog.findChild(QPushButton,'startMessageRefresh').isEnabled()
    assert dialog.findChild(QLabel,'refreshRequestError').text()
    dialog.reject();assert digest(saved/'messages.sqlite3')==before and dialog.period is None


def test_request_confirm_freezes_cutoff_and_disconnected_normal_preview(app):
    from PySide6.QtWidgets import QDateEdit,QPushButton
    fixed=lambda:datetime(2026,11,15,10,15,30,tzinfo=UTC)
    dialog=request_dialog(None,(),Script([]),clock=fixed)
    dialog.findChild(QPushButton,'startMessageRefresh').click()
    assert dialog.mode=='selected' and dialog.period.requested_to==fixed()
    assert dialog.period.requested_from.astimezone(ZONE).date()==date(2026,11,6)


def test_today_at_exact_midnight_is_empty_and_disabled_without_qt_exception(app):
    from PySide6.QtWidgets import QDateEdit,QPushButton,QLabel
    from PySide6.QtCore import QDate
    fixed=lambda:datetime(2026,11,14,21,tzinfo=UTC)
    dialog=request_dialog(None,(),Script([]),clock=fixed)
    for editor in dialog.findChildren(QDateEdit):editor.setDate(QDate(2026,11,15))
    assert not dialog.findChild(QPushButton,'startMessageRefresh').isEnabled()
    assert dialog.findChild(QLabel,'refreshRequestError').text()
    dialog.reject()


def test_worker_responsive_conflicts_blocked_reload_keeps_search_tab_and_export(app,tmp_path,monkeypatch):
    from PySide6.QtCore import QTimer
    from max_logistics_collector.offline_desktop import make_window
    import max_logistics_collector.excel_dialog as excel
    saved=prepare_workspace(tmp_path/'worker')
    class Slow(Script):
        @contextmanager
        def open(self,period,cancel,progress):
            # Main timer must keep running while only this worker waits.
            Event().wait(.25)
            yield iter([Batch((obs(),),((P.requested_from,P.requested_to),))])
    with CorrectionSession(saved,ui_offset='+03:00') as controller:
        seen=[]
        monkeypatch.setattr(excel,'export_current',lambda parent,loader,**kw:seen.append(loader()))
        window=make_window(controller.projection(),controller,refresh_source=Slow([]))
        window.show();window.tabs.setCurrentIndex(1);window.search.setText('0311')
        beats=[];timer=QTimer();timer.setInterval(10);timer.timeout.connect(lambda:beats.append(1));timer.start()
        workspace=controller.workspace;source=window.refresh_source
        window.launch_refresh(lambda cancel,progress:execute(workspace,source,P,cancel=cancel,progress=progress))
        assert window.refresh_busy and not window.export_button.isEnabled() and not window.catalog_button.isEnabled()
        assert not window.refresh_button.isEnabled() and not window.exclude_button.isEnabled()
        wait(app,lambda:not window.refresh_busy)
        timer.stop()
        assert len(beats)>3 and window.last_refresh_result.status=='success'
        assert window.tabs.currentIndex()==1 and window.search.text()=='0311'
        assert window.export_button.isEnabled()
        window.export_button.click()
        assert seen and any(r.source_message_id=='NEW' for r in seen[0].messages)
        assert 'Нет подтверждённого успешного обновления' not in window.freshness_label.text()
        assert window.windowIcon().isNull() is False
        window.close();app.processEvents()


def test_cancel_worker_and_close_request_do_not_destroy_running_thread(app,tmp_path):
    from max_logistics_collector.offline_desktop import make_window
    from max_logistics_collector.message_refresh import RefreshCancelled
    saved=prepare_workspace(tmp_path/'cancel')
    entered=Event()
    class Cancellable(Script):
        @contextmanager
        def open(self,period,cancel,progress):
            entered.set();assert cancel.wait(10)
            raise RefreshCancelled()
            yield
    with CorrectionSession(saved) as controller:
        window=make_window(controller.projection(),controller,refresh_source=Cancellable([]));window.show()
        workspace=controller.workspace;source=window.refresh_source
        window.launch_refresh(lambda cancel,progress:execute(workspace,source,P,cancel=cancel,progress=progress))
        wait(app,entered.is_set)
        window.close();assert window.isVisible()
        wait(app,lambda:not window.refresh_busy)
        assert window.last_refresh_result.status=='cancelled'
        assert window.export_button.isEnabled() and window.freshness_label.palette()
        assert 'отмен' in window.freshness_label.text().lower()
        window.close();app.processEvents()


@pytest.mark.parametrize('pending_close', [False, True], ids=['fallback-closed', 'gate-retained'])
def test_initial_close_failure_offers_only_view_and_explicit_cleanup(app, tmp_path, monkeypatch, pending_close):
    import sqlite3

    from PySide6.QtCore import QDate
    from PySide6.QtWidgets import QDateEdit, QLabel, QPushButton
    from max_logistics_collector import correction_dialog, excel_dialog, managed, offline_desktop, terminal_desktop
    from max_logistics_collector.storage import StorageError
    from max_logistics_collector.storage.sqlite import Store

    saved = prepare_workspace(tmp_path / 'first-close')
    database = saved / 'messages.sqlite3'
    before = digest(database)
    before_pending = managed.pending_managed_closes()
    controller = CorrectionSession(saved, ui_offset='+03:00')

    def forbidden(*args, **kwargs):
        pytest.fail('Operation received the unavailable session')

    monkeypatch.setattr(excel_dialog, 'export_current', forbidden)
    monkeypatch.setattr(correction_dialog, 'make_dialog', forbidden)
    monkeypatch.setattr(terminal_desktop, 'make_directory_dialog', forbidden)
    monkeypatch.setattr(terminal_desktop, 'make_add_dialog', forbidden)
    source = Script([])
    window = offline_desktop.make_window(controller.projection(), controller, refresh_source=source)
    window.show()
    window.tabs.setCurrentIndex(1)
    table = window.tables[1]
    table.selectRow(0)
    assert window.correct_button.isEnabled()
    selected = window.selected_entry()
    rows = window.rows
    calls = []

    def fail_primary(store):
        calls.append('primary')
        raise sqlite3.OperationalError('synthetic primary close failure')

    real_final_close = managed._final_close

    def final_close(connection):
        calls.append('final')
        if pending_close:
            raise sqlite3.OperationalError('synthetic final close failure')
        real_final_close(connection)

    dialog = request_dialog(window, (), source, on_start=lambda dialog: window.launch_refresh(forbidden, dialog=dialog))
    dialog.show()
    start = dialog.findChild(QPushButton, 'startMessageRefresh')
    error = dialog.findChild(QLabel, 'refreshRequestError')
    assert start.isEnabled()
    try:
        with monkeypatch.context() as faults:
            faults.setattr(Store, 'close', fail_primary)
            faults.setattr(managed, '_final_close', final_close)
            start.click()
            assert calls == ['primary', 'final']
            assert not window.refresh_busy and window.last_refresh_result is None
            assert not hasattr(window, '_refresh_job')
            assert not dialog.busy and not start.isEnabled()
            assert dialog.cancel_button.isEnabled()
            assert error.isVisible() and 'Обновление не запущено' in error.text()
            assert 'Ошибка закрытия SQLite' in window.freshness_label.text()
            dialog.findChild(QDateEdit, 'messageDateFrom').setDate(QDate(2026, 11, 10))
            app.processEvents()
            assert not start.isEnabled() and 'Обновление не запущено' in error.text()
            assert window.rows is rows and window.selected_entry() == selected
            assert all(not button.isEnabled() for button in (
                window.refresh_button, window.export_button, window.catalog_button,
                window.correct_button, window.undo_button, window.exclude_button,
                window.undo_exclusion_button, window.add_terminal_button,
            ))
            window.search.setText(selected.number_text)
            window.search.clear()
            assert not window.correct_button.isEnabled()
            window.export_button.clicked.emit()
            window.open_catalog()
            window.open_decision(False)
            window.open_exclusion(False)
            window.add_unknown_terminal()
            assert not window.open_backups(window) and not window.can_login()
            window.open_refresh()
            window.launch_refresh(forbidden)
            with pytest.raises(StorageError, match='Managed Store is outside its lifetime'):
                with controller.store._write():
                    pytest.fail('A revoked Store offered a write transaction')
            owners = managed.pending_managed_closes()
            assert len(owners) == len(before_pending) + pending_close
            dialog.cancel_button.click()
            assert not dialog.isVisible() and window.isVisible()
            if pending_close:
                owner = next(owner for owner in owners if owner not in before_pending)
                assert not owner.released
                assert not window.close() and window.isVisible()
                assert calls == ['primary', 'final', 'final']
                assert owner in managed.pending_managed_closes() and not owner.released
                assert 'Закрытие SQLite не подтверждено' in window.freshness_label.text()
        assert window.close() and controller.closed
        assert managed.pending_managed_closes() == before_pending
        if pending_close:
            assert owner.released
        with CorrectionSession(saved) as reopened:
            assert reopened.active_database == database
        assert digest(database) == before
    finally:
        dialog.close()
        for owner in managed.pending_managed_closes():
            if owner not in before_pending:
                owner.retry_close()
        window.close()
        app.processEvents()

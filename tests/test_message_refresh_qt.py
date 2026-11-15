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
    assert not dialog.findChild(QRadioButton,'refreshNormal').isEnabled()
    assert dialog.findChild(QRadioButton,'refreshSelected').isChecked()
    left=dialog.findChild(QDateEdit,'messageDateFrom');right=dialog.findChild(QDateEdit,'messageDateTo')
    assert left.date().toPython()==date(2026,11,12) and right.date().toPython()==date(2026,11,15)
    assert right.maximumDate().toPython()==date(2026,11,15)
    text=dialog.findChild(QLabel,'refreshInterval').text()
    assert '12.11.2026 00:00:00' in text and '15.11.2026 13:15:30' in text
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
    assert dialog.period.requested_from.astimezone(ZONE).date()==date(2026,11,12)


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

"""Independent chat snapshot and unique-message refresh counters; no MAX."""
from datetime import date,datetime,UTC
from pathlib import Path
from contextlib import contextmanager
from copy import deepcopy
from threading import Event
import pytest
from max_logistics_collector.synthetic_demo import chat_fixture,prepare_workspace
from max_logistics_collector.refresh_sources import SyntheticSource,load_source
from max_logistics_collector.message_refresh import execute,Batch
from max_logistics_collector.refresh_state import selected_period,receipt,summarize
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.offline_snapshot import read_saved
from tests.test_message_refresh_qt import app

NOW=datetime(2026,11,15,18,tzinfo=UTC)
def full():return selected_period(date(2026,11,1),date(2026,11,15),NOW)
def counts(workspace):
    with CorrectionSession(workspace,ui_offset='+03:00') as session:
        p=session.projection();return (len(p.accepted),len(p.clarification),len(p.excluded),p.not_included)


def test_independent_seed_and_full_period_all_categories_repeat_preserves_decisions(tmp_path):
    saved=prepare_workspace(tmp_path/'whole')
    assert counts(saved)==(10,8,1,5)
    before=read_saved(saved)
    assert len(before.messages)==24 and len(before.decisions['history'])==2
    assert summarize(before.collection_runs,load_source(saved).scope)['last_success'] is None
    for _ in range(2):
        result=execute(saved,load_source(saved),full())
        assert result.status=='success' and result.messages_read==24
        assert result.message_counts=={'no_change':24} and result.read_errors==0
        after=read_saved(saved)
        assert len(after.messages)==24 and after.decisions==before.decisions
        assert [(m.id,m.current_version) for m in after.messages]==[(m.id,m.current_version) for m in before.messages]
        assert counts(saved)==(10,8,1,5)
    assert receipt(after.collection_runs[-1])['counts']=={'no_change':24}


@pytest.mark.parametrize('day,expected_ids',[(3,{'A1','A2','C2','C7','N2'}),(2,set())])
def test_narrow_and_authoritative_empty_day(tmp_path,day,expected_ids):
    saved=prepare_workspace(tmp_path/('day'+str(day)))
    period=selected_period(date(2026,11,day),date(2026,11,day),NOW)
    source=load_source(saved)
    with source.open(period,Event(),lambda e:None) as batches:
        values=list(batches)
    assert {o.key.source_message_id for b in values for o in b.observations}==expected_ids
    assert not values[0].checked and values[-1].checked==((period.requested_from,period.requested_to),)
    result=execute(saved,source,period)
    assert result.status=='success' and result.messages_read==len(expected_ids)
    assert result.message_counts==({'no_change':len(expected_ids)} if expected_ids else {})
    assert len(read_saved(saved).messages)==24 and counts(saved)==(10,8,1,5)


def test_incomplete_legacy_or_missing_end_never_proves_period(tmp_path):
    saved=prepare_workspace(tmp_path/'incomplete')
    config=chat_fixture();config['complete']=False
    result=execute(saved,SyntheticSource(config),full())
    assert result.status=='incomplete' and result.messages_read==24 and not result.checked
    config.pop('complete');config.pop('coverage');config['format']=1
    result=execute(saved,SyntheticSource(config),full())
    assert result.status=='incomplete' and not result.checked
    class Truncated(SyntheticSource):
        @contextmanager
        def open(self,period,cancel,progress):
            with super().open(period,cancel,progress) as batches:
                first=next(batches)
                yield iter([Batch(first.observations[:3])]) # No terminal proof.
    result=execute(saved,Truncated(chat_fixture()),full())
    assert result.status=='incomplete' and result.messages_read==3 and not result.checked
    assert summarize(read_saved(saved).collection_runs,load_source(saved).scope)['frontier'] is None


def test_outside_snapshot_is_not_full_coverage_and_bad_manifest_refused(tmp_path):
    config=chat_fixture()
    for mutation in ('missing','duplicate','wrongtime'):
        bad=deepcopy(config)
        if mutation=='missing':bad['messages'].pop()
        elif mutation=='duplicate':bad['messages'][1]=deepcopy(bad['messages'][0])
        else:bad['messages'][0]['created_at']='2026-10-31T09:00+03:00'
        with pytest.raises(ValueError):SyntheticSource(bad)
    saved=prepare_workspace(tmp_path/'outside')
    period=selected_period(date(2026,10,31),date(2026,11,15),NOW)
    result=execute(saved,load_source(saved),period)
    assert result.status=='incomplete' and result.checked[0][0]==full().requested_from
    assert summarize(read_saved(saved).collection_runs,load_source(saved).scope)['frontier'] is None


@pytest.mark.parametrize('unreadable',[False,True])
def test_duplicate_scroll_unique_counts_and_errors_not_success(tmp_path,unreadable):
    from dataclasses import replace
    from max_logistics_collector.storage import TextReading
    saved=prepare_workspace(tmp_path/('duplicates'+str(unreadable)))
    source=load_source(saved)
    class Repeat:
        scope=source.scope
        @contextmanager
        def open(self,period,cancel,progress):
            value=source.observation(chat_fixture()['messages'][0],datetime.now(UTC))
            if unreadable:value=replace(value,text=TextReading('absent'))
            yield iter([Batch((value,value,value))])
    result=execute(saved,Repeat(),full())
    assert result.status=='incomplete' and sum(result.counts.values())==3
    assert result.messages_read==(0 if unreadable else 1)
    assert result.message_counts==({} if unreadable else {'no_change':1})
    assert result.read_errors==(1 if unreadable else 0)
    assert len(read_saved(saved).messages)==24


def test_duplicate_new_then_changed_keeps_one_new_message_metric(tmp_path):
    from dataclasses import replace
    from max_logistics_collector.storage import MessageKey,TextReading
    saved=prepare_workspace(tmp_path/'new-duplicate');source=load_source(saved)
    class Repeat:
        scope=source.scope
        @contextmanager
        def open(self,period,cancel,progress):
            value=source.observation(chat_fixture()['messages'][0],datetime.now(UTC))
            value=replace(value,key=MessageKey('max','max_link',self.scope.chat_id,'NEW-KEY'))
            edited=replace(value,text=TextReading('complete',value.text.value+'\nДополнение'))
            yield iter([Batch((value,value,edited,edited))])
    result=execute(saved,Repeat(),full())
    assert result.messages_read==1 and result.message_counts=={'inserted':1}
    assert result.counts=={'inserted':1,'no_change':2,'updated':1}


def test_native_qt_user_period_read24_and_reopen_has_no_old_counters(app,tmp_path):
    from PySide6.QtCore import QDate
    from PySide6.QtWidgets import QDateEdit,QPushButton,QPlainTextEdit,QLabel
    from max_logistics_collector.offline_desktop import make_window
    from max_logistics_collector.refresh_dialog import request_dialog
    from tests.test_message_refresh_qt import wait
    saved=prepare_workspace(tmp_path/'native');source=load_source(saved)
    with CorrectionSession(saved,ui_offset='+03:00') as controller:
        window=make_window(controller.projection(),controller,refresh_source=source);window.show()
        def start(d):
            period=d.period
            window.launch_refresh(lambda cancel,progress:execute(saved,source,period,cancel=cancel,progress=progress),dialog=d)
        snap=controller.saved_snapshot();d=request_dialog(window,snap.collection_runs,source,clock=lambda:NOW,backup_state=snap.collection_backup,on_start=start)
        d.show();app.processEvents();d.findChild(QDateEdit,'messageDateFrom').setDate(QDate(2026,11,1));d.findChild(QDateEdit,'messageDateTo').setDate(QDate(2026,11,15))
        d.findChild(QPushButton,'startMessageRefresh').click();wait(app,lambda:not window.refresh_busy);app.processEvents()
        text=d.findChild(QPlainTextEdit,'refreshResult').toPlainText()
        assert 'Прочитано сообщений: 24' in text and 'Сообщений без изменений: 24' in text
        assert '01.11.2026 - 15.11.2026' in text and len(window.refresh_snapshot().messages)==24
        d.reject();snap=window.refresh_snapshot();again=request_dialog(window,snap.collection_runs,source,clock=lambda:NOW,backup_state=snap.collection_backup)
        again.show();app.processEvents()
        assert not again.findChild(QPlainTextEdit,'refreshResult').isVisible() and not again.findChild(QLabel,'refreshCurrentCounts').text()
        again.reject();window.close();app.processEvents()


def test_snapshot_unreadable_record_is_error_not_read_or_terminal_coverage(tmp_path):
    saved=prepare_workspace(tmp_path/'unreadable');config=chat_fixture()
    config['messages'][0].update(text_state='absent',text=None)
    result=execute(saved,SyntheticSource(config),full())
    assert result.status=='incomplete' and result.messages_read==23 and result.read_errors==1
    assert result.message_counts=={'no_change':23} and not result.checked
    assert counts(saved)==(10,8,1,5)


def test_unreadable_then_readable_same_key_does_not_count_as_success(tmp_path):
    from dataclasses import replace
    from max_logistics_collector.storage import TextReading
    saved=prepare_workspace(tmp_path/'mixed');source=load_source(saved)
    class Mixed:
        scope=source.scope
        @contextmanager
        def open(self,period,cancel,progress):
            good=source.observation(chat_fixture()['messages'][0],datetime.now(UTC))
            yield iter([Batch((replace(good,text=TextReading('absent')),good,good))])
    result=execute(saved,Mixed(),full())
    assert result.messages_read==0 and result.message_counts=={} and result.read_errors==1
    assert sum(result.counts.values())==3 and not result.checked


def test_result_uses_message_totals_not_raw_observation_totals():
    from max_logistics_collector.message_refresh import RefreshResult
    from max_logistics_collector.refresh_presentation import result_lines
    value=RefreshResult('incomplete',full(),counts={'inserted':2,'updated':4,'no_change':9},
        read_errors=1,messages_read=2,message_counts={'inserted':1,'updated':1})
    text='\n'.join(result_lines(value))
    assert 'Прочитано сообщений: 2' in text and 'Новых сообщений: 1' in text and 'Изменённых сообщений: 1' in text
    assert 'Сообщений с ошибкой чтения: 1' in text and 'Сообщений без изменений' not in text

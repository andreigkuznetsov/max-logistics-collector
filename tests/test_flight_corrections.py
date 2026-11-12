"""Durable message decisions, validation and failure atomicity on isolated copies."""
from contextlib import closing
from datetime import timedelta
import sqlite3
from uuid import uuid4
import pytest
from max_logistics_collector.desktop_workspace import create_copy, DesktopSession
from max_logistics_collector.flight_corrections import CorrectionSession, project
from max_logistics_collector.offline_snapshot import read_saved
from max_logistics_collector.storage import open_store, MessageObservation, TextReading
from max_logistics_collector.storage.flight_decisions import DecisionError
from tests.offline_fixture import populate, key, SCOPE, NOW


def op(): return str(uuid4())


def legacy(path):
    with closing(sqlite3.connect(path)) as db:
        tables = [r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'flight_%' ORDER BY name")]
        return {t:db.execute('SELECT * FROM '+t+' ORDER BY rowid').fetchall() for t in tables}


@pytest.fixture
def editable(tmp_path):
    source = populate(tmp_path/'source.sqlite3')
    before = (source.read_bytes(), source.stat().st_mtime_ns)
    workspace = tmp_path/'editable'; create_copy(source, workspace)
    old = legacy(workspace/'messages.sqlite3')
    with DesktopSession(workspace) as session:
        session.store.enable_flight_decisions(workspace/'before-v7.sqlite3')
    assert legacy(workspace/'messages.sqlite3') == old
    with open_store(workspace/'before-v7.sqlite3') as store:
        assert store._connection.execute('PRAGMA user_version').fetchone()[0] == 5
    yield workspace
    assert (source.read_bytes(),source.stat().st_mtime_ns)==before


def entry(session, name, accepted=False):
    view = session.projection()
    return next(r for r in (view.accepted if accepted else view.clarification) if r.key[-1]==name)


@pytest.mark.parametrize('name,number,reason', [
    ('LOWER','0311rovmoi1','формата'), ('YEAR','031126LEDMOI1','формата'),
    ('SPACE','0511MOIVGD','формата'), ('MULTI','0711GOJMOI1 0711GOJMOI2','формата'),
    ('UNKNOWN','0711XYZMOI1','справочнике'), ('INVALID','3211GOJMOI1','календарная'),
    ('FAR','2810MOILED2','±10'), ('NO_DATE','0711GOJMOI3','контекст'),
    ('UNAVAILABLE','0711GOJMOI5','доступность'), ('LOWER',' 0311ROVMOI1','формата')])
def test_cannot_bypass_validation(editable,name,number,reason):
    with CorrectionSession(editable) as session:
        with pytest.raises(DecisionError,match=reason):
            session.apply(entry(session,name),number,'Проверено',op())
        assert not session.store.flight_decision_snapshot()['history']
        assert entry(session,name).key[-1]==name


@pytest.mark.parametrize('reason',['',' ','\t\n','x'*256])
def test_reason_rejected_without_changes(editable,reason):
    with CorrectionSession(editable) as session:
        with pytest.raises(DecisionError,match='Причина'):
            session.apply(entry(session,'LOWER'),'0311ROVMOI1',reason,op())
        assert not session.store.flight_decision_snapshot()['history']


def test_apply_retry_reopen_undo_retry_and_source_preserved(editable):
    path=editable/'messages.sqlite3'; before=legacy(path)
    apply_key,undo_key=op(),op()
    with CorrectionSession(editable) as session:
        original=entry(session,'LOWER')
        view,receipt=session.apply(original,'0311ROVMOI1','x'*255,apply_key)
        assert len(view.accepted)==6 and len(view.clarification)==9
        assert session.apply(original,'0311ROVMOI1','x'*255,apply_key)[1]['replayed']
        with pytest.raises(DecisionError,match='Ключ'):
            session.apply(original,'0311ROVMOI2','x'*255,apply_key)
        row=entry(session,'LOWER',True)
        assert row.number_text=='0311ROVMOI1' and row.fragments==('0311rovmoi1',)
        assert row.record.current_version==original.record.current_version
        assert len(row.history)==1
    with CorrectionSession(editable) as session:
        row=entry(session,'LOWER',True)
        view,_=session.undo(row,'Вернуть исходное',undo_key)
        assert len(view.accepted)==5 and len(view.clarification)==10
        assert session.undo(row,'Вернуть исходное',undo_key)[1]['replayed']
        # A delayed retry of the original apply returns its receipt, not a new apply.
        assert session.apply(original,'0311ROVMOI1','x'*255,apply_key)[1]['replayed']
        assert entry(session,'LOWER').correction is None
    snapshot=read_saved(editable)
    view=project(snapshot.messages,snapshot.terminal_codes,snapshot.decisions)
    row=next(r for r in view.clarification if r.key[-1]=='LOWER')
    assert row.correction is None and len(row.history)==2
    assert row.history[0]['before'] is None and row.history[1]['after'] is None
    assert row.history[0]['message_id']==row.record.id
    assert legacy(path)==before


def test_select_one_of_multiple_and_same_flight_different_message(editable):
    with CorrectionSession(editable) as session:
        view,_=session.apply(entry(session,'MULTI'),'0711GOJMOI1','Выбран первый рейс',op())
        same=[r.key[-1] for r in view.accepted if r.number_text=='0711GOJMOI1']
        assert set(same)=={'A','B','MULTI'}
        assert entry(session,'MULTI',True).fragments==('0711GOJMOI1','0711GOJMOI2')
        for name in ('QUOTE_ONLY','EMPTY'):
            record=session.store.get_message(key(name))
            with pytest.raises(DecisionError,match='собственном тексте'):
                session.store.correct_flight(key(name),'0711GOJMOI1',reason='Проверка',operation_key=op(),
                    source_revision=record.current_version.revision,expected_decision=None)


def reread(session,name,text):
    run=session.store.start_run(SCOPE,'browser')
    session.store.observe(run,op(),MessageObservation(key(name),NOW+timedelta(days=1),TextReading('complete',text)))
    session.store.finish_run(run,'succeeded')


def test_reread_no_change_preserves_decision_changed_version_is_stale(editable):
    with CorrectionSession(editable) as session:
        original=entry(session,'LOWER')
        session.apply(original,'0311ROVMOI1','Подтверждено',op())
        reread(session,'LOWER',original.record.current_version.text)
        assert entry(session,'LOWER',True).correction
        reread(session,'LOWER','Новый текст без номера')
        stale=entry(session,'LOWER')
        assert 'decision_stale' in stale.reasons and stale.correction
        assert len(session.store.flight_decision_snapshot()['history'])==1
        with pytest.raises(DecisionError,match='изменилось'):
            session.undo(original,'Старый диалог',op())
        session.undo(stale,'Версия изменилась',op())
        assert 'LOWER' not in {r.key[-1] for r in session.projection().clarification}


def test_reconfirm_changed_basis_then_undo_restores_stale_previous_decision(editable):
    with CorrectionSession(editable) as session:
        session.apply(entry(session,'LOWER'),'0311ROVMOI1','Первое подтверждение',op())
        reread(session,'LOWER','0311rovmoi2')
        session.apply(entry(session,'LOWER'),'0311ROVMOI2','Новая версия',op())
        current=entry(session,'LOWER',True)
        session.undo(current,'Отменить второе',op())
        restored=entry(session,'LOWER')
        assert restored.correction['number']=='0311ROVMOI1'
        assert restored.reasons[0]=='decision_stale'


@pytest.mark.parametrize('fault',[DecisionError,sqlite3.OperationalError])
def test_save_failure_rolls_back_event_and_state(editable,monkeypatch,fault):
    from max_logistics_collector.storage import flight_decisions as domain
    original=domain.validate
    with CorrectionSession(editable) as session:
        row=entry(session,'LOWER')
        def failure(store):
            original(store)
            if store._connection.execute('SELECT count(*) FROM flight_decisions').fetchone()[0]:
                raise fault('injected after insert')
        monkeypatch.setattr(domain,'validate',failure)
        with pytest.raises(Exception):
            session.apply(row,'0311ROVMOI1','Проверка',op())
        monkeypatch.setattr(domain,'validate',original)
        assert session.store.flight_decision_snapshot()==dict(history=[],states={})
        assert not session.store._connection.in_transaction
    with CorrectionSession(editable) as session:
        assert entry(session,'LOWER').correction is None


def test_ambiguous_post_commit_response_can_retry_without_duplicate(editable,monkeypatch):
    with CorrectionSession(editable) as session:
        row=entry(session,'LOWER'); request=op(); original=session.projection
        monkeypatch.setattr(session,'projection',lambda: (_ for _ in ()).throw(OSError('after commit')))
        with pytest.raises(OSError): session.apply(row,'0311ROVMOI1','Проверка',request)
        monkeypatch.setattr(session,'projection',original)
        view,receipt=session.apply(row,'0311ROVMOI1','Проверка',request)
        assert receipt['replayed'] and len(entry(session,'LOWER',True).history)==1


def test_corrupted_materialized_state_refused_on_reopen(editable):
    with CorrectionSession(editable) as session:
        session.apply(entry(session,'LOWER'),'0311ROVMOI1','Проверка',op())
    with closing(sqlite3.connect(editable/'messages.sqlite3')) as db:
        db.execute('UPDATE flight_decision_state SET active_id=NULL'); db.commit()
    with pytest.raises(Exception,match='истории|health|representation|соответствует'):
        CorrectionSession(editable)


@pytest.mark.parametrize('name,number',[('LOWER','0311ROVMOI1'),('YEAR','0311LEDMOI1'),
    ('SPACE','0511MOIVGD2'),('SLASH','2810MOILED2')])
def test_only_explicit_valid_confirmation_accepts_four_examples(editable,name,number):
    with CorrectionSession(editable) as session:
        original=entry(session,name)
        assert original.reasons and original.correction is None
        session.apply(original,number,'Проверен исходный текст',op())
        row=entry(session,name,True)
        assert row.number_text==number and row.record.current_version==original.record.current_version
        session.undo(row,'Снять подтверждение',op())
        assert entry(session,name).reasons==original.reasons


def test_saved_clock_basis_does_not_silently_turn_into_confirmation(editable):
    from max_logistics_collector.storage import MessageTimeReading
    with CorrectionSession(editable,ui_offset='+03:00') as session:
        run=session.store.start_run(SCOPE,'browser')
        session.store.observe(run,op(),MessageObservation(key('NO_DATE'),NOW+timedelta(days=1),
            TextReading('complete','0311rovmoi1'),message_time=MessageTimeReading('clock','2026-11-03T09:10','minute',None)))
        session.store.finish_run(run,'succeeded')
        session.apply(entry(session,'NO_DATE'),'0311ROVMOI1','Подтверждён часовой контекст',op())
    with CorrectionSession(editable) as session:
        row=entry(session,'NO_DATE')
        assert row.reasons==('decision_invalid',) and 'контекст' in row.reason_text
        assert row.correction and len(row.history)==1
    with CorrectionSession(editable,ui_offset='+03:00') as session:
        assert entry(session,'NO_DATE',True).correction

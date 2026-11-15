"""One active message decision, explicit exclusion and current-basis restoration."""
from datetime import timedelta
from uuid import uuid4
import pytest
from max_logistics_collector.desktop_workspace import DesktopSession
from max_logistics_collector.flight_corrections import CorrectionSession, project
from max_logistics_collector.offline_snapshot import read_saved
from max_logistics_collector.storage import MessageObservation, TextReading, AvailabilityReading
from max_logistics_collector.storage.flight_decisions import DecisionError
from tests.test_flight_corrections import editable, entry, op, legacy, reread
from tests.offline_fixture import key, SCOPE, NOW


@pytest.fixture
def exclusion_copy(editable):
    with DesktopSession(editable) as session:
        session.store.enable_flight_exclusions(editable/'before-exclusions.sqlite3')
    return editable


def partition(session):
    view=session.projection()
    sets=[{row.key for row in rows} for rows in (view.accepted,view.clarification,view.excluded)]
    assert all(not left & right for i,left in enumerate(sets) for right in sets[i+1:])
    all_keys={tuple(getattr(k,name) for name in ('source_system','identity_namespace','chat_id','source_message_id'))
              for k in session.store.list_message_keys()}
    auto=all_keys-set.union(*sets)
    assert len(auto)==view.not_included
    assert sum(map(len,sets))+view.not_included==len(all_keys)
    assert all(not row.accepted for row in view.excluded)
    return view,auto


@pytest.mark.parametrize('reason',['',' ','\t\n','x'*256,'x\0y'])
def test_invalid_exclusion_reason_no_event(exclusion_copy,reason):
    with CorrectionSession(exclusion_copy) as session:
        before=session.store.flight_decision_snapshot()
        with pytest.raises(DecisionError,match='Причина'):
            session.exclude(entry(session,'LOWER'),reason,op())
        assert session.store.flight_decision_snapshot()==before
        assert not partition(session)[0].excluded


def test_exclude_reopen_undo_reopen_retry_and_original_data(exclusion_copy):
    old=legacy(exclusion_copy/'messages.sqlite3');exclude_key=op();undo_key=op()
    with CorrectionSession(exclusion_copy) as session:
        original=entry(session,'LOWER');revision=original.record.current_version
        view,_=session.exclude(original,'x'*255,exclude_key)
        assert (len(view.accepted),len(view.clarification),len(view.excluded),view.not_included)==(5,9,1,4)
        excluded=view.excluded[0]
        assert excluded.key==original.key and excluded.exclusion_reason=='x'*255
        assert excluded.fragments==original.fragments and excluded.record.current_version==revision
        assert excluded.correction is None and len(excluded.history)==1
        assert session.exclude(original,'x'*255,exclude_key)[1]['replayed']
        assert len(session.store.flight_decision_snapshot()['history'])==1
        with pytest.raises(DecisionError,match='Ключ'):
            session.exclude(original,'changed reason',exclude_key)
        view,auto=partition(session)
        assert {k[-1] for k in auto}=={'QUOTE_ONLY','NO_FLIGHT','EMPTY','DELETED'}
    saved=read_saved(exclusion_copy)
    readonly=project(saved.messages,saved.terminal_codes,saved.decisions)
    assert readonly.excluded[0].exclusion_reason=='x'*255 and len(readonly.accepted)==5
    with CorrectionSession(exclusion_copy) as session:
        excluded=session.projection().excluded[0]
        view,_=session.undo_exclusion(excluded,'Return to clarification',undo_key)
        assert not view.excluded and len(view.clarification)==10
        assert session.undo_exclusion(excluded,'Return to clarification',undo_key)[1]['replayed']
        assert session.exclude(original,'x'*255,exclude_key)[1]['replayed']
        assert not session.projection().excluded
        restored=entry(session,'LOWER')
        assert restored.exclusion is None and len(restored.history)==2
        assert restored.record.current_version==revision
        with pytest.raises(DecisionError,match='Ключ'):
            session.undo(excluded,'Return to clarification',undo_key)
    with CorrectionSession(exclusion_copy) as session:
        assert not session.projection().excluded and len(entry(session,'LOWER').history)==2
        partition(session)
    assert legacy(exclusion_copy/'messages.sqlite3')==old


@pytest.mark.parametrize('name',['QUOTE_ONLY','EMPTY','DELETED'])
def test_messages_without_current_own_candidates_cannot_be_excluded(exclusion_copy,name):
    with CorrectionSession(exclusion_copy) as session:
        record=session.store.get_message(key(name))
        with pytest.raises(DecisionError):
            session.store.exclude_flight(key(name),reason='Not a business exclusion',operation_key=op(),
                source_revision=record.current_version.revision,expected_decision=None)
        assert not session.store.flight_decision_snapshot()['history']
        partition(session)


def test_exclusion_preserves_correction_and_blocks_simultaneous_commands(exclusion_copy):
    with CorrectionSession(exclusion_copy) as session:
        original=entry(session,'LOWER')
        session.apply(original,'0311ROVMOI1','Confirmed',op())
        accepted=entry(session,'LOWER',True)
        session.exclude(accepted,'Служебное сообщение, не нарушение',op())
        excluded=session.projection().excluded[0]
        assert excluded.number_text=='0311ROVMOI1' and not excluded.correction
        session.undo_exclusion(excluded,'Вернуть в статистику',op())
        accepted=entry(session,'LOWER',True)
        assert accepted.correction and accepted.number_text=='0311ROVMOI1'
        session.undo(accepted,'Restore',op())
        session.exclude(entry(session,'LOWER'),'Not a flight',op())
        excluded=session.projection().excluded[0]
        with pytest.raises(DecisionError,match='отмените.*исключение'):
            session.apply(excluded,'0311ROVMOI1','Contradiction',op())
        with pytest.raises(DecisionError,match='уже исключено'):
            session.exclude(excluded,'Second request',op())
        with pytest.raises(DecisionError,match='исправления'):
            session.undo(excluded,'Wrong action',op())
        assert len(session.store.flight_decision_snapshot()['history'])==5
        assert not excluded.correction and excluded.exclusion
        partition(session)


def test_same_revision_reread_and_changed_revision_conflict(exclusion_copy):
    with CorrectionSession(exclusion_copy) as session:
        original=entry(session,'LOWER')
        session.exclude(original,'Not a flight',op())
        reread(session,'LOWER',original.record.current_version.text)
        assert len(session.projection().excluded)==1
        reread(session,'LOWER','0311rovmoi2')
        stale=entry(session,'LOWER')
        assert stale.exclusion and stale.reasons[0]=='decision_stale'
        assert not session.projection().excluded
        session.exclude(stale,'Confirm new basis',op())
        current=session.projection().excluded[0]
        assert current.exclusion['source_revision']!=original.record.current_version.revision
        session.undo_exclusion(current,'Restore old decision',op())
        restored=entry(session,'LOWER')
        assert restored.exclusion and restored.reasons[0]=='decision_stale'
        session.undo_exclusion(restored,'Undo old decision',op())
        assert entry(session,'LOWER').exclusion is None
        assert len(entry(session,'LOWER').history)==4
        partition(session)


@pytest.mark.parametrize('change',['no_candidate','valid','deleted'])
def test_undo_revalidates_source_instead_of_blind_accept(exclusion_copy,change):
    with CorrectionSession(exclusion_copy) as session:
        session.exclude(entry(session,'LOWER'),'Not a flight',op())
        if change=='deleted':
            run=session.store.start_run(SCOPE,'browser')
            session.store.observe(run,op(),MessageObservation(key('LOWER'),NOW+timedelta(days=1),TextReading('absent'),
                availability=AvailabilityReading('deleted_confirmed',evidence='synthetic deletion')))
            session.store.finish_run(run,'succeeded')
        else:
            reread(session,'LOWER','0311ROVMOI1' if change=='valid' else 'No candidate now')
        stale=entry(session,'LOWER')
        assert stale.reasons[0]=='decision_stale' and stale.exclusion
        if change=='deleted':assert stale.fragments==('0311rovmoi1',)
        assert not session.projection().excluded
        if change!='valid':
            with pytest.raises(DecisionError):session.exclude(stale,'Cannot exclude this source',op())
        session.undo_exclusion(stale,'Use current source',op())
        view,auto=partition(session)
        if change=='valid':
            assert entry(session,'LOWER',True).record.current_version.text=='0311ROVMOI1'
        else:
            assert key('LOWER').source_message_id in {k[-1] for k in auto}
            assert 'LOWER' not in {r.key[-1] for r in view.accepted}


def test_undo_exclusion_restores_stale_correction_and_reverse(exclusion_copy):
    with CorrectionSession(exclusion_copy) as session:
        session.apply(entry(session,'LOWER'),'0311ROVMOI1','Old correction',op())
        reread(session,'LOWER','0311rovmoi2')
        session.exclude(entry(session,'LOWER'),'New exclusion',op())
        session.undo_exclusion(session.projection().excluded[0],'Restore correction',op())
        stale=entry(session,'LOWER')
        assert stale.correction and not stale.exclusion and stale.reasons[0]=='decision_stale'
        session.exclude(stale,'Exclude new source',op())
        reread(session,'LOWER','0311rovmoi3')
        session.apply(entry(session,'LOWER'),'0311ROVMOI3','New confirmation',op())
        accepted=entry(session,'LOWER',True)
        assert accepted.correction and not accepted.exclusion
        session.undo(accepted,'Restore old exclusion',op())
        stale=entry(session,'LOWER')
        assert stale.exclusion and not stale.correction and stale.reasons[0]=='decision_stale'
        partition(session)


def test_transaction_failure_and_uncertain_response(exclusion_copy,monkeypatch):
    import sqlite3
    from max_logistics_collector.storage import flight_decisions as domain
    with CorrectionSession(exclusion_copy) as session:
        row=entry(session,'LOWER');original=domain.validate;request=op()
        def fail(store):
            original(store)
            if store._connection.execute('SELECT count(*) FROM flight_decisions').fetchone()[0]:
                raise sqlite3.OperationalError('injected write failure')
        monkeypatch.setattr(domain,'validate',fail)
        with pytest.raises(Exception):session.exclude(row,'Atomic exclusion',request)
        monkeypatch.setattr(domain,'validate',original)
        assert session.store.flight_decision_snapshot()==dict(history=[],states={})
        assert not session.store._connection.in_transaction
        projection=session.projection
        def lost_response():raise OSError('after commit response lost')
        monkeypatch.setattr(session,'projection',lost_response)
        with pytest.raises(OSError):session.exclude(row,'Atomic exclusion',request)
        monkeypatch.setattr(session,'projection',projection)
        view,receipt=session.exclude(row,'Atomic exclusion',request)
        assert receipt['replayed'] and len(view.excluded)==1 and len(view.excluded[0].history)==1
        partition(session)


def test_corrected_message_deleted_version_is_stale_not_accepted(exclusion_copy):
    with CorrectionSession(exclusion_copy) as session:
        session.apply(entry(session,'LOWER'),'0311ROVMOI1','Confirmed',op())
        run=session.store.start_run(SCOPE,'browser')
        session.store.observe(run,op(),MessageObservation(key('LOWER'),NOW+timedelta(days=1),TextReading('absent'),
            availability=AvailabilityReading('deleted_confirmed',evidence='synthetic deletion')))
        session.store.finish_run(run,'succeeded')
        stale=entry(session,'LOWER')
        assert stale.correction and stale.reasons[0]=='decision_stale' and stale.fragments==('0311rovmoi1',)
        session.undo(stale,'Current source deleted',op())
        view,auto=partition(session)
        assert 'LOWER' in {key[-1] for key in auto}
        assert not view.excluded

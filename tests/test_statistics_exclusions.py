"""Extend the existing decision stack, preserving source, legacy history and conflicts."""
import pytest
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.storage.flight_decisions import DecisionError
from tests.statistics_exclusion_fixture import prepare_workspace,SERVICE_TEXT,LEGACY_REASON
from tests.test_flight_corrections import op,reread
from tests.test_flight_exclusions import partition


@pytest.fixture
def statistics_copy(tmp_path):
    return prepare_workspace(tmp_path/'statistics')


def find(session,name):
    view=session.projection()
    return next(r for r in (*view.accepted,*view.clarification,*view.excluded) if r.key[-1]==name)


def initial(session,case):
    name={'accepted':'SERVICE','clarification':'MULTI','corrected':'LOWER'}[case]
    if case=='corrected':session.apply(find(session,name),'0311ROVMOI1','Исправлена раскладка номера',op())
    return find(session,name)


@pytest.mark.parametrize('case',['accepted','clarification','corrected'])
def test_exclude_restart_undo_keeps_effective_number_source_and_old_history(statistics_copy,case):
    exclude_key=op();undo_key=op()
    with CorrectionSession(statistics_copy) as session:
        original=initial(session,case);name=original.key[-1]
        assert original.accepted==(case!='clarification')
        if case=='accepted':assert original.record.current_version.text==SERVICE_TEXT
        before=session.store.flight_decision_snapshot();version=original.record.current_version
        legacy_rows=session.store._connection.execute('SELECT * FROM flight_decisions ORDER BY id').fetchall()
        sizes=tuple(len(r) for r in (session.projection().accepted,session.projection().clarification,session.projection().excluded))
        reason='Сообщение не относится к некачественной загрузке' if case!='clarification' else 'x'*255
        view,_=session.exclude(original,reason,exclude_key)
        excluded=find(session,name)
        assert excluded in view.excluded and not excluded.accepted
        assert excluded.record.current_version==version and excluded.number_text==original.number_text
        assert excluded.exclusion_reason==reason and excluded.correction is None
        assert excluded.history[-1]['before']==original.correction
        assert len(view.excluded)==sizes[2]+1
        assert len(view.accepted)==sizes[0]-(case!='clarification')
        assert len(view.clarification)==sizes[1]-(case=='clarification')
        assert session.exclude(original,reason,exclude_key)[1]['replayed']
        assert session.store._connection.execute('SELECT * FROM flight_decisions WHERE id<=? ORDER BY id',(len(legacy_rows),)).fetchall()==legacy_rows
        partition(session)
    with CorrectionSession(statistics_copy) as session:
        excluded=find(session,name)
        assert excluded.exclusion_reason==reason and excluded.number_text==original.number_text
        view,_=session.undo_exclusion(excluded,'Возвращено после проверки содержания',undo_key)
        restored=find(session,name)
        assert restored.accepted==original.accepted and restored.correction==original.correction
        assert restored.number_text==original.number_text and restored.record.current_version==version
        assert restored.exclusion is None and len(restored.history)==len(original.history)+2
        assert session.undo_exclusion(excluded,'Возвращено после проверки содержания',undo_key)[1]['replayed']
        assert session.exclude(original,reason,exclude_key)[1]['replayed']
        assert find(session,name).exclusion is None
        assert find(session,'YEAR').exclusion_reason==LEGACY_REASON
        assert session.store._connection.execute('SELECT * FROM flight_decisions WHERE id<=? ORDER BY id',(len(legacy_rows),)).fetchall()==legacy_rows
        partition(session)
    with CorrectionSession(statistics_copy) as session:
        assert find(session,name).correction==original.correction
        assert session.store.flight_decision_snapshot()['history'][:len(before['history'])]==before['history']


@pytest.mark.parametrize('reason',['','  ','x'*256,'x\0y'])
def test_reason_rejected_for_accepted_without_any_partial_event(statistics_copy,reason):
    with CorrectionSession(statistics_copy) as session:
        original=find(session,'SERVICE');before=session.store.flight_decision_snapshot()
        with pytest.raises(DecisionError,match='Причина'):session.exclude(original,reason,op())
        assert session.store.flight_decision_snapshot()==before
        assert find(session,'SERVICE').accepted


def test_accepted_reason_255_and_undo_requires_nonempty_reason(statistics_copy):
    with CorrectionSession(statistics_copy) as session:
        session.exclude(find(session,'SERVICE'),'я'*255,op())
        excluded=find(session,'SERVICE');before=session.store.flight_decision_snapshot()
        assert excluded.exclusion_reason=='я'*255
        with pytest.raises(DecisionError,match='Причина'):session.undo_exclusion(excluded,' ',op())
        assert session.store.flight_decision_snapshot()==before
        session.undo_exclusion(excluded,'я'*255,op())
        assert find(session,'SERVICE').accepted


@pytest.mark.parametrize('case',['accepted','clarification','corrected'])
def test_existing_observe_path_preserves_repeat_and_exposes_changed_version(statistics_copy,case):
    with CorrectionSession(statistics_copy) as session:
        original=initial(session,case);name=original.key[-1]
        session.exclude(original,'Служебный запрос, не нарушение',op())
        excluded=find(session,name);before=session.store.flight_decision_snapshot()
        reread(session,name,original.record.current_version.text)
        assert find(session,name).exclusion==excluded.exclusion
        assert find(session,name).record.current_version.revision==original.record.current_version.revision
        assert session.store.flight_decision_snapshot()==before
        reread(session,name,'0711GOJMOI7 - новый служебный запрос')
        stale=find(session,name)
        assert stale.reasons[0]=='decision_stale' and stale.exclusion==excluded.exclusion
        assert stale not in session.projection().excluded and not stale.accepted
        assert session.store.flight_decision_snapshot()==before
        with pytest.raises(DecisionError,match='изменилось'):
            session.undo_exclusion(excluded,'Старый открытый диалог',op())
        session.undo_exclusion(stale,'Снять решение старой версии',op())
        restored=find(session,name)
        if case=='corrected':
            assert restored.correction==original.correction and restored.reasons[0]=='decision_stale'
            session.undo(restored,'Снять устаревшее исправление',op())
        restored=find(session,name)
        assert restored.accepted and restored.number_text=='0711GOJMOI7'
        assert find(session,'YEAR').exclusion_reason==LEGACY_REASON
        partition(session)


def test_changed_source_requires_explicit_new_exclusion_and_undo_keeps_old_conflict(statistics_copy):
    with CorrectionSession(statistics_copy) as session:
        session.exclude(find(session,'SERVICE'),'Первая версия не относится к нарушениям',op())
        first=find(session,'SERVICE').exclusion
        reread(session,'SERVICE',SERVICE_TEXT+' Дополнение к служебному запросу.')
        stale=find(session,'SERVICE');assert stale.reasons[0]=='decision_stale'
        session.exclude(stale,'Явно проверена новая версия',op())
        current=find(session,'SERVICE');assert current.exclusion['source_revision']!=first['source_revision']
        session.undo_exclusion(current,'Отменить последнее исключение',op())
        previous=find(session,'SERVICE');assert previous.exclusion==first and previous.reasons[0]=='decision_stale'
        session.undo_exclusion(previous,'Отменить прежнее исключение',op())
        assert find(session,'SERVICE').accepted


def test_undo_reclassifies_against_terminal_added_while_excluded(statistics_copy):
    with CorrectionSession(statistics_copy) as session:
        original=find(session,'UNKNOWN');assert 'unknown_terminal' in original.reasons
        session.exclude(original,'Служебный запрос',op())
        session.manage_directory(operation_key=op(),entity_kind='country',mode='add',code='ZZ',
            values=dict(name='Тестовая страна'),reason='Явно добавить страну',expected_revision=session.directory()['revision'])
        session.add_terminal(operation_key=op(),code='XYZ',name='Тестовый терминал',country_ref='ZZ')
        session.undo_exclusion(find(session,'UNKNOWN'),'Проверить по текущему справочнику',op())
        restored=find(session,'UNKNOWN')
        assert restored.accepted and restored.number_text=='0711XYZMOI1'
        assert restored.record.current_version==original.record.current_version


def test_real_sql_failure_rolls_back_accepted_exclusion(statistics_copy):
    import sqlite3
    with CorrectionSession(statistics_copy) as session:
        before=session.store.flight_decision_snapshot();connection=session.store._connection
        denied=[]
        def authorizer(action,table,*_):
            if action==sqlite3.SQLITE_INSERT and table=='flight_decision_state':
                denied.append(table);return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        connection.set_authorizer(authorizer)
        try:
            with pytest.raises(Exception):session.exclude(find(session,'SERVICE'),'Сохранить целиком',op())
        finally:connection.set_authorizer(None)
        assert denied==['flight_decision_state'] and not connection.in_transaction
        assert session.store.flight_decision_snapshot()==before and find(session,'SERVICE').accepted

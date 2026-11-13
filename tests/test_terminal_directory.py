"""Add-only catalog: durable request, source preservation and historic boundaries."""
from pathlib import Path
from datetime import date
import sqlite3
import pytest
from max_logistics_collector.desktop_workspace import DesktopSession
from max_logistics_collector.flight_corrections import CorrectionSession,project
from max_logistics_collector.storage import MessageObservation,TextReading,AuthorReading,MessageTimeReading
from max_logistics_collector.storage.directory import request,membership
from max_logistics_collector.terminal_catalog import CatalogError,Terminal,CatalogSource
from tests.test_flight_exclusions import exclusion_copy
from tests.test_flight_corrections import editable,op,entry,legacy
from tests.offline_fixture import key,SCOPE,NOW


def old_tables(path):
    return {name:rows for name,rows in legacy(path).items() if not name.startswith('directory_')}


@pytest.fixture
def directory_copy(exclusion_copy):
    with CorrectionSession(exclusion_copy) as session:
        plan=session.store.preview_terminal_import(CatalogSource('extra.xlsx','b'*64),(
            (2,Terminal('X01','Тест дивизиона','D1','Дивизион1','R','Демонстрационный регион')),
            (3,Terminal('X02','Тест другого региона','D2','Дивизион2','S','Другой регион'))))
        session.store.apply_terminal_import(plan,confirmation=plan.digest)
        run=session.store.start_run(SCOPE,'browser')
        for name,text in [('MSQ','0711GOJMSQ1'),('MSQ_LOWER','0711gojmsq1'),('BOTH_UNKNOWN','0711MSQXYZ1'),('MSQ_EXCLUDED','0711MSQGOJ2')]:
            session.store.observe(run,op(),MessageObservation(key(name),NOW,TextReading('complete',text),
                AuthorReading('Synthetic '+name,'message_header'),MessageTimeReading('Synthetic','2026-11-07T10:00','minute','+03:00')))
        session.store.finish_run(run,'succeeded')
        session.apply(entry(session,'LOWER'),'0311ROVMOI1','Старое исправление',op())
        session.exclude(entry(session,'MSQ_EXCLUDED'),'Старое исключение',op())
        old=session.store.flight_decision_snapshot()
        before=old_tables(exclusion_copy/'messages.sqlite3')
        session.store.enable_terminal_directory(exclusion_copy/'before-v9.sqlite3')
        assert session.store.flight_decision_snapshot()==old
        assert old_tables(exclusion_copy/'messages.sqlite3')==before
    yield exclusion_copy


def add(session,code='MSQ',**values):
    return session.add_terminal(operation_key=values.pop('operation_key',op()),code=code,
        name=values.pop('name','Минск'),country=values.pop('country','Беларусь'),**values)


def partition(session):
    v=session.projection();keys=[r.key for r in (*v.accepted,*v.clarification,*v.excluded)]
    assert len(keys)==len(set(keys))
    assert len(keys)+v.not_included==len(session.store.list_message_keys())
    return v


def test_add_unknown_reclassify_reopen_receipt_and_preserve_decisions(directory_copy):
    path=directory_copy/'messages.sqlite3';before=old_tables(path);operation=op()
    with CorrectionSession(directory_copy) as s:
        original=s.store.flight_decision_snapshot()
        assert 'unknown_terminal' in entry(s,'MSQ').reasons
        view,receipt=add(s,'msq',operation_key=operation)
        assert receipt['code']=='MSQ' and receipt['country_created']
        assert entry(s,'MSQ',True).organization_note.startswith('Историческая принадлежность не подтверждена')
        assert not entry(s,'MSQ',True).organization_confirmed
        assert 'format' in entry(s,'MSQ_LOWER').reasons
        assert 'unknown_terminal' in entry(s,'BOTH_UNKNOWN').reasons
        assert next(r for r in view.excluded if r.key[-1]=='MSQ_EXCLUDED').exclusion
        assert entry(s,'LOWER',True).correction
        assert s.store.flight_decision_snapshot()==original
        assert add(s,'msq',operation_key=operation)[1]['replayed']
        with pytest.raises(CatalogError,match='Ключ'):
            add(s,'MSQ',name='Другое',operation_key=operation)
        with pytest.raises(CatalogError,match='уже существует'):add(s,'MSQ')
        row=next(r for r in s.directory()['entries'] if r['code']=='MSQ')
        assert row['country']=='Беларусь' and row['organization_state']=='unknown'
        assert row['region_code'] is row['division_code'] is row['effective_from'] is None
        partition(s)
    with CorrectionSession(directory_copy) as s:
        assert entry(s,'MSQ',True) and len(s.directory()['operations'])==1
        assert len(s.directory()['countries'])==1
        s.apply(entry(s,'MSQ_LOWER'),'0711GOJMSQ1','Подтверждение после добавления',op())
        history=s.store.flight_decision_snapshot()['history']
        assert 'catalog_addition_id' not in history[0]['basis']
        assert history[-1]['basis']['catalog_addition_id']==1
    with CorrectionSession(directory_copy) as s:
        assert entry(s,'MSQ_LOWER',True).correction
        s.undo(entry(s,'MSQ_LOWER',True),'Вернуть исходное',op())
        assert 'format' in entry(s,'MSQ_LOWER').reasons
        s.undo_exclusion(next(r for r in s.projection().excluded if r.key[-1]=='MSQ_EXCLUDED'),'Вернуть запись',op())
        assert entry(s,'MSQ_EXCLUDED',True)
    assert old_tables(path)==before


def test_hierarchy_country_reuse_and_future_effective_date(directory_copy):
    with CorrectionSession(directory_copy) as s:
        add(s,'MSQ',organization_state='region_direct',region_code='R',effective_from='2026-11-08')
        row=next(r for r in s.directory()['entries'] if r['code']=='MSQ')
        assert not membership(row,date(2026,11,7)) and membership(row,date(2026,11,8))
        assert row['division_code'] is None and row['organization_state']=='region_direct'
        assert not entry(s,'MSQ',True).organization_confirmed
        add(s,'A02',country='беларусь',organization_state='division',region_code='R',division_code='D1')
        add(s,'A03',country='Беларусь',organization_state='division',region_code='R',division_code='D1',effective_from='2026-01-01')
        assert len(s.directory()['countries'])==1
        a02=next(r for r in s.directory()['entries'] if r['code']=='A02')
        assert not membership(a02,date(2026,11,7))
        for values in [dict(organization_state='division',region_code='R',division_code='D2'),
                       dict(organization_state='region_direct',region_code='UNKNOWN')]:
            with pytest.raises(CatalogError):add(s,'A04',**values)
        assert len(s.directory()['operations'])==3


@pytest.mark.parametrize('values',[
    dict(code=''),dict(code='MSQQ'),dict(code='МSQ'),dict(code='ßa'),dict(name=' '),dict(country=' '),
    dict(organization_state='unknown',region_code='R'),
    dict(organization_state='region_direct'),dict(organization_state='division',region_code='R'),
    dict(organization_state='region_direct',region_code='R',division_code='D1'),
    dict(organization_state='region_direct',region_code='R',effective_from='2026-02-30')])
def test_invalid_fields(values):
    with pytest.raises(CatalogError):request(**(dict(code='MSQ',name='Минск',country='Беларусь')|values))


def test_duplicate_existing_import_and_atomic_write_failure(directory_copy):
    with CorrectionSession(directory_copy) as s:
        before=s.directory();old=s.store.flight_decision_snapshot()
        with pytest.raises(CatalogError,match='уже существует'):add(s,'goj')
        db=s.store._connection
        def deny(action,arg,*_):
            return sqlite3.SQLITE_DENY if action==sqlite3.SQLITE_INSERT and arg=='directory_terminals' else sqlite3.SQLITE_OK
        db.set_authorizer(deny)
        with pytest.raises(Exception):add(s)
        db.set_authorizer(None)
        assert s.directory()==before and s.store.flight_decision_snapshot()==old
        assert not db.execute('SELECT * FROM directory_countries').fetchall()
        add(s)


def test_legacy_import_kept_and_manual_collision_not_silently_overwritten(directory_copy):
    with CorrectionSession(directory_copy) as s:
        add(s);before=s.directory()
        plan=s.store.preview_terminal_import(CatalogSource('new.xlsx','c'*64),((2,Terminal('B02','Legacy addition',None,None,'R','Демонстрационный регион')),))
        s.store.apply_terminal_import(plan,confirmation=plan.digest)
        plan=s.store.preview_terminal_import(CatalogSource('collision.xlsx','d'*64),((2,Terminal('MSQ','Не подменять',None,None,'R','Демонстрационный регион')),))
        with pytest.raises(CatalogError,match='пересекается'):s.store.apply_terminal_import(plan,confirmation=plan.digest)
        assert s.directory()['countries']==before['countries']
        assert next(r for r in s.directory()['entries'] if r['code']=='MSQ')['organization_state']=='unknown'


def test_confirmed_membership_is_separate_from_recognition_and_uncertain_reply(directory_copy,monkeypatch):
    from max_logistics_collector.storage import directory as domain
    with CorrectionSession(directory_copy) as s:
        for code in ('A02','B02'):
            add(s,code,organization_state='region_direct',region_code='R',effective_from='2026-11-01')
        run=s.store.start_run(SCOPE,'browser')
        s.store.observe(run,op(),MessageObservation(key('CONFIRMED_ORG'),NOW,TextReading('complete','0711A02B021'),
            message_time=MessageTimeReading('Synthetic','2026-11-07T10:00','minute','+03:00')))
        s.store.finish_run(run,'succeeded')
        assert entry(s,'CONFIRMED_ORG',True).organization_confirmed
        original=s.projection();operation=op();actual_projection=s.projection
        def lost_reply():raise OSError('injected response lost after commit')
        monkeypatch.setattr(s,'projection',lost_reply)
        with pytest.raises(OSError):add(s,'MSQ',operation_key=operation)
        monkeypatch.setattr(s,'projection',actual_projection)
        view,receipt=add(s,'MSQ',operation_key=operation)
        assert receipt['replayed'] and len(s.directory()['operations'])==3
        assert entry(s,'MSQ',True) and not entry(s,'MSQ',True).organization_confirmed
        partition(s)

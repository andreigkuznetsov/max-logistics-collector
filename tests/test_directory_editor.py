"""New editor states on a disposable v10 database, not the user's directory."""
from datetime import date
import sqlite3
import pytest
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.storage.directory import terminal_at
from max_logistics_collector.terminal_catalog import CatalogError,Terminal,CatalogSource
from tests.test_terminal_structure import structure_copy, row
from tests.test_terminal_directory import directory_copy
from tests.test_flight_exclusions import exclusion_copy
from tests.test_flight_corrections import editable, op, legacy, entry


def manage(s,kind,mode,code,values=None,**kw):
    return s.manage_directory(operation_key=kw.pop('operation_key',op()),entity_kind=kind,
        mode=mode,code=code,values=values,reason=kw.pop('reason','Подтверждено для теста'),
        expected_revision=kw.pop('expected_revision',s.directory()['revision']),**kw)


def chain(s):
    manage(s,'country','add','ZZ',dict(name='Тестовая страна'))
    manage(s,'region','add','ZZ-REG',dict(name='Тестовый регион',country_ref='ZZ'))
    manage(s,'division','add','ZZ-DIV',dict(name='Тестовый дивизион',region_code='ZZ-REG'))
    s.add_terminal(operation_key=op(),code='Z99',name='Тестовый терминал',country_ref='ZZ',
        organization_state='division',region_code='ZZ-REG',division_code='ZZ-DIV')


def test_edit_every_type_history_reopen_and_original_data(structure_copy):
    before=legacy(structure_copy/'messages.sqlite3')
    with CorrectionSession(structure_copy) as s:
        decisions=s.store.flight_decision_snapshot();chain(s)
        for kind,code,values in [('country','ZZ',dict(name='Исправленная страна')),
            ('region','ZZ-REG',dict(name='Исправленный регион',country_ref='ZZ')),
            ('division','ZZ-DIV',dict(name='Исправленный дивизион',region_code='ZZ-REG')),
            ('terminal','Z99',dict(name='Исправленный терминал',country_ref='ZZ'))]:
            old=s.directory();manage(s,kind,'edit',code,values)
            event=s.directory()['operations'][-1]
            assert event['request']['values']==values and event['request']['reason']
            raw=s.store._connection.execute('SELECT before_json,after_json FROM catalog_structure_events WHERE id=?',(event['id'],)).fetchone()
            assert raw[0]!=raw[1]
        expected=s.directory();assert s.store.flight_decision_snapshot()==decisions
    with CorrectionSession(structure_copy) as s:
        assert s.directory()==expected and s.store.flight_decision_snapshot()==decisions
        assert row(s,'Z99')['region']=='Исправленный регион'
    after=legacy(structure_copy/'messages.sqlite3')
    assert all(after[k]==v for k,v in before.items() if k!='catalog_structure_events')


def test_country_transition_correction_and_boundary_dates(structure_copy):
    with CorrectionSession(structure_copy) as s:
        original=row(s,'GOJ');country=original['country_ref'];region=original['region_code']
        s.change_membership(operation_key=op(),code='GOJ',mode='transfer',country_ref='BY',
            organization_state='region_direct',region_code='BY1',from_date='2026-11-07',reason='Перевод',expected_revision=s.directory()['revision'])
        d=s.directory();before=terminal_at(d,'GOJ',date(2026,11,6));on=terminal_at(d,'GOJ',date(2026,11,7));after=terminal_at(d,'GOJ',date(2026,11,8))
        assert before.country_code=='RU' and before.region_code==region
        assert on.country_code==after.country_code=='BY' and on.region_code==after.region_code=='BY1'
        manage(s,'terminal','edit','GOJ',dict(name='Новое имя',country_ref='BY'))
        assert terminal_at(s.directory(),'GOJ',date(2026,11,6)).country_code=='RU'
        manage(s,'region','add','R-CORRECT',dict(name='Исправленный старый регион',country_ref=country))
        bounds=[(p['start'],p['end']) for p in row(s,'GOJ')['periods']]
        s.change_membership(operation_key=op(),code='GOJ',mode='correct',country_ref=country,
            organization_state='region_direct',region_code='R-CORRECT',period_id=1,reason='Ошибка старого периода')
        assert [(p['start'],p['end']) for p in row(s,'GOJ')['periods']]==bounds
        assert terminal_at(s.directory(),'GOJ',date(2026,11,6)).region_code=='R-CORRECT'
        assert terminal_at(s.directory(),'GOJ',date(2026,11,7)).region_code=='BY1'
        saved=s.directory()
        with pytest.raises(CatalogError):s.change_membership(operation_key=op(),code='GOJ',mode='transfer',country_ref='BY',organization_state='region_direct',region_code='BY1',from_date='2026-11-07',reason='Пересечение')
        assert s.directory()==saved


def test_archive_restore_dependencies_and_known_codes(structure_copy):
    with CorrectionSession(structure_copy) as s:
        chain(s);decisions=s.store.flight_decision_snapshot();projection=s.projection()
        for kind,code in [('country','ZZ'),('region','ZZ-REG'),('division','ZZ-DIV')]:
            before=s.directory()
            with pytest.raises(CatalogError,match='зависимости'):manage(s,kind,'archive',code)
            assert s.directory()==before
        manage(s,'terminal','archive','Z99');assert row(s,'Z99')['archived']
        assert 'Z99' in s.store.known_terminal_codes()
        for kind,code in [('division','ZZ-DIV'),('region','ZZ-REG'),('country','ZZ')]:manage(s,kind,'archive',code)
        before=s.directory()
        with pytest.raises(CatalogError,match='Архив'):manage(s,'terminal','restore','Z99')
        with pytest.raises(CatalogError,match='Архив'):s.add_terminal(operation_key=op(),code='Z98',name='Новая связь',country_ref='ZZ')
        assert s.directory()==before
        for kind,code in [('country','ZZ'),('region','ZZ-REG'),('division','ZZ-DIV'),('terminal','Z99')]:manage(s,kind,'restore',code)
        manage(s,'terminal','archive','GOJ')
        assert s.projection()==projection and s.store.flight_decision_snapshot()==decisions
        assert terminal_at(s.directory(),'GOJ',date(2026,11,7)).confirmed
    with CorrectionSession(structure_copy) as s:assert row(s,'GOJ')['archived']


def test_parent_change_cannot_rewrite_historical_links(structure_copy):
    with CorrectionSession(structure_copy) as s:
        chain(s);before=s.directory()
        with pytest.raises(CatalogError,match='сохранённых связях'):manage(s,'region','edit','ZZ-REG',dict(name='Перенос',country_ref='BY'))
        with pytest.raises(CatalogError,match='сохранённых связях'):manage(s,'division','edit','ZZ-DIV',dict(name='Перенос',region_code='BY1'))
        with pytest.raises(CatalogError,match='исторической'):manage(s,'terminal','edit','Z99',dict(name='Перенос',country_ref='BY'))
        assert s.directory()==before


@pytest.mark.parametrize('reason',['','   ','x'*256])
def test_reason_validation(structure_copy,reason):
    with CorrectionSession(structure_copy) as s:
        before=s.directory()
        with pytest.raises(CatalogError):manage(s,'country','add','ZZ',dict(name='Тест'),reason=reason)
        assert s.directory()==before


def test_duplicate_invalid_and_idempotent_stale_requests(structure_copy):
    with CorrectionSession(structure_copy) as s:
        key=op();revision=s.directory()['revision'];kw=dict(operation_key=key,expected_revision=revision,reason='x'*255)
        manage(s,'country','add','ZZ',dict(name='Тест'),**kw);before=s.directory()
        assert manage(s,'country','add','ZZ',dict(name='Тест'),**kw)[1]['replayed']
        for code,values in [('ZZ',dict(name='Дубль')),('xxx',dict(name='Неверно')),('AB',dict(name=' ')),('AB',dict(name='Тест'))]:
            with pytest.raises(CatalogError):manage(s,'country','add',code,values)
        with pytest.raises(CatalogError,match='изменился'):manage(s,'country','add','XY',dict(name='Stale'),expected_revision=revision)
        assert s.directory()==before


@pytest.mark.parametrize('fault',['INSERT','COMMIT'])
def test_save_failure_atomic_and_retry(structure_copy,fault):
    with CorrectionSession(structure_copy) as s:
        before=s.directory();key=op();db=s.store._connection
        def deny(action,name,*_):
            return sqlite3.SQLITE_DENY if ((fault=='INSERT' and action==sqlite3.SQLITE_INSERT and name=='catalog_structure_events') or (fault=='COMMIT' and action==sqlite3.SQLITE_TRANSACTION and name=='COMMIT')) else sqlite3.SQLITE_OK
        db.set_authorizer(deny)
        try:
            with pytest.raises(Exception):manage(s,'country','add','ZZ',dict(name='Тест'),operation_key=key)
        finally:db.set_authorizer(None)
        assert s.directory()==before
        manage(s,'country','add','ZZ',dict(name='Тест'),operation_key=key)
        assert manage(s,'country','add','ZZ',dict(name='Тест'),operation_key=key)[1]['replayed']
    with CorrectionSession(structure_copy) as s:assert any(c['code']=='ZZ' for c in s.directory()['countries'])


def test_import_cannot_erase_manual_terminal_name(structure_copy):
    with CorrectionSession(structure_copy) as s:
        original=row(s,'GOJ');manage(s,'terminal','edit','GOJ',dict(name='Manual corrected',country_ref='RU'))
        before=s.directory()
        plan=s.store.preview_terminal_import(CatalogSource('synthetic.xlsx','e'*64),((2,Terminal('GOJ',original['name'],original['division_code'],original['division'],original['region_code'],original['region'])),))
        assert s.store.apply_terminal_import(plan,confirmation=plan.digest) is None
        plan=s.store.preview_terminal_import(CatalogSource('synthetic-change.xlsx','f'*64),((2,Terminal('GOJ','Different source name',original['division_code'],original['division'],original['region_code'],original['region'])),))
        with pytest.raises(CatalogError,match='вручную'):s.store.apply_terminal_import(plan,confirmation=plan.digest)
        assert s.directory()==before and row(s,'GOJ')['name']=='Manual corrected'
        unrelated=s.store.preview_terminal_import(CatalogSource('synthetic-unrelated.xlsx','a'*64),((2,Terminal('Z98','New source terminal',None,None,'SOURCE-NEW','Source region')),))
        s.store.apply_terminal_import(unrelated,confirmation=unrelated.digest)
        assert row(s,'GOJ')['name']=='Manual corrected' and row(s,'Z98')['source']=='import'


def test_archived_imported_region_cannot_be_restored_by_draft(structure_copy):
    with CorrectionSession(structure_copy) as s:
        plan=s.store.preview_terminal_import(CatalogSource('orphan.xlsx','1'*64),((2,Terminal('Z96','Orphan terminal',None,None,'ORPHAN','Orphan region')),))
        s.store.apply_terminal_import(plan,confirmation=plan.digest)
        manage(s,'terminal','archive','Z96');manage(s,'region','archive','ORPHAN');before=s.directory()
        with pytest.raises(CatalogError,match='архив'):
            s.add_terminal(operation_key=op(),code='Z97',name='Draft',country_ref='BY',organization_state='region_direct',region_code='ORPHAN',drafts=dict(region=[dict(code='ORPHAN',name='Orphan region',country_ref='BY')]))
        assert s.directory()==before
        manage(s,'region','restore','ORPHAN')
        s.add_terminal(operation_key=op(),code='Z97',name='Explicitly restored',country_ref='BY',organization_state='region_direct',region_code='ORPHAN',drafts=dict(region=[dict(code='ORPHAN',name='Orphan region',country_ref='BY')]))
        assert s.directory()['regions']['ORPHAN']['archived'] is False


def test_archived_legacy_country_cannot_be_replaced_by_draft(directory_copy):
    with CorrectionSession(directory_copy) as s:
        s.add_terminal(operation_key=op(),code='Z95',name='Legacy test',country='Legacy country')
        s.store.enable_catalog_structure(directory_copy/'before-alias.sqlite3');ref=row(s,'Z95')['country_ref']
        manage(s,'terminal','archive','Z95');manage(s,'country','archive',ref);before=s.directory()
        values=dict(operation_key=op(),code='Z97',name='Draft',country_ref='ZZ',drafts=dict(country=[dict(code='ZZ',name='Legacy country')]))
        with pytest.raises(CatalogError,match='архив'):s.add_terminal(**values)
        assert s.directory()==before
        manage(s,'country','restore',ref)
        s.add_terminal(**values)
        country=next(c for c in s.directory()['countries'] if c['ref']=='ZZ')
        assert country['archived'] is False and row(s,'Z95')['country_ref']=='ZZ'


@pytest.mark.parametrize('kind',['region','division'])
def test_unused_draft_cannot_create_child_of_archived_parent(structure_copy,kind):
    with CorrectionSession(structure_copy) as s:
        if kind=='region':
            manage(s,'country','add','ZZ',dict(name='Archived parent'));manage(s,'country','archive','ZZ')
            draft=dict(code='NEW-REG',name='Unused region',country_ref='ZZ')
        else:
            manage(s,'region','add','NEW-REG',dict(name='Archived region',country_ref='BY'));manage(s,'region','archive','NEW-REG')
            draft=dict(code='NEW-DIV',name='Unused division',region_code='NEW-REG')
        before=s.directory()
        with pytest.raises(CatalogError,match='архив'):
            s.add_terminal(operation_key=op(),code='Z97',name='Unrelated terminal',country_ref='BY',drafts={kind:[draft]})
        assert s.directory()==before


def test_manage_directory_respects_revoked_store_lifetime(structure_copy):
    from max_logistics_collector.storage.errors import StorageError
    with CorrectionSession(structure_copy) as s:
        store=s.store;revision=s.directory()['revision']
    before=(structure_copy/'messages.sqlite3').read_bytes()
    with pytest.raises(StorageError,match='lifetime'):
        store.manage_directory(operation_key=op(),entity_kind='country',mode='add',code='ZZ',values=dict(name='Revoked'),reason='Test',expected_revision=revision)
    assert (structure_copy/'messages.sqlite3').read_bytes()==before

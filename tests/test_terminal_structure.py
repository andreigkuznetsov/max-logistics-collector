"""v10 country/hierarchy drafts and explicit all-history/period semantics."""
from copy import deepcopy
from datetime import date
import sqlite3
import pytest
from max_logistics_collector.catalog_baseline import approved_structure
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.storage.directory import membership
from max_logistics_collector.terminal_catalog import CatalogError,Terminal,CatalogSource
from tests.test_terminal_directory import directory_copy,partition
from tests.test_flight_exclusions import exclusion_copy
from tests.test_flight_corrections import editable,op,entry,legacy


@pytest.fixture
def structure_copy(directory_copy):
    before=legacy(directory_copy/'messages.sqlite3')
    with CorrectionSession(directory_copy) as s:
        s.store.enable_catalog_structure(directory_copy/'before-v10.sqlite3')
        after=legacy(directory_copy/'messages.sqlite3')
        assert all(after[k]==v for k,v in before.items())
        plan=s.store.preview_catalog_baseline(approved_structure())
        assert not plan['receipt']['conflicts']
        s.store.apply_catalog_baseline(plan,confirmation=plan['digest'])
    yield directory_copy


def add(s,code='Z99',**kw):
    return s.add_terminal(operation_key=kw.pop('operation_key',op()),code=code,name=kw.pop('name','Test terminal'),country_ref=kw.pop('country_ref','BY'),**kw)


def row(s,code):return next(r for r in s.directory()['entries'] if r['code']==code)


def test_approved_manifest_and_idempotent_reconciliation(structure_copy):
    bundle=approved_structure();assert [len(g['terminals']) for g in bundle['groups']]==[22,16,1,2]
    codes={r['code']:r['name'] for g in bundle['groups'] for r in g['terminals']}
    assert len(codes)==41 and codes['SOK']=='Солигорск' and codes['GUY']=='Атырау'
    assert 'SOL' not in codes and 'GUW' not in codes
    with CorrectionSession(structure_copy) as s:
        before=s.directory();plan=s.store.preview_catalog_baseline(bundle)
        assert len(plan['receipt']['matched'])==41 and not plan['receipt']['added'] and not plan['receipt']['conflicts']
        assert s.store.apply_catalog_baseline(plan,confirmation=plan['digest'])['replayed']
        assert s.directory()==before
        assert row(s,'MSQ')['country_code']=='BY' and row(s,'MSQ')['region_code']=='BY1'
        assert row(s,'MSQ')['organization_state']=='region_direct'
        assert row(s,'ALA')['region_code']=='ALA'
        assert row(s,'GOJ')['country_code']=='RU'
        assert row(s,'X01')['country_code'] is None  # imported after the first batch
        assert membership(row(s,'GOJ'),date(1900,1,1))
        assert membership(row(s,'MSQ'),date(1900,1,1))
        assert entry(s,'MSQ',True).organization_confirmed
        assert entry(s,'MSQ_LOWER').reasons==('format',)
        assert entry(s,'LOWER',True).correction and s.projection().excluded
        partition(s)


def test_all_collisions_reported_and_atomic(structure_copy):
    with CorrectionSession(structure_copy) as s:
        before=s.directory();bundle=approved_structure()
        bundle['groups'][0]['terminals'][0]['name']='Conflict one'
        bundle['groups'][0]['terminals'][1]['name']='Conflict two'
        plan=s.store.preview_catalog_baseline(bundle)
        assert len(plan['receipt']['conflicts'])==2
        with pytest.raises(CatalogError,match='Конфликт'):s.store.apply_catalog_baseline(plan,confirmation=plan['digest'])
        assert s.directory()==before


def test_first_unknown_membership_transfer_and_correction_period(structure_copy):
    with CorrectionSession(structure_copy) as s:
        add(s);assert not membership(row(s,'Z99'),date(2020,1,1))
        change=dict(code='Z99',organization_state='region_direct',region_code='BY1',reason='Confirmation')
        s.store.change_terminal_membership(operation_key=op(),mode='establish',**change)
        assert membership(row(s,'Z99'),date(1900,1,1))
        add(s,'Z98',drafts=dict(region=[dict(code='BY-NEW',name='New Belarus region',country_ref='BY')]))
        s.store.change_terminal_membership(operation_key=op(),mode='transfer',from_date='2030-01-01',code='Z99',organization_state='region_direct',region_code='BY-NEW',reason='Confirmed transfer')
        from max_logistics_collector.storage.structure import _period_at
        assert _period_at(row(s,'Z99'),'2029-12-31')['region_code']=='BY1'
        assert _period_at(row(s,'Z99'),'2030-01-01')['region_code']=='BY-NEW'
        s.store.change_terminal_membership(operation_key=op(),mode='correct',period_id=1,code='Z99',organization_state='unknown',reason='Wrong old period')
        assert not membership(row(s,'Z99'),date(2020,1,1)) and membership(row(s,'Z99'),date(2030,1,1))
        events=s.directory()['operations'];assert events[-1]['request']['period_id']==1
        with pytest.raises(CatalogError):s.store.change_terminal_membership(operation_key=op(),mode='transfer',from_date='2029-01-01',**change)
    with CorrectionSession(structure_copy) as s:
        assert len(row(s,'Z99')['periods'])==2
        assert s.store.flight_decision_snapshot()


def test_drafts_atomic_failure_retry_reopen_and_decision_basis(structure_copy):
    before=legacy(structure_copy/'messages.sqlite3');operation=op()
    drafts=dict(country=[dict(code='ZZ',name='Synthetic country')],region=[dict(code='REGION-123',name='Synthetic region',country_ref='ZZ')],division=[dict(code='DIV/456',name='Synthetic division',region_code='REGION-123')])
    with CorrectionSession(structure_copy) as s:
        values=dict(country_ref='ZZ',drafts=drafts,organization_state='division',region_code='REGION-123',division_code='DIV/456',operation_key=operation)
        db=s.store._connection;db.set_authorizer(lambda action,arg,*_:sqlite3.SQLITE_DENY if action==sqlite3.SQLITE_INSERT and arg=='catalog_structure_events' else sqlite3.SQLITE_OK)
        try:
            with pytest.raises(Exception):add(s,**values)
        finally:db.set_authorizer(None)
        assert 'Z99' not in s.store.known_terminal_codes() and all(r['code']!='ZZ' for r in s.directory()['countries'])
        add(s,**values);assert add(s,**values)[1]['replayed']
        assert row(s,'Z99')['division_code']=='DIV/456' and membership(row(s,'Z99'),date(1900,1,1))
        s.apply(entry(s,'MSQ_LOWER'),'0711GOJMSQ1','Confirmed',op())
        decisions=s.store.flight_decision_snapshot()
        assert decisions['history'][-1]['basis']['structure_revision']==s.directory()['revision']
    with CorrectionSession(structure_copy) as s:
        assert s.store.flight_decision_snapshot()==decisions
        s.undo(entry(s,'MSQ_LOWER',True),'Undo',op());assert entry(s,'MSQ_LOWER').reasons==('format',)
    after=legacy(structure_copy/'messages.sqlite3')
    for k,v in before.items():
        if k not in ('flight_decisions','flight_decision_state','catalog_structure_events'):assert after[k]==v


@pytest.mark.parametrize('kw',[dict(code=''),dict(code='TOOLONG'),dict(name=' '),dict(country_ref=None),dict(organization_state='region_direct',region_code='ALA'),dict(organization_state='division',region_code='BY1',division_code='not-real')])
def test_validation_keeps_state(structure_copy,kw):
    with CorrectionSession(structure_copy) as s:
        before=s.directory()
        with pytest.raises(CatalogError):add(s,**kw)
        assert s.directory()==before


def test_import_preserves_structure_and_blocks_silent_membership_change(structure_copy):
    with CorrectionSession(structure_copy) as s:
        before=s.directory()
        plan=s.store.preview_terminal_import(CatalogSource('new.xlsx','c'*64),((2,Terminal('Z98','Later foreign',None,None,'NEW-REG','New region')),))
        s.store.apply_terminal_import(plan,confirmation=plan.digest)
        assert row(s,'Z98')['country_code'] is None and row(s,'GOJ')['country_code']=='RU'
        assert s.directory()['revision']==before['revision']+1
        change=s.store.preview_terminal_import(CatalogSource('change.xlsx','d'*64),((2,Terminal('GOJ','Test',None,None,'NEW-REG','New region')),))
        saved=legacy(structure_copy/'messages.sqlite3')
        with pytest.raises(CatalogError):s.store.apply_terminal_import(change,confirmation=change.digest)
        assert legacy(structure_copy/'messages.sqlite3')==saved
    with CorrectionSession(structure_copy) as s:assert row(s,'Z98')['country_code'] is None

def test_terminal_history_displays_verified_before_after_reason(structure_copy):
    from max_logistics_collector.directory_history_text import history_lines
    with CorrectionSession(structure_copy) as session:
        add(session,code='Z99',name='Заречный')
        session.manage_directory(operation_key=op(),entity_kind='terminal',mode='edit',
            code='Z99',values=dict(name='Заречный грузовой',country_ref='BY'),
            reason='Уточнено по реестру',expected_revision=session.directory()['revision'])
        record = row(session,'Z99')
        output = '\n'.join(history_lines(record['history']))
        assert 'Редактирование' in output
        assert 'Было: Заречный, действует' in output
        assert 'Стало: Заречный грузовой, действует' in output
        assert 'Причина: Уточнено по реестру' in output
        assert 'directory_edit' not in output and 'operation_key' not in output
        assert any(event['request']['kind']=='directory_edit' for event in record['history'])

def test_history_value_keeps_v9_period_region_and_division_names():
    from max_logistics_collector.storage.structure import _history_value
    record = dict(source='manual',name='Заречный',country_ref=None,
        legacy_basis=dict(regions={'R':dict(name='Старый округ')},
                          divisions={'D':dict(name='Старая линия')}),
        periods=[dict(start=None,end=None,region_code='R',division_code='D',
                      organization_state='division',legacy_basis=True)])
    state = dict(terminals={'Z99':record},countries={},
                 regions={'R':dict(name='Новый округ')},divisions={})
    value = _history_value(state,'terminal','Z99')['periods'][0]
    assert (value['region'],value['division'])==('Старый округ','Старая линия')


def test_qt_first_membership_keeps_all_history_and_comparison_omits_catalog(structure_copy,tmp_path):
    from datetime import date
    from PySide6.QtWidgets import QApplication,QComboBox,QLineEdit,QPushButton
    from max_logistics_collector.backup_comparison import differences
    from max_logistics_collector.directory_editor_desktop import make_membership_dialog

    app=QApplication.instance() or QApplication([])
    with CorrectionSession(structure_copy) as session:
        add(session,code='Z99',name='Береговой')
        copy=session.store.backup_to(tmp_path/'before.sqlite3')
        dialog=make_membership_dialog(None,session,lambda _:None,row(session,'Z99'))
        dialog.show();app.processEvents()
        periods=dialog.findChild(QComboBox,'membershipPeriod')
        assert periods.count()==1 and periods.currentText()=='Вся история'
        original=(row(session,'Z99')['periods'][0]['start'],row(session,'Z99')['periods'][0]['end'])
        for name,value in [('membershipOrganization','region_direct'),('membershipRegion','BY1')]:
            combo=dialog.findChild(QComboBox,name)
            index=combo.findData(value)
            assert index>=0
            combo.setCurrentIndex(index)
        dialog.findChild(QLineEdit,'directoryReason').setText('Членство подтверждено документами')
        dialog.findChild(QPushButton,'saveDirectory').click()
        assert not dialog.isVisible()
        terminal=row(session,'Z99')
        assert membership(terminal,date(1900,1,1))
        assert (terminal['periods'][0]['start'],terminal['periods'][0]['end'])==original==(None,None)
        add(session,code='Z98',name='Лесная станция')
        for mode in ('edit','archive','restore'):
            session.manage_directory(operation_key=op(),entity_kind='terminal',mode=mode,
                code='Z98',values=dict(name='Лесная грузовая',country_ref='BY') if mode=='edit' else None,
                reason='Обновление сведений',expected_revision=session.directory()['revision'])
        from contextlib import closing
        import sqlite3
        with closing(sqlite3.connect(copy.path.as_uri()+'?mode=ro',uri=True)) as previous:
            compared=differences(session.store._connection,previous,ui_offset='+03:00')
        assert compared.counts==(0,0,0,0,0)
        assert 'Береговой' not in compared.report_details
        assert 'Лесная грузовая' not in compared.report_details

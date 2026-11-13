"""Review regressions: healthy v9 historical hierarchy and preview/apply agreement."""
import pytest
from datetime import date
from dataclasses import replace
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.terminal_catalog import Terminal,CatalogSource,CatalogError
from max_logistics_collector.catalog_baseline import approved_structure
from max_logistics_collector.storage.directory import membership
from tests.test_terminal_directory import directory_copy,add as add_v9
from tests.test_flight_exclusions import exclusion_copy
from tests.test_flight_corrections import editable,op,legacy


@pytest.mark.parametrize('change',[
    ('D3','New division','R','Демонстрационный регион'),
    ('D1','Reused division','S','Другой регион'),
    ('D3','New division','T','New region'),
    ('D1','Renamed division','R','Renamed region'),
],ids=['missing-division','reused-code-other-parent','missing-region','renamed-labels'])
def test_healthy_v9_historical_manual_basis_migration_and_reopen(directory_copy,change):
    path=directory_copy/'messages.sqlite3'
    with CorrectionSession(directory_copy) as s:
        add_v9(s,'Z94',name='Historical terminal',country='Legacy geography',organization_state='division',region_code='R',division_code='D1',effective_from='2030-01-01')
        old=next(r for r in s.directory()['entries'] if r['code']=='Z94');basis=old['source_import_id']
        div,dname,reg,rname=change
        rows=((2,Terminal('X01','Тест дивизиона',div,dname,reg,rname)),)
        if rname=='Renamed region':
            rows=tuple((i,replace(r,region=rname,division=dname if r.division_code=='D1' else r.division)) for i,r in enumerate(s.store.list_terminals(),2) if r.region_code=='R')
        plan=s.store.preview_terminal_import(CatalogSource('later.xlsx','e'*64),rows)
        assert not plan.errors;s.store.apply_terminal_import(plan,confirmation=plan.digest)
    # The source state must be independently healthy under its own version contract.
    with CorrectionSession(directory_copy) as s:
        assert next(r for r in s.directory()['entries'] if r['code']=='Z94')['division']=='Дивизион1'
        before=legacy(path);decisions=s.store.flight_decision_snapshot()
        s.store.enable_catalog_structure(directory_copy/'historical-before-v10.sqlite3')
        row=next(r for r in s.directory()['entries'] if r['code']=='Z94')
        assert (row['region_code'],row['region'],row['division_code'],row['division'])==('R','Демонстрационный регион','D1','Дивизион1')
        assert row['legacy_basis']['source_import_id']==basis
        assert row['legacy_basis']['operation']['request']['effective_from']=='2030-01-01'
        assert row['periods'][0]['legacy_basis'] and membership(row,date(1900,1,1))
        assert s.store.flight_decision_snapshot()==decisions
        assert all(legacy(path)[k]==v for k,v in before.items())
    with CorrectionSession(directory_copy) as s:
        row=next(r for r in s.directory()['entries'] if r['code']=='Z94');assert row['division']=='Дивизион1'
        native=s.store.backup_to(directory_copy/'healthy-v10-native.sqlite3');assert native.schema_version==10


def test_legacy_geography_baseline_preview_apply_and_current_constraints(directory_copy):
    with CorrectionSession(directory_copy) as s:
        add_v9(s,'Z94',country='Legacy geography',organization_state='region_direct',region_code='R')
        before=legacy(directory_copy/'messages.sqlite3');decisions=s.store.flight_decision_snapshot()
        s.store.enable_catalog_structure(directory_copy/'legacy-geo-before-v10.sqlite3')
        plan=s.store.preview_catalog_baseline(approved_structure());assert not plan['receipt']['conflicts']
        s.store.apply_catalog_baseline(plan,confirmation=plan['digest'])
        directory=s.directory();row=next(r for r in directory['entries'] if r['code']=='Z94')
        assert row['country']=='Legacy geography' and row['region']=='Демонстрационный регион'
        assert row['legacy_basis']['source_import_id'] is not None
        assert s.store.flight_decision_snapshot()==decisions
        # A legacy period is not permission to create new contradictory links or to transfer silently.
        with pytest.raises(CatalogError,match='другой стране'):
            s.add_terminal(operation_key=op(),code='Z95',name='New',country_ref=row['country_ref'],organization_state='region_direct',region_code='R')
        with pytest.raises(CatalogError,match='другой стране'):
            s.store.change_terminal_membership(operation_key=op(),code='Z94',mode='transfer',from_date='2030-01-01',organization_state='region_direct',region_code='R',reason='Current constraints')
        with pytest.raises(CatalogError,match='другой стране'):
            s.store.change_terminal_membership(operation_key=op(),code='Z94',mode='correct',period_id=1,organization_state='region_direct',region_code='R',reason='No inherited legacy privilege')
        assert all(legacy(directory_copy/'messages.sqlite3')[k]==v for k,v in before.items())
    with CorrectionSession(directory_copy) as s:assert next(r for r in s.directory()['entries'] if r['code']=='Z94')['country']=='Legacy geography'


def test_historical_basis_details_show_frozen_labels_and_source(app,directory_copy,monkeypatch):
    from PySide6.QtWidgets import QTextEdit
    from PySide6.QtTest import QTest
    from PySide6.QtGui import QDesktopServices
    from max_logistics_collector.terminal_desktop import make_terminal_details
    monkeypatch.setattr(QDesktopServices,'openUrl',lambda *_:pytest.fail('No external URL'))
    with CorrectionSession(directory_copy) as s:
        add_v9(s,'Z94',country='Legacy geography',organization_state='division',region_code='R',division_code='D1')
        plan=s.store.preview_terminal_import(CatalogSource('later.xlsx','f'*64),((2,Terminal('X01','Тест дивизиона','D3','New division','T','New region')),))
        s.store.apply_terminal_import(plan,confirmation=plan.digest);s.store.enable_catalog_structure(directory_copy/'details-before-v10.sqlite3')
        row=next(r for r in s.directory()['entries'] if r['code']=='Z94');d=make_terminal_details(None,row);d.show();assert QTest.qWaitForWindowExposed(d,5000)
        text=d.findChild(QTextEdit,'terminalDetailsText').toPlainText()
        assert 'Историческое основание прежней карточки: импорт' in text
        assert 'Дивизион1' in text and 'Демонстрационный регион' in text
        assert 'D1' in text and 'Вся история' in text;d.close()


from tests.test_offline_desktop import app


def test_preview_reports_new_card_conflict_with_confirmed_russian_region(directory_copy):
    with CorrectionSession(directory_copy) as s:
        s.store.enable_catalog_structure(directory_copy/'preview-before-v10.sqlite3')
        # Before first baseline the legacy region has no confirmed country. This is a valid API state.
        s.add_terminal(operation_key=op(),code='Z95',name='Later foreign terminal',country_ref='ZZ',drafts=dict(country=[dict(code='ZZ',name='Synthetic foreign country')]),organization_state='region_direct',region_code='R')
        before=s.directory()
        plan=s.store.preview_catalog_baseline(approved_structure())
        assert any('Итоговая проверка структуры' in reason for reason in plan['receipt']['conflicts'])
        with pytest.raises(CatalogError):s.store.apply_catalog_baseline(plan,confirmation=plan['digest'])
        assert s.directory()==before

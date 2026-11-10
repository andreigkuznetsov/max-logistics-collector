"""Sanitized catalog/workbooks only. No user database, workbook or browser."""
from dataclasses import replace
from datetime import UTC,date,datetime,timedelta
import hashlib
from uuid import uuid4
import pytest
from openpyxl import Workbook,load_workbook
from max_logistics_collector.terminal_catalog import (HEADERS,Terminal,CatalogSource,CatalogError,read_workbook,make_plan)
from max_logistics_collector.catalog_import import preview_file,save_plan,apply_file
from max_logistics_collector.storage import open_store,RunScope,MessageKey,MessageObservation,TextReading,AuthorReading,RunStateError,StorageError
from max_logistics_collector.managed import bootstrap_store,managed_open
from max_logistics_collector.backup import BackupError
from max_logistics_collector.flight_candidates import parse_candidates
from max_logistics_collector.private_files import private_directory

A=Terminal('AAA','Branch A','D_A','Division A','R_A','Region A')
B=Terminal('B01','Branch B',None,None,'R_A','Region A')
SOURCE=CatalogSource('sanitized.xlsx','a'*64)
SCOPE=RunScope('max','max_link','TEST')
KEY=MessageKey('max','max_link','TEST','MSG')

def workbook(path,rows):
    wb=Workbook();ws=wb.active;ws.title='Справочник';ws.append(HEADERS)
    for row in rows:ws.append(row)
    other=wb.create_sheet('Ignore');other.append(['=BAD()','private not imported'])
    wb.save(path);wb.close();return path

@pytest.fixture
def ready(tmp_path):
    db=tmp_path/'db.sqlite3';control=tmp_path/'control'
    with open_store(db,create=True) as store:
        run=store.start_run(SCOPE,'browser')
        store.observe(run,'original',MessageObservation(KEY,datetime.now(UTC),TextReading('complete','=Original\ntext')))
        store.finish_run(run,'succeeded')
    sid=bootstrap_store(db,profile_dir=control).storage_id
    with managed_open(sid,profile_dir=control) as store:
        store.enable_reply_authors(tmp_path/'v1.sqlite3')
        original=store.get_message(KEY),store.list_versions(KEY),store.list_run_observations(run)
        store.enable_terminal_catalog(tmp_path/'v2.sqlite3')
    return db,control,sid,run,original


def plan(store,rows=(A,B),source=SOURCE):
    return store.preview_terminal_import(source,tuple(enumerate(rows,2)))


def test_128_rows_case_normalization_and_only_named_sheet(tmp_path):
    # 26*26 available unique three-letter codes, plus A00 form in separate tests.
    rows=[(f'A{chr(65+i//26)}{chr(65+i%26)}'.lower(),f'Branch {i}',None,None,'r_a','Region A') for i in range(128)]
    src,data,errors=read_workbook(workbook(tmp_path/'catalog.xlsx',rows))
    p=make_plan(src,data,(),'zero',errors)
    assert len(p.additions)==128 and not p.errors
    assert len({r.code for _,r in p.rows})==128
    assert all(r.division is None for _,r in p.rows)
    assert p.source.worksheet=='Справочник'

@pytest.mark.parametrize('row,reason',[
    (('AAA','',None,None,'R','Region'),'invalid_name'),
    (('AA1','Branch',None,None,'R','Region'),'invalid_terminal_code'),
    (('AAA','Branch','D',None,'R','Region'),'incomplete_division'),
    (('AAA','Branch',None,None,'R',None),'invalid_region'),
    (('AAA','=FORMULA()',None,None,'R','Region'),'invalid_cells'),
    (('AAA',23,None,None,'R','Region'),'nontext_value')])
def test_invalid_rows_reported_not_silently_imported(tmp_path,row,reason):
    _,rows,errors=read_workbook(workbook(tmp_path/'bad.xlsx',[row]))
    assert not rows and any(reason in e and 'row:2:' in e for e in errors)


def test_preview_apply_history_idempotence_omission_and_reopen(ready,tmp_path):
    db,control,sid,run,original=ready
    with managed_open(sid,profile_dir=control) as store:
        p=plan(store);assert len(p.additions)==2 and p.errors==()
        assert store.list_terminals()==() and store.list_terminal_imports()==()
        with pytest.raises(CatalogError,match='confirmation'):store.apply_terminal_import(p,confirmation='wrong')
        assert store.apply_terminal_import(p,confirmation=p.digest)==1
        repeat=plan(store);assert len(repeat.unchanged)==2
        before=store.list_terminal_history(),store.list_terminal_imports()
        assert store.apply_terminal_import(repeat,confirmation=repeat.digest) is None
        assert (store.list_terminal_history(),store.list_terminal_imports())==before
        changed=replace(B,name='Branch B updated')
        update=plan(store,(changed,));assert update.changes==('B01',)
        assert store.apply_terminal_import(update,confirmation=update.digest)==2
        assert {r.code for r in store.list_terminals()}=={'AAA','B01'}
        assert [r['name'] for r in store.list_terminal_history('B01')]==['Branch B','Branch B updated']
        assert store.list_terminal_imports()[1]['source_sha256']=='a'*64
        assert (store.get_message(KEY),store.list_versions(KEY),store.list_run_observations(run))==original
    with managed_open(sid,profile_dir=control) as store:
        assert len(store.list_terminals())==2 and len(store.list_terminal_history())==3
        assert (store.get_message(KEY),store.list_versions(KEY),store.list_run_observations(run))==original

@pytest.mark.parametrize('rows,reason',[
    ((A,A),'duplicate_terminal_code'),
    ((A,replace(B,region='Different')),'region_code_name_conflict'),
    ((A,replace(B,region_code='R_B')),'region_name_code_conflict'),
    ((A,replace(B,division_code='D_A',division='Other')),'division_name_or_region_conflict'),
    ((A,replace(B,division_code='D_A',division='Division A',region_code='R_B',region='Region B')),'division_name_or_region_conflict')])
def test_conflicts_refuse_entire_batch(ready,rows,reason):
    db,control,sid,_,_=ready;before=db.read_bytes()
    with managed_open(sid,profile_dir=control) as store:
        p=plan(store,rows);assert any(reason in e for e in p.errors)
        with pytest.raises(CatalogError):store.apply_terminal_import(p,confirmation=p.digest)
        assert not store.list_terminals() and not store.list_terminal_imports()
    assert db.read_bytes()==before


def test_merged_existing_rows_validated_and_stale_plan_rejected(ready):
    _,control,sid,_,_=ready
    with managed_open(sid,profile_dir=control) as store:
        p=plan(store);store.apply_terminal_import(p,confirmation=p.digest)
        stale=plan(store,(replace(B,name='Changed'),))
        p=plan(store,(replace(A,name='Changed A'),));store.apply_terminal_import(p,confirmation=p.digest)
        with pytest.raises(CatalogError,match='stale'):store.apply_terminal_import(stale,confirmation=stale.digest)
        p=plan(store,(replace(B,region='Wrong region'),))
        assert p.errors


def test_mid_batch_failure_rolls_back_all_rows_and_import(ready,monkeypatch):
    _,control,sid,_,_=ready
    from max_logistics_collector.storage import catalog
    with managed_open(sid,profile_dir=control) as store:
        p=plan(store)
        insert=catalog._insert_version
        calls=[]
        def fail_second(*args):
            calls.append(args)
            if len(calls)==2:raise RuntimeError('second row failed')
            return insert(*args)
        monkeypatch.setattr(catalog,'_insert_version',fail_second)
        with pytest.raises(RuntimeError,match='second row failed'):store.apply_terminal_import(p,confirmation=p.digest)
        assert len(calls)==2
        assert not store.list_terminals() and not store.list_terminal_imports()


def test_explicit_migration_backup_failure_active_run_and_rollback(ready,tmp_path,monkeypatch):
    db,control,sid,_,_=ready
    # Use the pre-v3 native backup as an independent v2 store.
    copy=tmp_path/'v2.sqlite3';cp=tmp_path/'copy-control';csid=bootstrap_store(copy,profile_dir=cp).storage_id
    before=copy.read_bytes();taken=tmp_path/'taken';taken.write_text('occupied')
    with managed_open(csid,profile_dir=cp) as store:
        with pytest.raises(BackupError):store.enable_terminal_catalog(taken)
        assert store.list_terminals()==()
        from max_logistics_collector.storage import sqlite as impl
        original=impl._check_schema
        def fail(connection,**kw):
            if connection.execute('PRAGMA user_version').fetchone()[0]==3:raise RuntimeError('injected')
            return original(connection,**kw)
        with monkeypatch.context() as patch:
            patch.setattr(impl,'_check_schema',fail)
            with pytest.raises(RuntimeError,match='injected'):store.enable_terminal_catalog(tmp_path/'rollback.sqlite3')
        assert store.list_terminals()==()
    assert copy.read_bytes()==before
    with managed_open(csid,profile_dir=cp) as store:
        run=store.start_run(SCOPE,'browser')
        with pytest.raises(RunStateError):store.enable_terminal_catalog(tmp_path/'active.sqlite3')
        store.finish_run(run,'failed',error_code='test')


def test_v3_backup_b5_restore_activation_and_reply_observation(ready,tmp_path):
    from max_logistics_collector.restore_candidate import restore_preparation
    from max_logistics_collector.restore_activation import activate_candidate
    db,control,sid,run,original=ready
    with managed_open(sid,profile_dir=control) as store:
        p=plan(store);store.apply_terminal_import(p,confirmation=p.digest)
        expected=store.list_terminals(),store.list_terminal_history(),store.list_terminal_imports()
        r=store.start_run(SCOPE,'browser')
        store.observe(r,'reply',MessageObservation(KEY,datetime.now(UTC),TextReading('absent'),AuthorReading('Author','reply_panel')))
        store.finish_run(r,'succeeded')
        msg=store.get_message(KEY)
        backup=store.backup_to(tmp_path/'v3.sqlite3');assert backup.schema_version==3
        bid=str(uuid4());store.publish_backup(bid)
    with restore_preparation(sid,profile_dir=control) as session:
        selection=session.inspect_backup(bid)
        candidate=session.prepare_backup(selection,str(uuid4()),confirm_data_loss=True)
    with open_store(candidate.path) as store:
        assert (store.list_terminals(),store.list_terminal_history(),store.list_terminal_imports())==expected
        assert store.get_message(KEY)==msg
    activate_candidate(sid,candidate.attempt_id,str(uuid4()),candidate.report_sha256,
        confirm_restore=True,confirm_format_migration=True,profile_dir=control)
    with managed_open(sid,profile_dir=control) as store:
        assert (store.list_terminals(),store.list_terminal_history(),store.list_terminal_imports())==expected
        assert store.get_message(KEY)==msg


def test_file_preview_receipt_requires_explicit_unchanged_apply(ready,tmp_path):
    _,control,sid,_,_=ready
    private=tmp_path/'private';private_directory(private,exclusive=True)
    path=workbook(private/'catalog.xlsx',[('aaa','Branch A',None,None,'R_A','Region A')])
    with managed_open(sid,profile_dir=control) as store:
        p=preview_file(store,path);save_plan(p,private/'plan.json')
        assert not store.list_terminals()
        apply_file(store,path,private/'plan.json',p.digest)
        assert store.list_terminals()[0].code=='AAA'
        with pytest.raises(CatalogError,match='changed_since'):apply_file(store,path,private/'plan.json',p.digest)

@pytest.mark.parametrize('delta,accepted',[(-11,False),(-10,True),(10,True),(11,False)])
def test_year_rule_calendar_distance_inclusive(delta,accepted):
    context=date(2026,11,15);d=context+timedelta(days=delta)
    c,=parse_candidates(d.strftime('%d%m')+'AAAB011',context,{'AAA','B01'})
    assert c.flight_date==(d if accepted else None)
    assert ('year_unconfirmed' in c.reasons)==(not accepted)
    assert c.proposed_date is None

@pytest.mark.parametrize('raw,context,expected',[
    ('2810OVBMOI2',date(2026,11,2),date(2026,10,28)),
    ('3112AAAB011',date(2027,1,2),date(2026,12,31)),
    ('0101AAAB011',date(2026,12,30),date(2027,1,1)),
    ('2902AAAB011',date(2024,3,1),date(2024,2,29)),
    ('2902AAAB011',date(2025,3,1),None),
    ('3102AAAB011',date(2026,3,1),None)])
def test_year_transitions_and_invalid_calendars(raw,context,expected):
    c,=parse_candidates(raw,context);assert c.flight_date==expected
    if expected:assert c.date_basis=='message_date_unique_within_10_calendar_days'


def test_explicit_year_never_replaced_by_nearer_year():
    c,=parse_candidates('010126AAAB011',date(2027,1,1));assert c.flight_date==date(2026,1,1)


def test_corrupt_catalog_history_is_refused_by_managed_and_backup(ready,tmp_path):
    from max_logistics_collector.storage.health import validate_history
    import sqlite3
    db,control,sid,_,_=ready
    with managed_open(sid,profile_dir=control) as store:
        p=plan(store);store.apply_terminal_import(p,confirmation=p.digest)
        # Fault injection into synthetic state only, never an import API shortcut.
        store._connection.execute("UPDATE terminal_versions SET region='Conflict' WHERE code='B01'")
        with pytest.raises(StorageError):store.backup_to(tmp_path/'broken.sqlite3')
    with pytest.raises(StorageError):
        with managed_open(sid,profile_dir=control):pass


def test_v1_catalog_read_is_empty_and_apply_requires_explicit_upgrade(tmp_path):
    with open_store(tmp_path/'v1.sqlite3',create=True) as store:
        assert store.list_terminals()==() and store.list_terminal_imports()==()
        p=plan(store)
        with pytest.raises(CatalogError,match='migration'):store.apply_terminal_import(p,confirmation=p.digest)


def test_catalog_cli_does_not_echo_private_invalid_arguments(capsys):
    from max_logistics_collector.catalog_import import main
    assert main(['--secret','PRIVATE_MARKER'])==1
    captured=capsys.readouterr()
    assert 'PRIVATE_MARKER' not in captured.out+captured.err
    assert 'catalog_import_failed' in captured.out


@pytest.mark.parametrize('column,value',[
    ('plan_sha256','z'*64),('row_count',2.5)])
def test_history_health_rejects_noncanonical_import_metadata(ready,tmp_path,column,value):
    db,control,sid,_,_=ready
    with managed_open(sid,profile_dir=control) as store:
        p=plan(store);store.apply_terminal_import(p,confirmation=p.digest)
        # Synthetic corruption, not an application import shortcut.
        store._connection.execute(f'UPDATE terminal_imports SET {column}=?',(value,))
        with pytest.raises(StorageError):store.backup_to(tmp_path/'corrupt-copy.sqlite3')
    with pytest.raises(StorageError):
        with managed_open(sid,profile_dir=control):pass


def test_hierarchy_codes_have_no_unagreed_terminal_style_regex(ready):
    _,control,sid,_,_=ready
    with managed_open(sid,profile_dir=control) as store:
        row=replace(A,division_code='D-1',region_code='01')
        p=plan(store,(row,));assert not p.errors
        store.apply_terminal_import(p,confirmation=p.digest)
    with managed_open(sid,profile_dir=control) as store:
        assert store.list_terminals()==(row,)


def test_enable_cli_rejects_git_destination_before_opening_store(tmp_path,monkeypatch,capsys):
    from max_logistics_collector import catalog_import as cli
    root=tmp_path/'synthetic-repository';private_directory(root,exclusive=True)
    (root/'.git').mkdir()
    opened=[]
    def forbidden(*args,**kwargs):
        opened.append(True)
        raise AssertionError('Store must not be opened')
    monkeypatch.setattr(cli,'managed_open',forbidden)
    dest=root/'backup.sqlite3'
    assert cli.main(['enable','--storage-id','unused','--control',str(tmp_path/'control'),'--backup',str(dest)])==1
    assert not opened and not dest.exists() and 'failed' in capsys.readouterr().out


def test_enable_cli_checks_private_acl_before_opening_store(tmp_path,monkeypatch,capsys):
    from max_logistics_collector import catalog_import as cli
    from max_logistics_collector.private_files import PrivateDirectoryError
    checked=[];opened=[]
    def deny(path):checked.append(path);raise PrivateDirectoryError('synthetic public ACL')
    def forbidden(*args,**kwargs):opened.append(True);raise AssertionError('must not open')
    monkeypatch.setattr(cli,'check_private',deny);monkeypatch.setattr(cli,'managed_open',forbidden)
    dest=tmp_path/'backup.sqlite3'
    assert cli.main(['enable','--storage-id','unused','--control',str(tmp_path/'control'),'--backup',str(dest)])==1
    assert checked==[dest.parent] and not opened and not dest.exists()


def test_enable_cli_valid_private_backup_is_readable_and_preserves_source(ready,tmp_path,capsys):
    from max_logistics_collector.catalog_import import main
    from max_logistics_collector.private_files import check_private
    db,control,sid,_,_=ready
    # Copy v2 already produced by the native migration backup fixture.
    cp=tmp_path/'v2-control';source=tmp_path/'v2.sqlite3'
    copied_id=bootstrap_store(source,profile_dir=cp).storage_id
    private=tmp_path/'private-backup';private_directory(private,exclusive=True)
    dest=private/'before-v3.sqlite3'
    assert main(['enable','--storage-id',copied_id,'--control',str(cp),'--backup',str(dest)])==0
    check_private(dest)
    with open_store(dest) as store:
        assert store.list_terminals()==() and store.get_message(KEY).current_version.text=='=Original\ntext'
    with managed_open(copied_id,profile_dir=cp) as store:
        assert store.list_terminals()==() and store.get_message(KEY).current_version.text=='=Original\ntext'

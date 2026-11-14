"""New journal states through public backup/health, decisions and actual XLSX readback."""
from datetime import date,timedelta
from contextlib import closing
import sqlite3
import pytest
from openpyxl import load_workbook
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.offline_excel import prepare_export,write_export
from max_logistics_collector.storage import open_store,MessageObservation,TextReading,MessageTimeReading
from max_logistics_collector.managed import managed_open
from max_logistics_collector.restore_candidate import restore_preparation
from max_logistics_collector.restore_activation import activate_candidate
from tests.test_terminal_structure import structure_copy,row
from tests.test_terminal_directory import directory_copy
from tests.test_flight_exclusions import exclusion_copy
from tests.test_flight_corrections import editable,entry,op,legacy
from tests.test_directory_editor import manage,chain
from tests.offline_fixture import key,SCOPE,NOW


def test_new_states_backup_restore_health_and_decisions(structure_copy,tmp_path):
    with CorrectionSession(structure_copy) as s:
        chain(s);manage(s,'terminal','archive','Z99')
        manage(s,'country','edit','BY',dict(name='Belarus corrected'))
        s.change_membership(operation_key=op(),code='GOJ',mode='transfer',country_ref='BY',organization_state='region_direct',region_code='BY1',from_date='2026-11-07',reason='Confirmed')
        expected=s.directory();decisions=s.store.flight_decision_snapshot();old=legacy(structure_copy/'messages.sqlite3')
        direct=s.store.backup_to(tmp_path/'new-states.sqlite3');assert direct.schema_version==10
        sid=s.store.storage_identity()['storage_id'];bid=op();s.store.publish_backup(bid)
    with open_store(direct.path) as store:
        assert store.terminal_directory_snapshot()==expected and store.flight_decision_snapshot()==decisions
    with restore_preparation(sid,profile_dir=structure_copy/'control') as r:
        candidate=r.prepare_backup(r.inspect_backup(bid),op(),confirm_data_loss=True)
    result=activate_candidate(sid,candidate.attempt_id,op(),candidate.report_sha256,confirm_restore=True,confirm_format_migration=True,profile_dir=structure_copy/'control')
    assert result.state=='active'
    with managed_open(sid,profile_dir=structure_copy/'control') as store:
        assert store.terminal_directory_snapshot()==expected and store.flight_decision_snapshot()==decisions
        assert legacy(candidate.path)==old


def test_historical_excel_decisions_and_existing_book_unchanged(structure_copy):
    with CorrectionSession(structure_copy) as s:
        # Three real saved messages straddling the inclusive transition day.
        run=s.store.start_run(SCOPE,'browser')
        for day in (6,7,8):
            s.store.observe(run,op(),MessageObservation(key('TRANSFER'+str(day)),NOW+timedelta(minutes=day),
                TextReading('complete',f'{day:02d}11GOJMSQ1'),message_time=MessageTimeReading('Synthetic',f'2026-11-{day:02d}T09:10','minute','+03:00')))
        s.store.finish_run(run,'succeeded')
        period=(date(2026,11,6),date(2026,11,8))
        def export(name):
            b=prepare_export(s.saved_snapshot(),period=period,ui_offset='+03:00');p=s.workspace/name;write_export(b,p)
            wb=load_workbook(p);assert len(list(wb['Принятые'].values))-1==b.summary.total==b.monthly.total;wb.close()
            return b,p
        before,path=export('before-editor.xlsx');saved=path.read_bytes();decisions=s.store.flight_decision_snapshot()
        s.change_membership(operation_key=op(),code='GOJ',mode='transfer',country_ref='BY',organization_state='region_direct',region_code='BY1',from_date='2026-11-07',reason='Confirmed')
        after,_=export('after-editor.xlsx')
        routes={r.key[-1]:r.route[0] for r in after.projection.accepted}
        assert routes['TRANSFER6'].country_code=='RU'
        assert routes['TRANSFER7'].country_code==routes['TRANSFER8'].country_code=='BY'
        assert before.summary.total==after.summary.total and path.read_bytes()==saved
        manage(s,'terminal','archive','GOJ');archived,_=export('archive-editor.xlsx')
        assert archived.sheets['Принятые']==after.sheets['Принятые']
        assert s.store.flight_decision_snapshot()==decisions
        # Existing correction/undo and exclusion/undo still use the same message ledger.
        count=archived.summary.total;s.apply(entry(s,'MSQ_LOWER'),'0711GOJMSQ1','Confirmed',op())
        assert export('correct-editor.xlsx')[0].summary.total==count+1
        s.undo(entry(s,'MSQ_LOWER',True),'Undo',op());assert export('undo-editor.xlsx')[0].summary.total==count
        s.exclude(entry(s,'MSQ_LOWER'),'Not flight',op());assert export('exclude-editor.xlsx')[0].summary.total==count
    with CorrectionSession(structure_copy) as s:
        excluded=next(r for r in s.projection().excluded if r.key[-1]=='MSQ_LOWER')
        s.undo_exclusion(excluded,'Undo exclusion',op());assert entry(s,'MSQ_LOWER').reasons==('format',)
        assert path.read_bytes()==saved


@pytest.mark.parametrize('tamper',[
    "UPDATE catalog_structure_events SET after_json=json_set(after_json,'$.terminals.GOJ.archived',1) WHERE id=(SELECT MAX(id) FROM catalog_structure_events)",
    "UPDATE catalog_structure_events SET request_json=json_set(request_json,'$.as_of','invalid') WHERE id=(SELECT MAX(id) FROM catalog_structure_events)"
])
def test_public_reopen_rejects_tampered_editor_event(structure_copy,tamper):
    with CorrectionSession(structure_copy) as s:manage(s,'terminal','archive','GOJ')
    with closing(sqlite3.connect(structure_copy/'messages.sqlite3')) as db:db.execute(tamper);db.commit()
    with pytest.raises(Exception):CorrectionSession(structure_copy)

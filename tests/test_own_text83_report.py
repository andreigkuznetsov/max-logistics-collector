from dataclasses import asdict
from pathlib import Path
from datetime import timedelta
import json
import pytest
import own_text83 as task
import own_text83_report as reporting
from max_logistics_collector.desktop_workspace import create_copy,DesktopSession
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.storage import MessageObservation,TextReading,MessageTimeReading
from tests.offline_fixture import populate,key,SCOPE,NOW
from openpyxl import load_workbook


@pytest.mark.parametrize('continuation',[False,True])
def test_private_report_manual_unknown_time_reopen_and_full_partition(tmp_path,continuation):
    source=populate(tmp_path/'source.sqlite3');work=tmp_path/'work';create_copy(source,work)
    with DesktopSession(work) as s:
        s.store.enable_flight_decisions(tmp_path/'v7.sqlite3')
        run=s.store.start_run(SCOPE,'browser')
        for i in range(170):s.store.observe(run,str(i),MessageObservation(key('NULL-'+str(i)),NOW,TextReading('absent'),message_time=MessageTimeReading('saved','2026-11-07T09:10','minute','+03:00')))
        s.store.finish_run(run,'succeeded')
        targets=[key('EMPTY')]+[key('NULL-'+str(i)) for i in range(170)]
        rows=[dict(key=asdict(k),expected_revision=s.store.get_message(k).current_version.revision) for k in targets]
    manual=[dict(**r,source='user_manual_statement',outcome='no_own_text',verification_time=None,statement='user confirmed no own text') for r in rows[-5:]]
    deferred=[dict(key=rows[0]['key'],outcome='unresolved',reason='previous unsupported forward',attempts=3,safe_after_failure=True)] if continuation else []
    current=rows[1:-5] if continuation else rows[:-5]
    plan=dict(work=str(work),protected_sources={},manual=manual,deferred=deferred,records=current,all_keys=[asdict(k) for k in targets],budget_s=3600)
    root=tmp_path/'result';root.mkdir();reporting.capture(plan,root)
    progress=root/'progress';progress.mkdir();(progress/'records').mkdir();ledger=task.Ledger(progress,current,'hash')
    for r,text in zip(current[:4],['','0711GOJMOI1','0711gojmoi1','Own text without flight']):ledger.commit(dict(key=r['key'],text=text,structure=dict(confirmed=True,text_count=0 if not text else 1),identity_confirmed=True,observed_at='2026-11-14T00:00:00+00:00',source='automatic_max_read',outcome='read',queue_sha256='hash'))
    assert task.apply_readings(plan,ledger,root)['imported']==4
    result=reporting.report(plan,ledger,root,stop_reason='not attempted synthetic')
    assert result['categories']==dict(confirmed_no_text=6,text_without_candidate=1,accepted=1,clarification=1,unresolved=162)
    assert result['public_reopen'] and result['after']['accepted']==result['before']['accepted']+1
    wb=load_workbook(result['excel']);meta=dict(list(wb['О выгрузке'].values)[1:]);assert meta['Собственный текст не подтверждён']==162
    assert 'Область адресной проверки' in meta['Источник'] and 'не завершена' in meta['Источник']
    assert 'адресно проверена' not in meta['Источник']
    assert meta['Автоматических целей с попыткой чтения']==4+int(continuation) and meta['Автоматических целей без попытки']==162-int(continuation)
    assert meta['Ранее оставлено отдельно']==int(continuation)
    if continuation:
        prior=next(v for v in task.load(root/'reconciliation.json') if v['key']==rows[0]['key']);assert prior['source']=='previous_unresolved' and prior['category']=='unresolved'
    assert len(list(wb['Проверка 171'].values))==172
    assert wb['Принятые'].max_row-1==result['after']['accepted'];wb.close()
    with CorrectionSession(work) as s:
        for r in manual:assert s.store.get_message(task_key(r)).current_version.text is None


def task_key(row):
    from max_logistics_collector.storage import MessageKey
    return MessageKey(**row['key'])

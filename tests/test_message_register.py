"""Synthetic messages/stores only; no MAX, original messages or profile access."""
from dataclasses import replace
from datetime import UTC,date,datetime,timedelta,timezone
import hashlib
import json
from pathlib import Path
import pytest
from openpyxl import load_workbook
from max_logistics_collector.flight_candidates import parse_candidates
from max_logistics_collector.message_register import (build_register,write_register,
    verify_workbook,export_trial,RegisterError,message_link)
from max_logistics_collector.storage import (open_store,RunScope,RequestedPeriod,MessageKey,
    MessageObservation,TextReading,AuthorReading,MessageTimeReading)
from max_logistics_collector.managed import bootstrap_store,managed_open
from max_logistics_collector.period_trial import snapshot
from max_logistics_collector.private_files import private_directory

SCOPE=RunScope('max','max_link','TEST')
OFFSET=timezone(timedelta(hours=3))
PERIOD=RequestedPeriod('2026-11-03T00:00:00+03:00','2026-11-06T00:00:00+03:00')
NOW=datetime(2026,11,7,12,tzinfo=UTC)

@pytest.mark.parametrize('raw,normalized',[
 ('0311rovmoi1','0311ROVMOI1'),('031126LEDMOI1','0311LEDMOI1'),
 ('0311A01B991','0311A01B991'),('0311ROVMOI01','0311ROVMOI01')])
def test_requested_forms_preserve_raw_and_suffix(raw,normalized):
    c,=parse_candidates(raw,date(2026,11,3))
    assert c.raw==raw and c.normalized==normalized
    if raw.startswith('031126'):assert c.flight_date==date(2026,11,3)
    else:assert c.flight_date==date(2026,11,3) and c.proposed_date is None
    assert 'catalog_missing' in c.reasons


def test_missing_suffix_has_only_partial_proposal():
    c,=parse_candidates('0511 Moivgd',date(2026,11,3))
    assert c.normalized is None and c.proposal=='0511MOIVGD' and c.sequence is None
    assert 'incomplete_number' in c.reasons

@pytest.mark.parametrize('raw,context,expected',[
 ('0101ROVMOI1',date(2026,12,31),date(2027,1,1)),
 ('3112ROVMOI1',date(2027,1,1),date(2026,12,31)),
 ('2902ROVMOI1',date(2024,3,1),date(2024,2,29)),
 ('2902ROVMOI1',date(2025,3,1),None),
 ('0311ROVMOI1',date(2026,5,1),None),
 ('0311ROVMOI1',None,None)])
def test_no_year_requires_unique_date_within_ten_days(raw,context,expected):
    c,=parse_candidates(raw,context)
    assert c.flight_date==expected and c.proposed_date is None
    assert ('year_unconfirmed' in c.reasons)==(expected is None)

@pytest.mark.parametrize('raw,context,reason',[
 ('310226ROVMOI1',date(2026,2,28),'invalid_date'),
 ('290225ROVMOI1',date(2025,3,1),'invalid_date'),
 ('031199ROVMOI1',date(2026,11,3),'explicit_year_conflict'),
 ('031126ROVMOI1',None,'explicit_year_conflict'),
 ('3211ROVMOI1',date(2026,11,3),'invalid_date'),
 ('0311ROVMO1',date(2026,11,3),'ambiguous_number'),
 ('0311РОВMOI1',date(2026,11,3),'ambiguous_number')])
def test_ambiguity_never_silently_repairs_number(raw,context,reason):
    c,=parse_candidates(raw,context)
    assert c.raw==raw and c.normalized is None and reason in c.reasons


def test_multiple_occurrences_preserve_source_fragments_and_positions():
    text='First 0311rovmoi1, then 0511 Moivgd; again 0311rovmoi1.'
    found=parse_candidates(text,date(2026,11,3))
    assert len(found)==3
    assert [text[c.start:c.end] for c in found]==[c.raw for c in found]
    assert found[0].normalized==found[2].normalized


def test_catalog_absent_present_unknown_are_different():
    raw='031126A01MOI1'
    missing,=parse_candidates(raw,date(2026,11,3))
    unknown,=parse_candidates(raw,date(2026,11,3),{'MOI'})
    known,=parse_candidates(raw,date(2026,11,3),{'MOI','A01'})
    assert missing.reasons==('catalog_missing',)
    assert unknown.reasons==('unknown_terminal',)
    assert known.reasons==()
    with pytest.raises(ValueError):parse_candidates(raw,date(2026,11,3),{'M0I'})


def saved_store(tmp_path,texts=None):
    texts=texts or ['First\n031126ROVMOI1 and 0511 Moivgd','Проверим.','Another message']
    root=tmp_path/'trial';root.mkdir();db=root/'messages.sqlite3'
    with open_store(db,create=True) as store:
        run=store.start_run(SCOPE,'browser',PERIOD)
        for i,text in enumerate(texts):
            store.observe(run,str(i),MessageObservation(MessageKey('max','max_link','TEST',str(i)),
                NOW,TextReading('complete',text),AuthorReading('Synthetic Author','message_header'),
                MessageTimeReading('09:0'+str(i),'2026-11-03T09:0'+str(i),'minute',None)))
        store.finish_run(run,'succeeded',coverage_status='unknown')
        saved=snapshot(store,[run])
    sid=bootstrap_store(db,profile_dir=root/'control').storage_id
    (root/'trial.json').write_text(json.dumps({'storage_id':sid,'run_ids':[run],'chat_id':'TEST',
        'requested_from':PERIOD.requested_from.isoformat(),'requested_to':PERIOD.requested_to.isoformat(),'ui_offset':'+03:00'}))
    private=tmp_path/'private';private_directory(private,exclusive=True)
    return root,db,saved,private,run,sid


def build(saved,**overrides):
    args=dict(offset=OFFSET,zone_name='Europe/Moscow',source='synthetic.sqlite3',
        generated_at=NOW,source_sha256='0'*64,manual_set=True,manual_authors=True)
    args.update(overrides)
    return build_register(saved,SCOPE,PERIOD,**args)


def test_all_messages_not_candidates_are_the_unique_source_registry(tmp_path):
    root,db,saved,private,run,sid=saved_store(tmp_path)
    sheets,stats=build(saved)
    assert list(sheets)==['Сообщения','Рейсы','Требуют проверки','О выгрузке']
    assert stats['messages']==3 and stats['flight_candidates']==2 and stats['review_messages']==3
    assert len({r[7] for r in sheets['Сообщения'][1:]})==3
    assert sheets['Сообщения'][1][6]=='First\n031126ROVMOI1 and 0511 Moivgd'
    assert all(r[10]=='Связь не определена' for r in sheets['Сообщения'][1:])
    assert stats['reasons']['no_flight_unlinked']==2
    assert sheets['Рейсы'][1][2]==sheets['Рейсы'][2][2]
    metadata=dict(sheets['О выгрузке'][1:])
    assert metadata['Coverage']=='unknown' and metadata['Автоматическая полнота']=='Не подтверждена'
    assert metadata['Ручная сверка авторов'].startswith('Подтверждена пользователем')
    assert sheets['Сообщения'][1][1]==date(2026,11,3)

@pytest.mark.parametrize('text',['=1+1','+SUM(A1)','-1+2','@SUM(A1)','#N/A','line1\r\nline2','Привет 🙂\nsecond'], ids=['equal','plus','minus','at','error','crlf','unicode'])
def test_excel_literal_text_roundtrip_never_becomes_formula(tmp_path,text):
    root,db,saved,private,run,sid=saved_store(tmp_path,[text])
    sheets,_=build(saved)
    out=write_register(sheets,private/'register.xlsx',generated_at=NOW)
    with out.open('rb') as stream:
        wb=load_workbook(stream,data_only=False)
        try:
            assert wb['Сообщения']['G2'].value==text
            assert wb['Сообщения']['G2'].data_type=='s'
            assert wb['Сообщения']['H2'].hyperlink.target==sheets['Сообщения'][1][7]
            assert all(c.data_type not in ('f','e') for ws in wb for row in ws for c in row)
        finally:wb.close()
    verify_workbook(out,sheets)

@pytest.mark.parametrize('text',['bad\x00text','x'*32768,'🙂'*16384], ids=['nul','too-long','utf16-limit'])
def test_unrepresentable_source_is_not_silently_truncated(tmp_path,text):
    root,db,saved,private,run,sid=saved_store(tmp_path,[text])
    sheets,_=build(saved)
    with pytest.raises(RegisterError,match='text_not_representable'):
        write_register(sheets,private/'register.xlsx',generated_at=NOW)
    assert not (private/'register.xlsx').exists()


def test_public_export_source_history_preserved_reopen_and_repeat(tmp_path):
    root,db,saved,private,run,sid=saved_store(tmp_path)
    before=(db.read_bytes(),db.stat().st_mtime_ns)
    first,stats,rows=export_trial(root,private/'one.xlsx',ui_zone='Europe/Moscow',expected_count=3,
        manual_set=True,manual_authors=True)
    second,stats2,rows2=export_trial(root,private/'two.xlsx',ui_zone='Europe/Moscow',expected_count=3,
        manual_set=True,manual_authors=True)
    assert stats==stats2
    for name in rows:
        a=rows[name];b=rows2[name]
        if name=='О выгрузке':
            a=[r for r in a if r[0]!='Сформировано'];b=[r for r in b if r[0]!='Сформировано']
        assert a==b
    assert (db.read_bytes(),db.stat().st_mtime_ns)==before
    with managed_open(sid,profile_dir=root/'control') as store:assert snapshot(store,[run])==saved
    with pytest.raises(RegisterError,match='new_xlsx_output_required'):write_register(rows,first,generated_at=NOW)
    assert (db.read_bytes(),db.stat().st_mtime_ns)==before


def test_period_is_message_period_not_flight_period_and_count_guard(tmp_path):
    _,_,saved,_,_,_=saved_store(tmp_path,['051126ROVMOI1'])
    narrow=RequestedPeriod('2026-11-03T00:00+03:00','2026-11-04T00:00+03:00')
    sheets,stats=build_register(saved,SCOPE,narrow,offset=OFFSET,zone_name='Europe/Moscow',
        source='synthetic',generated_at=NOW,source_sha256='x')
    assert stats['messages']==1 and sheets['Рейсы'][1][6]==date(2026,11,5)
    with pytest.raises(RegisterError,match='count_mismatch'):build(saved,expected_count=14)
    cut=RequestedPeriod('2026-11-03T09:00:30+03:00','2026-11-04T00:00+03:00')
    with pytest.raises(RegisterError,match='boundary_intersects'):
        build_register(saved,SCOPE,cut,offset=OFFSET,zone_name='Europe/Moscow',source='synthetic',generated_at=NOW,source_sha256='x')


def test_wrong_run_scope_and_unconfirmed_time_stop(tmp_path):
    _,_,saved,_,_,_=saved_store(tmp_path)
    wrong=dict(saved);wrong['runs']={k:replace(v,chat_id='OTHER') for k,v in saved['runs'].items()}
    with pytest.raises(RegisterError,match='wrong_scope'):build(wrong)
    broken=dict(saved);broken['messages']={k:replace(v,current_version=replace(v.current_version,message_time_value=None)) for k,v in saved['messages'].items()}
    with pytest.raises(RegisterError,match='message_time_not_confirmed'):build(broken)


@pytest.mark.parametrize('value,precision,fmt',[('2026-11-03T09:00','minute','hh:mm'),('2026-11-03T09:00:23','second','hh:mm:ss')])
def test_time_precision_is_visible_and_formatted(tmp_path,value,precision,fmt):
    _,_,saved,private,_,_=saved_store(tmp_path,['Synthetic'])
    saved['messages']={k:replace(v,current_version=replace(v.current_version,
        message_time_value=value,message_time_raw=value[11:],message_time_precision=precision)) for k,v in saved['messages'].items()}
    sheets,_=build(saved)
    out=write_register(sheets,private/'time.xlsx',generated_at=NOW)
    with out.open('rb') as stream:
        wb=load_workbook(stream)
        assert wb['Сообщения']['C2'].number_format==fmt
        assert wb['Сообщения']['M2'].value==precision
        wb.close()


def test_cli_argument_errors_do_not_echo_private_arguments(capsys):
    from max_logistics_collector.message_register import main
    assert main(['--private-option','SYNTHETIC_PRIVATE_MARKER'])==1
    captured=capsys.readouterr()
    assert 'SYNTHETIC_PRIVATE_MARKER' not in captured.out+captured.err
    assert json.loads(captured.out)['code']=='message_register_failed'



def test_registered_source_path_is_checked_under_managed_gate(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from max_logistics_collector import message_register as report
    root,db,saved,private,run,sid=saved_store(tmp_path)
    before=db.read_bytes()
    def changed_registration(control):
        from max_logistics_collector.access import session_gate,AccessBusyError
        with pytest.raises(AccessBusyError):
            with session_gate(profile_dir=control,mode='maintenance',timeout=0):pass
        return SimpleNamespace(active=SimpleNamespace(path=str(root/'other.sqlite3')))
    monkeypatch.setattr(report,'load_registration',changed_registration)
    with pytest.raises(RegisterError,match='registered_input_path_mismatch'):
        export_trial(root,private/'out.xlsx',ui_zone='Europe/Moscow',expected_count=3)
    assert db.read_bytes()==before and not(private/'out.xlsx').exists()


@pytest.mark.parametrize('zone,offset',[('UTC',OFFSET),('Europe/Moscow',timezone.utc)])
def test_conflicting_ui_zone_context_is_not_mislabeled(tmp_path,zone,offset):
    _,_,saved,_,_,_=saved_store(tmp_path)
    with pytest.raises(RegisterError,match='ui_zone_offset_not_supported'):
        build(saved,zone_name=zone,offset=offset)


def test_business_export_hierarchy_separate_diagnostics_and_unchanged_messages(tmp_path):
    from max_logistics_collector.terminal_catalog import Terminal,CatalogSource
    root,db,saved,private,run,sid=saved_store(tmp_path,['0311AAAB011','No linked flight','0411AAAB01'])
    with managed_open(sid,profile_dir=root/'control') as store:
        store.enable_reply_authors(private/'before-v2.sqlite3')
        store.enable_terminal_catalog(private/'before-v3.sqlite3')
        p=store.preview_terminal_import(CatalogSource('synthetic.xlsx','a'*64),(
            (2,Terminal('AAA','Terminal A','D_A','Division A','R_A','Region A')),
            (3,Terminal('B01','Terminal B',None,None,'R_A','Region A'))))
        store.apply_terminal_import(p,confirmation=p.digest)
    before=db.read_bytes()
    path,stats,business=export_trial(root,private/'business.xlsx',ui_zone='Europe/Moscow',expected_count=3)
    assert stats['review_entries']==2 and stats['reasons']=={'incomplete_number':1,'no_flight_unlinked':1}
    assert len(business['Сообщения'])==4
    headers=business['Рейсы'][0];row=dict(zip(headers,business['Рейсы'][1]))
    assert row['Дата рейса']==date(2026,11,3)
    assert row['Терминал отправления']=='Terminal A' and row['Дивизион получения']=='Без дивизиона'
    assert row['Регион получения']=='Region A'
    assert all(h not in business['Сообщения'][0] for h in ('Источник имени','Время MAX (raw)','Точность времени'))
    assert 'Основание даты' not in headers and 'Код причины' not in business['Требуют проверки'][0]
    assert all('SHA' not in str(r[0]) and 'run ID' not in str(r[0]) for r in business['О выгрузке'])
    diagnostics=load_workbook(private/'business_diagnostics.xlsx')
    assert diagnostics['Рейсы']['M2'].value=='message_date_unique_within_10_calendar_days'
    assert diagnostics['Сообщения']['F2'].value=='message_header'
    diagnostics.close()
    verify_workbook(path,business)
    _,stats2,again=export_trial(root,private/'again.xlsx',ui_zone='Europe/Moscow',expected_count=3)
    assert stats2==stats
    assert {k:v for k,v in business.items() if k!='О выгрузке'}=={k:v for k,v in again.items() if k!='О выгрузке'}
    with managed_open(sid,profile_dir=root/'control') as store:assert snapshot(store,[run])==saved
    assert db.read_bytes()==before


def test_accepted_business_columns_do_not_change_derived_data(tmp_path):
    from max_logistics_collector.business_register import business_register
    from max_logistics_collector.terminal_catalog import Terminal
    _,_,saved,private,_,_=saved_store(tmp_path,['0311AAAB011'])
    diagnostic,_=build(saved,terminal_codes={'AAA','B01'})
    catalog=(Terminal('AAA','Terminal A','D_A','Division A','R_A','Region A'),
             Terminal('B01','Terminal B',None,None,'R_A','Region A'))
    business=business_register(diagnostic,catalog)
    expected=list(diagnostic['Сообщения'][1][i] for i in (0,1,2,4,6,7,8,9,10))
    expected[6]=expected[6].replace('; синтаксис и коды проверены','')
    assert business['Сообщения'][1]==tuple(expected)
    assert 'коды проверены' not in str(business['Сообщения'])
    assert 'Пояс UI' not in business['Сообщения'][0]
    assert 'Кандидат №' not in business['Рейсы'][0]
    assert 'Проверка справочника' not in business['Рейсы'][0]
    assert 'Номер рейса' in business['Рейсы'][0] and 'Нормализованный номер' not in business['Рейсы'][0]
    assert business['Рейсы'][1][3:5]==(diagnostic['Рейсы'][1][4],diagnostic['Рейсы'][1][6])
    assert business['Рейсы'][1][5:13]==('AAA','Terminal A','Division A','Region A','B01','Terminal B','Без дивизиона','Region A')
    metadata=dict(business['О выгрузке'][1:])
    assert metadata['Часовой пояс']=='Europe/Moscow (UTC+03:00)'
    assert metadata['Полнота периода']=='Автоматическая полнота периода не подтверждена'
    assert 'Coverage' not in metadata and 'Автоматическая полнота' not in metadata
    assert not any(v=='unknown' for row in business['О выгрузке'] for v in row)
    assert 'Ожидается' in metadata['Ручная приёмка этой книги']
    assert diagnostic['Рейсы'][0][1]=='Кандидат №' and 'Проверка справочника' in diagnostic['Рейсы'][0]
    assert dict(diagnostic['О выгрузке'][1:])['Coverage']=='unknown'
    path=write_register(business,private/'accepted-business.xlsx',generated_at=NOW)
    verify_workbook(path,business)

"""Five-sheet user workbook from synthetic Store, with exact source preservation."""
from datetime import UTC,datetime
import json
import pytest
from openpyxl import load_workbook
from max_logistics_collector.storage import (open_store,RunScope,RequestedPeriod,MessageKey,MessageObservation,TextReading,AuthorReading,MessageTimeReading,ReplyReading)
from max_logistics_collector.managed import bootstrap_store,managed_open
from max_logistics_collector.private_files import private_directory
from max_logistics_collector.terminal_catalog import Terminal,CatalogSource
from max_logistics_collector.message_register import export_trial
from max_logistics_collector.period_trial import snapshot
from max_logistics_collector.reply_reporting import INCOMPLETE_REPLIES

SCOPE=RunScope('max','max_link','TEST');T=datetime(2026,11,8,12,tzinfo=UTC)
def key(value):return MessageKey('max','max_link','TEST',value)


def seed(tmp_path,*,outside=False):
    root=tmp_path/'trial';private_directory(root,exclusive=True);db=root/'messages.sqlite3'
    data=[('A','0311AAAB011'),('B','=Reply\nbody'),('C','0411AAAB012'),('D','Same body'),('E','Same body')]
    if outside:data.append(('OUT','0211AAAB019'))
    with open_store(db,create=True) as store:
        run=store.start_run(SCOPE,'browser')
        for i,(ident,text) in enumerate(data):
            day='2026-11-02' if ident=='OUT' else '2026-11-03'
            store.observe(run,ident,MessageObservation(key(ident),T,TextReading('complete',text),AuthorReading('Author '+ident,'message_header'),MessageTimeReading('09:0'+str(i),day+'T09:0'+str(i),'minute',None)))
        store.finish_run(run,'succeeded')
        baseline=snapshot(store,[run])
    sid=bootstrap_store(db,profile_dir=root/'control').storage_id
    with managed_open(sid,profile_dir=root/'control') as store:
        store.enable_reply_authors(root/'v1.sqlite3');store.enable_terminal_catalog(root/'v2.sqlite3')
        p=store.preview_terminal_import(CatalogSource('fixture.xlsx','a'*64),((2,Terminal('AAA','Branch A',None,None,'R','Region')),(3,Terminal('B01','Branch B',None,None,'R','Region'))))
        store.apply_terminal_import(p,confirmation=p.digest);store.enable_reply_relations(root/'v3.sqlite3')
    (root/'trial.json').write_text(json.dumps({'storage_id':sid,'run_ids':[run],'chat_id':'TEST','requested_from':'2026-11-03T00:00+03:00','requested_to':'2026-11-06T00:00+03:00','ui_offset':'+03:00'}))
    output=tmp_path/'private';private_directory(output,exclusive=True)
    return root,sid,baseline,output,run,[ident for ident,_ in data]


def observe(root,sid,ids,links,*,failed=()):
    with managed_open(sid,profile_dir=root/'control') as store:
        run=store.start_run(SCOPE,'browser')
        for ident in ids:
            state='failed' if ident in failed else 'confirmed' if ident in links else 'no_quote_checked'
            store.observe_reply(run,ident,ReplyReading(key(ident),T,state,key(links[ident]) if state=='confirmed' else None,'unavailable' if state=='failed' else None,'a'*40))
        store.finish_run(run,'succeeded')
    return run


def export(root,output,name='replies.xlsx'):
    return export_trial(root,output/name,ui_zone='Europe/Moscow',expected_count=5,manual_set=True,manual_authors=True,with_replies=True,formatting_accepted=True)


def test_native_pairs_details_chain_flight_reply_and_repeat_reopen(tmp_path):
    root,sid,baseline,out,base,ids=seed(tmp_path)
    links={'B':'A','C':'B','D':'A'}
    observe(root,sid,ids,links)
    path,stats,sheets=export(root,out)
    assert stats['messages']==5 and stats['reply_checked']==5 and stats['reply_confirmed']==3
    assert list(sheets)==['Сообщения','Рейсы','Требуют проверки','О выгрузке','Ответы']
    rows=sheets['Ответы'][1:];assert len(rows)==3
    # C contains a flight and is nevertheless processed as a reply.
    assert any(r[9].endswith('/C') and r[3].endswith('/B') for r in rows)
    assert any(r[8]=='=Reply\nbody' for r in rows)
    msgs={r[0]:r for r in sheets['Сообщения'][1:]}
    assert msgs[1][-2]=='1. =Reply\nbody\n\n2. Same body'
    assert msgs[1][-1]=='1. https://max.ru/c/TEST/B\n\n2. https://max.ru/c/TEST/D'
    assert msgs[2][-2]=='0411AAAB012' and msgs[2][-1].endswith('/C')
    flights={r[0]:r for r in sheets['Рейсы'][1:]}
    assert flights[1][-1]==3 # B,D direct and C through B, each once.
    assert any('исходного сообщения нет однозначно' in str(r) for r in sheets['Требуют проверки'][1:]) is False
    metadata=dict(sheets['О выгрузке'][1:]);assert 'Coverage' not in metadata
    assert metadata['Полнота периода']=='Автоматическая полнота периода не подтверждена'
    assert 'приняты пользователем' in metadata['Приёмка оформления']
    wb=load_workbook(path);assert len(wb.sheetnames)==5
    assert any(c.value=='=Reply\nbody' and c.data_type=='s' for row in wb['Ответы'] for c in row)
    wb.close()
    with managed_open(sid,profile_dir=root/'control') as store:
        before={ident:(store.list_reply_versions(key(ident)),store.list_reply_observations(key(ident))) for ident in ids}
        assert snapshot(store,[base])==baseline
    observe(root,sid,ids,links)
    _,stats2,sheets2=export(root,out,'repeat.xlsx')
    assert stats==stats2 and sheets['Ответы']==sheets2['Ответы']
    with managed_open(sid,profile_dir=root/'control') as store:
        assert snapshot(store,[base])==baseline
        for ident in ids:
            assert store.list_reply_versions(key(ident))==before[ident][0]
            assert len(store.list_reply_observations(key(ident)))==len(before[ident][1])+1


def test_unknown_failed_and_preserved_confirmed_do_not_produce_false_zero(tmp_path):
    root,sid,_,out,_,ids=seed(tmp_path)
    observe(root,sid,['B'],{'B':'A'})
    observe(root,sid,['B'],{},failed=['B'])
    _,stats,sheets=export(root,out)
    assert stats['reply_confirmed']==1 and stats['reply_failed']==1 and stats['reply_unchecked']==4
    assert all(INCOMPLETE_REPLIES in r[-2] for r in sheets['Сообщения'][1:])
    assert sheets['Сообщения'][1][-2]=='=Reply\nbody\n\n'+INCOMPLETE_REPLIES
    assert sheets['Сообщения'][1][-1].endswith('/B')
    assert all(r[-1]=='—' for r in sheets['Сообщения'][2:])
    assert len(sheets['Ответы'])==2
    assert all('Ответов нет' not in str(r) for rows in sheets.values() for r in rows)


def test_outside_period_context_is_detail_not_period_statistics(tmp_path):
    root,sid,_,out,_,ids=seed(tmp_path,outside=True)
    observe(root,sid,ids,{'B':'OUT'})
    _,stats,sheets=export(root,out)
    assert stats['messages']==5 and len(sheets['Сообщения'])==6
    row=sheets['Ответы'][1];assert row[3].endswith('/OUT') and row[-1]=='Вне периода'
    assert row[2]=='0211AAAB019' and row[4]=='0211AAAB019'
    assert not any(r[5].endswith('/OUT') for r in sheets['Сообщения'][1:])


def test_link_to_no_flight_keeps_review_and_cycles_are_bounded(tmp_path):
    root,sid,_,out,_,ids=seed(tmp_path)
    observe(root,sid,ids,{'B':'D','C':'A','D':'B'})
    _,stats,sheets=export(root,out)
    assert any('исходного сообщения нет однозначно' in str(row) for row in sheets['Требуют проверки'][1:])
    assert any('Цикл' in str(row) for row in sheets['Требуют проверки'][1:])
    assert not stats['reply_count_complete']
    assert all(r[-1]=='Проверка не завершена' for r in sheets['Рейсы'][1:])


@pytest.mark.parametrize('links,complete,expected_text,expected_link',[
    ({'B':'A'},True,'=Reply\nbody','https://max.ru/c/TEST/B'),
    ({'B':'A','C':'A'},True,'1. =Reply\nbody\n\n2. 0411AAAB012','1. https://max.ru/c/TEST/B\n\n2. https://max.ru/c/TEST/C'),
    ({},True,'Ответа нет','—'),
    ({'B':'A'},False,'=Reply\nbody\n\n'+INCOMPLETE_REPLIES,'https://max.ru/c/TEST/B'),
    ({'B':'A','C':'A'},False,'1. =Reply\nbody\n\n2. 0411AAAB012\n\n'+INCOMPLETE_REPLIES,'1. https://max.ru/c/TEST/B\n\n2. https://max.ru/c/TEST/C'),
    ({},False,INCOMPLETE_REPLIES,'—'),
],ids=['one','several','complete-none','partial-found','partial-several','partial-none'])
def test_user_incoming_reply_blocks_and_readonly_roundtrip(tmp_path,links,complete,expected_text,expected_link):
    import hashlib
    root,sid,baseline,out,base,ids=seed(tmp_path)
    observe(root,sid,ids if complete else list(links) if links else ['A'],links)
    with managed_open(sid,profile_dir=root/'control') as store:
        prior={ident:(store.get_reply_relation(key(ident)),store.list_reply_observations(key(ident)),store.list_reply_versions(key(ident))) for ident in ids}
    db=root/'messages.sqlite3';unchanged=(hashlib.sha256(db.read_bytes()).hexdigest(),db.stat().st_mtime_ns)
    path,stats,sheets=export(root,out)
    headers=sheets['Сообщения'][0]
    assert headers==('№','Дата сообщения','Время сообщения','Автор','Исходный текст (собственный)','Ссылка','Причина ручной проверки','Ответы на сообщение','Ссылка на ответ')
    rows=sheets['Сообщения'][1:]
    assert len(rows)==len({row[0] for row in rows})==5
    assert rows[0][-2:]==(expected_text,expected_link)
    assert stats['reply_count_complete']==complete
    assert len(sheets['Ответы'])==len(links)+1
    for index,ident in enumerate(ids):
        record=baseline['messages'][key(ident)].current_version
        assert rows[index][3]==record.author_name and rows[index][4]==record.text
        assert rows[index][5]=='https://max.ru/c/TEST/'+ident
        date_time=datetime.fromisoformat(record.message_time_value)
        assert rows[index][1:3]==(date_time.date(),date_time.time())
    assert all(row[-2]==('Ответа нет' if complete else INCOMPLETE_REPLIES) and row[-1]=='—' for row in rows[1:])
    metadata=dict(sheets['О выгрузке'][1:])
    assert 'Проверено связей' not in metadata
    assert metadata['Сообщений с завершённой проверкой связи']==(5 if complete else len(links) if links else 1)
    assert 'пределах выбранного набора из 5' in metadata['Область подсчёта ответов']
    assert metadata['Повторная проверка в приложении']=='Кнопка повторной проверки в приложении пока не реализована и недоступна'
    wb=load_workbook(path,data_only=False)
    assert wb['Сообщения']['H2'].value==expected_text and wb['Сообщения']['I2'].value==expected_link
    assert wb['Сообщения']['H2'].data_type=='s'
    if len(links)==1:assert wb['Сообщения']['I2'].hyperlink.target==expected_link
    assert wb['Рейсы'].max_column==16 and wb['Сообщения'].max_column==9
    wb.close()
    with managed_open(sid,profile_dir=root/'control') as store:
        assert snapshot(store,[base])==baseline
        assert prior=={ident:(store.get_reply_relation(key(ident)),store.list_reply_observations(key(ident)),store.list_reply_versions(key(ident))) for ident in ids}
    assert unchanged==(hashlib.sha256(db.read_bytes()).hexdigest(),db.stat().st_mtime_ns)

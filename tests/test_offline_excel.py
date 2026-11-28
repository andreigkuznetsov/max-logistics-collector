"""Shared-projection workbook content, full text and atomic publication."""
from copy import deepcopy
from datetime import UTC,datetime
from pathlib import Path
from types import SimpleNamespace
import pytest
from openpyxl import load_workbook
from max_logistics_collector.storage.records import FlightSnapshot
from max_logistics_collector.offline_excel import prepare_export,write_export,target_state,ExportError
from tests.test_saved_flights import record

STAMP=datetime(2026,11,13,10,tzinfo=UTC)


def state(texts=('0711GOJMOI1','0711GOJMOI1','0711gojmoi1',None,'Нет рейса'),*,unknown=False):
    records=[]
    for i,text in enumerate(texts,1):
        r=record(text,identifier='MESSAGE-'+str(i));r.id=i;r.current_version.revision=1;r.current_version.author_name='Автор '+str(i);r.effective_author_name=r.current_version.author_name;records.append(r)
    directory=dict(entries=[],regions=dict(R=dict(code='R',name='Регион',country_ref='RU')),divisions={},countries=())
    for code,name in [('GOJ','Нижний Новгород'),('MOI','Москва')]:
        directory['entries'].append(dict(code=code,name=name,country='Россия',country_code='RU',country_ref='RU',source='import',legacy_basis=None,
            periods=[dict(id=1,start=None,end=None,organization_state='unknown' if unknown and code=='GOJ' else 'region_direct',region_code=None if unknown and code=='GOJ' else 'R',division_code=None)]))
    return FlightSnapshot(tuple(records),frozenset(('GOJ','MOI')),dict(history=[],states={}),directory)


def book(snapshot=None):return prepare_export(snapshot or state(),ui_offset='+03:00',generated_at=STAMP)


def load(path):return load_workbook(path,data_only=False)


def test_rows_counts_dates_links_duplicate_messages_and_unknown(tmp_path):
    snapshot=state(unknown=True);b=book(snapshot);p=write_export(b,tmp_path/'report.xlsx')
    wb=load(p)
    try:
        assert wb.sheetnames==['Принятые','Требуют уточнения','Исключённые вручную','О выгрузке','Сводка по отправлениям','Терминалы по месяцам','Регионы отправления']
        assert [wb[s].max_row-1 for s in wb.sheetnames[:3]]==[2,1,0]
        rows=list(wb['Принятые'].values);assert rows[1][1]==rows[2][1]=='0711GOJMOI1'
        assert rows[1][0].date().isoformat()=='2026-11-07'
        assert rows[1][5]==rows[1][6]=='Принадлежность не определена'
        assert rows[1][10]=='Регион' and rows[1][11]=='Без дивизиона'
        for i in (2,3):assert wb['Принятые'].cell(i,17).hyperlink.target==b.projection.accepted[i-2].link
        meta=dict(list(wb['О выгрузке'].values)[1:]);assert [meta[k] for k in ('Всего сообщений','Принятые','Требуют уточнения','Исключены вручную','Не включены автоматически')]==[5,2,1,0,2]
        assert meta['Собственный текст не подтверждён']==1 and 'доказанно пустыми' in meta['Ограничение исходных данных']
        for ws in wb:
            assert ws.freeze_panes and ws.auto_filter.ref and ws.cell(1,1).font.bold
            assert all(c.data_type not in ('f','e') for row in ws for c in row)
    finally:wb.close()


def test_departure_detail_uses_effective_author(tmp_path):
    snapshot = state(('0711GOJMOI1',))
    snapshot.messages[0].effective_author_name = 'Ручной автор'
    snapshot.messages[0].current_version.author_name = 'Автоматический автор'
    wb = load(write_export(book(snapshot), tmp_path/'author.xlsx'))
    try:
        for name in ('Принятые', 'Сводка по отправлениям'):
            rows = list(wb[name].values)
            assert any('Ручной автор' in row for row in rows)
            assert all('Автоматический автор' not in row for row in rows)
    finally:
        wb.close()


def test_empty_sheets_are_valid_and_keep_headers(tmp_path):
    p=write_export(book(state(())),tmp_path/'empty.xlsx');wb=load(p)
    try:
        assert all(wb[s].max_row==1 for s in wb.sheetnames[:3])
        assert dict(list(wb['О выгрузке'].values)[1:])['Всего сообщений']==0
    finally:wb.close()


def test_long_unicode_crlf_and_formula_looking_text_roundtrip_without_extra_rows(tmp_path):
    text='0711GOJMOI1\r\n'+('Кириллица😀'*6000)+'\n'*300+'=SUM(A1:A2)'
    snapshot=state((text,'=0711GOJMOI1','+0711GOJMOI1','-0711GOJMOI1','@0711GOJMOI1','#DIV/0! 0711GOJMOI1'))
    b=book(snapshot);p=write_export(b,tmp_path/'unicode.xlsx');wb=load(p)
    try:
        ws=wb['Принятые'];assert ws.max_row==7
        headers=[c.value for c in ws[1]];columns=[i for i,h in enumerate(headers,1) if h.startswith('Исходный текст')]
        assert len(columns)>1
        assert ''.join(ws.cell(2,i).value or '' for i in columns)==text
        for r,original in enumerate(snapshot.messages,2):
            assert ''.join(ws.cell(r,i).value or '' for i in columns)==original.current_version.text
            assert all(ws.cell(r,i).data_type=='s' for i in columns if ws.cell(r,i).value is not None)
        assert all(c.data_type!='f' for w in wb for row in w for c in row)
    finally:wb.close()


@pytest.mark.parametrize('text',['0711GOJMOI1\x00','0711GOJMOI1\ufffe','0711GOJMOI1\ud800'])
def test_unrepresentable_text_fails_explicitly(text,tmp_path):
    target=tmp_path/'old.xlsx';target.write_bytes(b'old')
    with pytest.raises(ExportError):book(state((text,)))
    assert target.read_bytes()==b'old'


def test_overwrite_requires_unchanged_explicit_target_confirmation(tmp_path):
    target=write_export(book(),tmp_path/'old.xlsx');before=target.read_bytes()
    with pytest.raises(ExportError):write_export(book(state(())),target)
    assert target.read_bytes()==before
    expected=target_state(target);write_export(book(state(())),target,expected=expected)
    wb=load(target)
    try:assert wb['Принятые'].max_row==1
    finally:wb.close()


@pytest.mark.parametrize('fault',['save','verify','sync','publish'])
def test_failure_does_not_damage_existing_file_and_cleans_staging(tmp_path,monkeypatch,fault):
    import max_logistics_collector.offline_excel as export
    import max_logistics_collector.message_register as old
    target=write_export(book(),tmp_path/'old.xlsx');before=target.read_bytes();expected=target_state(target)
    def fail(*a,**k):raise OSError('injected write failure')
    if fault=='save':monkeypatch.setattr(export,'_save',fail)
    elif fault=='verify':monkeypatch.setattr(old,'verify_workbook',fail)
    elif fault=='sync':monkeypatch.setattr(export.os,'fsync',fail)
    else:monkeypatch.setattr(export.os,'replace',fail)
    with pytest.raises(OSError):write_export(book(state(())),target,expected=expected)
    assert target.read_bytes()==before and not list(tmp_path.glob('.excel-*'))


def test_changed_target_is_not_overwritten(tmp_path,monkeypatch):
    import max_logistics_collector.offline_excel as export
    target=write_export(book(),tmp_path/'old.xlsx');expected=target_state(target);real=export._save
    def concurrent(b,p):real(b,p);target.write_bytes(b'changed independently')
    monkeypatch.setattr(export,'_save',concurrent)
    with pytest.raises(ExportError,match='изменился'):write_export(book(state(())),target,expected=expected)
    assert target.read_bytes()==b'changed independently'


def test_stale_correction_and_stale_exclusion_stay_in_clarification(tmp_path):
    snapshot=state(('0711GOJMOI1','0711GOJMOI1'))
    events=[]
    for i,kind in ((1,'apply'),(2,'exclude')):
        snapshot.messages[i-1].current_version.revision=2
        after=dict(decision_id=i,source_revision=1,**(dict(number='0711GOJMOI1') if kind=='apply' else dict(kind='exclude')))
        events.append(dict(id=i,message_id=i,source_revision=1,kind=kind,number='0711GOJMOI1' if kind=='apply' else None,after=after,reason='Старое решение'))
        snapshot.decisions['states'][i]=dict(active_id=i)
    snapshot.decisions['history']=events;b=book(snapshot)
    assert not b.projection.accepted and len(b.projection.clarification)==2 and not b.projection.excluded
    p=write_export(b,tmp_path/'stale.xlsx');wb=load(p)
    try:assert all('Исходная версия изменилась' in wb['Требуют уточнения'].cell(i,6).value for i in (2,3))
    finally:wb.close()


def test_historical_period_and_frozen_legacy_names_are_shared_with_ui(tmp_path):
    snapshot=state(('0711GOJMOI1',));terminal=snapshot.directory['entries'][0]
    terminal.update(source='manual',legacy_basis=dict(regions=dict(R=dict(name='Исторический регион',country_ref=None)),divisions=dict(D=dict(name='Исторический дивизион',region_code='R'))))
    terminal['periods']=[dict(id=1,start=None,end='2030-01-01',organization_state='division',region_code='R',division_code='D',legacy_basis=True),dict(id=2,start='2030-01-01',end=None,organization_state='unknown',region_code=None,division_code=None)]
    b=book(snapshot);assert b.projection.accepted[0].route[0].region=='Исторический регион'
    p=write_export(b,tmp_path/'historic.xlsx');wb=load(p)
    try:assert wb['Принятые'].cell(2,6).value=='Исторический регион' and wb['Принятые'].cell(2,7).value=='Исторический дивизион'
    finally:wb.close()


def test_same_revision_invalid_correction_is_not_accepted(tmp_path):
    snapshot=state(('0711GOJMOI1',))
    event=dict(id=1,message_id=1,source_revision=1,kind='apply',number='0711ZZZMOI1',
        after=dict(decision_id=1,source_revision=1,number='0711ZZZMOI1'),reason='Сохранённая правка')
    snapshot.decisions.update(history=[event],states={1:dict(active_id=1)})
    b=book(snapshot)
    assert not b.projection.accepted and len(b.projection.clarification)==1
    wb=load(write_export(b,tmp_path/'invalid-decision.xlsx'))
    try:
        assert 'Неизвестный терминал' in wb['Требуют уточнения'].cell(2,6).value
        assert dict(list(wb['О выгрузке'].values)[1:])['Принятые']==0
    finally:wb.close()


@pytest.mark.parametrize('literal',[
    '_x0041_', '_x000D_', '_x005F_', '_x005f_', '_x005F_x0041_',
    '_x0041_x0042_', 'x005F_ _X0041_ _x00aF_ _xD800_',
    '_x0041_'*4680+'😀',
],ids=['letter','carriage','underscore-upper','underscore-lower','nested','overlap','mixed','near-limit'])
def test_excel_xstring_literals_are_preserved_in_all_text_fields(tmp_path,literal):
    from openpyxl.utils.escape import unescape
    snapshot=state(('0711GOJMOI1 '+literal,'0711gojmoi1 '+literal,'0711gojmoi1 '+literal))
    for r in snapshot.messages:
        r.current_version.author_name='Автор '+literal
        r.effective_author_name=r.current_version.author_name
        if len(literal)<100:r.source_message_id+='_'+literal
    for t in snapshot.directory['entries']:t.update(name='Город '+literal,country='Страна '+literal)
    snapshot.directory['regions']['R']['name']='Регион '+literal
    event=dict(id=1,message_id=3,source_revision=1,kind='exclude',number=None,
        before=None,after=dict(decision_id=1,source_revision=1,kind='exclude'),reason=literal)
    snapshot.decisions.update(history=[event],states={3:dict(active_id=1)})
    b=book(snapshot);wb=load(write_export(b,tmp_path/'literal.xlsx'))
    try:
        for name,rows in b.sheets.items():
            for i,row in enumerate(rows,1):
                for j,expected in enumerate(row,1):
                    cell=wb[name].cell(i,j)
                    if isinstance(expected,str):assert unescape(cell.value or '')==expected
                    if cell.hyperlink:assert cell.hyperlink.target==expected
        assert all(c.data_type!='f' for ws in wb for row in ws for c in row)
    finally:wb.close()

"""A preliminary saved-message register, not violation statistics or collection."""
import argparse
from collections import Counter
from datetime import UTC, datetime, timedelta
import hashlib
from io import BytesIO
from zipfile import ZipFile
import json
import math
import os
from pathlib import Path
import re
from urllib.parse import quote
from uuid import uuid4

from .flight_candidates import parse_candidates, REASONS
from .storage import RunScope, RequestedPeriod
from .period_trial import snapshot
from .managed import managed_open, _load as load_registration
from .max_browser import parse_offset
from .history_probe import _outside
from .private_files import check_private


class RegisterError(RuntimeError):
    pass


MESSAGE_HEADERS = ('№', 'Дата сообщения', 'Время сообщения', 'Пояс UI', 'Автор',
    'Источник имени', 'Исходный текст (собственный)', 'Ссылка', 'Распознавание рейса',
    'Причина ручной проверки', 'Связь с другим сообщением', 'Время MAX (raw)', 'Точность времени')
FLIGHT_HEADERS = ('Сообщение №', 'Кандидат №', 'Ссылка на сообщение', 'Исходное написание',
    'Нормализованный номер', 'Предложение номера', 'Дата рейса',
    'Предложенная дата (проверить)', 'Отправление', 'Получение', 'Рейс за день',
    'Проверка справочника', 'Основание даты', 'Причины проверки')
REVIEW_HEADERS = ('Сообщение №', 'Ссылка на сообщение', 'Исходный кандидат', 'Код причины',
    'Причина проверки', 'Предложение номера')


def _local(record, offset):
    v = record.current_version
    pattern = {'minute': r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}',
               'second': r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}'}
    if v.message_time_precision not in pattern or not isinstance(v.message_time_value, str) or not re.fullmatch(pattern[v.message_time_precision], v.message_time_value):
        raise RegisterError('message_time_not_confirmed_for_period')
    if v.message_time_zone is not None:
        raise RegisterError('stored_time_zone_requires_explicit_mapping')
    return datetime.fromisoformat(v.message_time_value).replace(tzinfo=offset)


def message_link(key):
    return 'https://max.ru/c/' + quote(key.chat_id, safe='') + '/' + quote(key.source_message_id, safe='')


def build_register(saved, scope, period, *, offset, zone_name, source, generated_at,
                   source_sha256, expected_count=None, manual_set=False,
                   manual_authors=False, terminal_codes=None):
    """Detached data only. Source text/author are never rewritten by parsing."""
    if generated_at.tzinfo is None or generated_at.utcoffset() is None:
        raise RegisterError('aware_generation_time_required')
    if zone_name!='Europe/Moscow' or offset.utcoffset(None)!=timedelta(hours=3):
        raise RegisterError('ui_zone_offset_not_supported')
    if not saved['runs'] or any((r.source_system,r.identity_namespace,r.chat_id) !=
        (scope.source_system,scope.identity_namespace,scope.chat_id) or r.status == 'running'
        for r in saved['runs'].values()):
        raise RegisterError('unfinished_or_wrong_scope_run')
    selected = []
    for key, message in saved['messages'].items():
        if (key.source_system,key.identity_namespace,key.chat_id) != (scope.source_system,scope.identity_namespace,scope.chat_id):
            raise RegisterError('wrong_message_scope')
        local = _local(message, offset)
        duration = timedelta(minutes=1) if message.current_version.message_time_precision == 'minute' else timedelta(seconds=1)
        if local < period.requested_to and local + duration > period.requested_from:
            if local < period.requested_from or local + duration > period.requested_to:
                raise RegisterError('period_boundary_intersects_message_precision')
            selected.append((local, key, message))
    selected.sort(key=lambda item:(item[0],item[1].source_message_id))
    if expected_count is not None and len(selected) != expected_count:
        raise RegisterError('expected_message_count_mismatch')
    sheets = {'Сообщения': [MESSAGE_HEADERS], 'Рейсы': [FLIGHT_HEADERS],
              'Требуют проверки': [REVIEW_HEADERS]}
    review_counts = Counter()
    review_messages = set()
    for number, (local, key, message) in enumerate(selected, 1):
        v = message.current_version
        link = message_link(key)
        candidates = () if v.text is None else parse_candidates(v.text, local.date(), terminal_codes)
        reasons = []
        def review(code, raw=None, proposal=None):
            reasons.append(code);review_counts[code] += 1;review_messages.add(number)
            sheets['Требуют проверки'].append((number,link,raw,code,REASONS[code],proposal))
        if v.text is None:
            review('text_unavailable')
        elif not candidates:
            review('no_flight_unlinked')
        if not v.author_name:
            review('author_unknown')
        for index, candidate in enumerate(candidates, 1):
            for reason in candidate.reasons:
                review(reason, candidate.raw, candidate.proposal)
            sheets['Рейсы'].append((number,index,link,candidate.raw,candidate.normalized,
                candidate.proposal,candidate.flight_date,candidate.proposed_date,
                candidate.departure,candidate.arrival,candidate.sequence,candidate.reference_status,
                candidate.date_basis,'; '.join(REASONS[r] for r in candidate.reasons)))
        result = 'Явный номер не найден' if not candidates else f'Кандидатов: {len(candidates)}; требуется проверка' if reasons else f'Кандидатов: {len(candidates)}; синтаксис и коды проверены'
        sheets['Сообщения'].append((number,local.date(),local.time().replace(tzinfo=None),
            zone_name + ' (UTC' + local.strftime('%z')[:3] + ':' + local.strftime('%z')[3:] + ')',
            v.author_name,v.author_name_origin,v.text,link,result,
            '; '.join(REASONS[r] for r in dict.fromkeys(reasons)), 'Связь не определена',v.message_time_raw,v.message_time_precision))
    stats = {'messages':len(selected),'flight_candidates':len(sheets['Рейсы'])-1,
             'review_entries':len(sheets['Требуют проверки'])-1,'review_messages':len(review_messages),
             'reasons':dict(sorted(review_counts.items()))}
    meta = [
        ('Назначение','Предварительный реестр для сверки; не статистика нарушений'),
        ('Источник',str(source)),('SHA-256 исходной БД',source_sha256),
        ('Сформировано',generated_at.astimezone(offset).isoformat()),
        ('Начало периода сообщений (включительно)',period.requested_from.astimezone(offset).isoformat()),
        ('Конец периода сообщений (исключительно)',period.requested_to.astimezone(offset).isoformat()),
        ('Часовой пояс UI',zone_name),('UTC-смещение UI',str(offset)),
        ('Точность времени','Сохраняется точность Store; для этого набора минута, секунды не изобретаются'),
        ('Пояс источника','В Store неизвестен; для отбора использован отдельно подтверждённый UI-пояс'),
        ('Уникальных сообщений',stats['messages']),('Кандидатов рейсов',stats['flight_candidates']),
        ('Сообщений требуют проверки',stats['review_messages']),('Записей очереди проверки',stats['review_entries']),
        ('Coverage','unknown'),('Автоматическая полнота','Не подтверждена'),
        ('Ручная приёмка этой книги','Ожидается; прежняя сверка набора и авторов не является приёмкой Excel'),
        ('Ручная сверка наличия набора','Подтверждена пользователем для выбранного набора' if manual_set else 'Не подтверждена'),
        ('Ручная сверка авторов','Подтверждена пользователем для выбранного набора' if manual_authors else 'Не подтверждена'),
        ('Границы ручной приёмки','Только этот набор и его авторы; не автоматическое доказательство полноты периода'),
        ('Связи ответов','Не извлекаются/не хранятся этим путём; «Связь не определена» не означает «Ответа нет»'),
        ('Исходный текст','current_version.text без добавления цитат или текста соседних сообщений'),
        ('Справочник','Не загружен' if terminal_codes is None else 'Переданы только коды; регионы и дивизионы не определены'),
        ('Год без явного YY','Единственная корректная дата в ±10 календарных дней включительно от даты сообщения в подтверждённом UI-поясе; год сообщения и соседние годы'),
        ('Явный YY','Принимается только при совпадении с годом сообщения или соседним годом; универсальный pivot не введён'),
        ('Номер без суффикса','Неполный кандидат, суффикс не добавляется; предложение не считается полным номером'),
        ('Связь со статистикой','Номер/строка кандидата не создаёт отдельное нарушение; ответы не считаются нарушениями'),
        ('Правило периода','Этот опыт выбирает сообщения по дате сообщения. Будущая аналитика будет выбирать нарушения по дате рейса'),
        ('Снимок','Текущая проекция, прочитанная публичным Store API под managed gate; не историческая проекция as-of'),
        ('Наблюдений в исходных runs',sum(map(len,saved['observations'].values()))),
        ('Версий в исходном наборе',sum(map(len,saved['versions'].values()))),
        ('Исходные run IDs',', '.join(map(str,sorted(saved['runs'])))),
        ('Не реализовано','Редактор справочника, историческая применимость иерархии, связи случаев/ответов, scheduler, статистика и недельные/месячные формы'),
        ('Парсер','preliminary-register-v2; полная дата и нормализованный номер — разные поля'),
    ]
    meta.extend(('Причина: '+REASONS[code],count) for code,count in stats['reasons'].items())
    sheets['О выгрузке'] = [('Параметр','Значение'),*meta]
    return sheets, stats


def _text_cell(cell, value):
    if isinstance(value,str):
        # Fail before openpyxl's silent 32767-character truncation or XML escaping.
        if len(value.encode('utf-16-le')) // 2 > 32767 or re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]',value):
            raise RegisterError('text_not_representable_in_excel')
        cell.value = value
        cell.data_type = 's'  # Includes =, +, -, @ and Excel error-looking strings.
        cell.number_format = '@'
    else:
        cell.value = value


def workbook_for(sheets, generated_at):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment,Font,PatternFill
    from openpyxl.worksheet.table import Table,TableStyleInfo
    from datetime import date,time
    wb=Workbook();wb.remove(wb.active)
    wb.properties.creator='max-logistics-collector'
    wb.properties.created=wb.properties.modified=generated_at.astimezone(UTC).replace(tzinfo=None)
    widths={'Сообщения':[7,16,16,33,25,24,72,54,36,66,28,22,18],
            'Рейсы':[15,14,54,28,28,28,18,29,18,18,18,46,75,65],
            'Требуют проверки':[15,54,28,28,85,28],'О выгрузке':[45,115]}
    if len(sheets['Сообщения'][0]) == 9:
        widths.update({'Сообщения':[7,16,16,25,72,54,36,66,28],
            'Рейсы':[15,54,28,28,18,18,30,30,30,18,30,30,30,18,65],
            'Требуют проверки':[15,54,28,85]})
    widths.update({'Ответы':[20,26,65,54,28,16,16,26,70,54,30,36],'Связи':[54,24,54,24,32,46,45,20,20,20,45,54]})
    if len(sheets['Сообщения'][0])==11:
        widths['Сообщения']=[7,16,16,25,72,54,36,66,38,54,32]
        widths['Рейсы']=[15,54,28,28,18,18,30,30,30,18,30,30,30,18,65,32]
    if 'Ответы на сообщение' in sheets['Сообщения'][0]:
        widths['Сообщения']=[7,16,16,25,72,54,66,85,54]
        widths['Рейсы']=[15,54,28,28,18,18,30,30,30,18,30,30,30,18,65,32]
    table_names={'Сообщения':'MessagesTable','Рейсы':'FlightCandidatesTable','Требуют проверки':'ReviewQueueTable','О выгрузке':'ExportMetadata','Ответы':'RepliesTable','Связи':'RelationsDiagnostics'}
    for name,rows in sheets.items():
        table_name=table_names[name]
        ws=wb.create_sheet(name);ws.sheet_view.showGridLines=False;ws.freeze_panes='C2' if name=='Сообщения' else 'A2'
        for i,row in enumerate(rows,1):
            for j,value in enumerate(row,1):
                cell=ws.cell(i,j);_text_cell(cell,value)
                cell.font=Font(name='Calibri',size=11,color='172B4D')
                cell.alignment=Alignment(vertical='top',wrap_text=True)
                if isinstance(value,date):cell.number_format='yyyy-mm-dd'
                if isinstance(value,time):cell.number_format='hh:mm:ss' if (name=='Сообщения' and rows[i-1][-1]=='second') or value.second or value.microsecond else 'hh:mm'
                if isinstance(value,str) and value.startswith('https://max.ru/c/'):
                    cell.hyperlink=value;cell.font=Font(name='Calibri',size=11,color='0563C1',underline='single')
            if i==1:
                for cell in ws[i]:cell.fill=PatternFill('solid',fgColor='183153');cell.font=Font(name='Calibri',size=11,bold=True,color='FFFFFF')
                ws.row_dimensions[i].height=36
            else:
                lines=max((sum(max(1,math.ceil(len(line)/max(8,widths[name][j-1]-3))) for line in str(value or '').split('\n')) for j,value in enumerate(row,1)),default=1)
                ws.row_dimensions[i].height=min(400,max(30,lines*16+8))
        for j,width in enumerate(widths[name],1):
            from openpyxl.utils import get_column_letter
            ws.column_dimensions[get_column_letter(j)].width=width
        if len(rows)>1:
            tab=Table(displayName=table_name,ref=ws.dimensions);tab.tableStyleInfo=TableStyleInfo(name='TableStyleMedium2',showRowStripes=True)
            ws.add_table(tab)
        ws.print_options.horizontalCentered=False;ws.page_setup.orientation='landscape';ws.page_setup.paperSize=ws.PAPERSIZE_A3
        ws.page_setup.fitToWidth=1;ws.page_setup.fitToHeight=0;ws.sheet_properties.pageSetUpPr.fitToPage=True
        ws.print_title_rows='1:1';ws.print_area=ws.dimensions
    return wb


def verify_workbook(path, sheets, *, text_decoder=None):
    from openpyxl import load_workbook
    from datetime import date,time
    with path.open('rb') as stream:
        wb=load_workbook(stream,data_only=False,keep_links=False)
        try:
            if wb.sheetnames!=list(sheets):raise RegisterError('workbook_sheet_mismatch')
            for name,rows in sheets.items():
                ws=wb[name]
                if ws.max_row!=len(rows) or ws.max_column!=len(rows[0]):raise RegisterError('workbook_shape_mismatch')
                for i,row in enumerate(rows,1):
                    for j,expected in enumerate(row,1):
                        cell=ws.cell(i,j);actual=cell.value
                        if text_decoder is not None and isinstance(actual,str):actual=text_decoder(actual)
                        if isinstance(expected,date) and not isinstance(expected,datetime) and isinstance(actual,datetime):actual=actual.date()
                        if expected=='':actual='' if actual is None else actual
                        if actual!=expected or cell.data_type in ('f','e'):raise RegisterError('workbook_content_mismatch')
                        if isinstance(expected,str) and expected.startswith('https://max.ru/c/') and (cell.hyperlink is None or cell.hyperlink.target!=expected):raise RegisterError('workbook_link_mismatch')
        finally:wb.close()


def write_register(sheets, output, *, generated_at):
    output=_outside(output)
    if output.suffix.lower()!='.xlsx' or output.exists():raise RegisterError('new_xlsx_output_required')
    check_private(output.parent)
    staging=output.with_name(output.name+'.'+str(uuid4())+'.pending')
    wb=workbook_for(sheets,generated_at)
    try:
        encoded=BytesIO();wb.save(encoded)
    finally:wb.close()
    # On Windows the pure-Python XML backend translates LF to CRLF. Undo
    # that transport translation, then encode original CR as a reference:
    # XML readers otherwise normalize literal CR. openpyxl authors all cells.
    from openpyxl import LXML
    with ZipFile(BytesIO(encoded.getvalue())) as source, staging.open('xb') as stream, ZipFile(stream,'w') as target:
        for item in source.infolist():
            content=source.read(item.filename)
            if item.filename.startswith('xl/worksheets/') and item.filename.endswith('.xml'):
                if not LXML and os.linesep=='\r\n':
                    content=content.replace(b'\r\n',b'\n')
                content=content.replace(b'\r',b'&#13;')
            target.writestr(item,content)
    verify_workbook(staging,sheets)
    staging.rename(output)  # Windows refuses replacing an existing destination.
    return output


def export_trial(root, output, *, ui_zone, expected_count, manual_set=False, manual_authors=False, diagnostics_output=None, with_replies=False, formatting_accepted=False, history_report=None):
    """Reuse the explicit existing run manifest, managed owner and public snapshot.

    Registration metadata is checked only to bind the exact input path. All
    message/history data come from public Store readers; no SQL or writes.
    """
    root=Path(root);db=root/'messages.sqlite3';info=json.loads((root/'trial.json').read_text(encoding='utf-8'))
    if expected_count<0 or not info['run_ids'] or len(info['run_ids'])!=len(set(info['run_ids'])):raise RegisterError('explicit_run_set_required')
    def source_state():return (hashlib.sha256(db.read_bytes()).hexdigest(),db.stat().st_size,db.stat().st_mtime_ns)
    with managed_open(info['storage_id'],profile_dir=root/'control') as store:
        registration=load_registration(root/'control')
        if Path(registration.active.path).resolve()!=db.resolve():raise RegisterError('registered_input_path_mismatch')
        before=source_state()
        terminals=store.list_terminals()
        catalog_imports=store.list_terminal_imports()
        saved=snapshot(store,info['run_ids'])
        if saved!=snapshot(store,info['run_ids']):raise RegisterError('source_snapshot_changed')
        if with_replies:
            from .reply_reporting import snapshot_relations
            limit=max(1000,2*len(saved['messages'])) if history_report is not None else 1000
            relation_bundle=snapshot_relations(store,tuple(saved['messages']),max_nodes=limit)
            if relation_bundle!=snapshot_relations(store,tuple(saved['messages']),max_nodes=limit):raise RegisterError('reply_snapshot_changed')
    if before!=source_state():raise RegisterError('source_file_changed')
    generated_at=datetime.now(UTC)
    sheets,stats=build_register(saved,RunScope('max','max_link',info['chat_id']),
        RequestedPeriod(info['requested_from'],info['requested_to']),offset=parse_offset(info['ui_offset']),
        zone_name=ui_zone,source=db,generated_at=generated_at,source_sha256=before[0],
        expected_count=expected_count,manual_set=manual_set,manual_authors=manual_authors,
        terminal_codes={r.code for r in terminals} if terminals else None)
    sheets['О выгрузке'].append(('Импорты справочника',json.dumps(catalog_imports,ensure_ascii=False)))
    from .business_register import business_register
    if with_replies:
        from .reply_reporting import project_replies,add_business_replies
        period=RequestedPeriod(info['requested_from'],info['requested_to']);offset=parse_offset(info['ui_offset'])
        sheets,reply_stats,reply_context=project_replies(sheets,saved,relation_bundle,offset=offset,period=period,terminal_codes={r.code for r in terminals} if terminals else None)
        if history_report is not None:
            from .history_register import assess_reply_context
            assess_reply_context(reply_context,history_report)
            reply_stats['reply_count_complete']=reply_context['complete']
        stats.update(reply_stats)
    business=business_register(sheets,terminals)
    if with_replies:business=add_business_replies(business,reply_context,offset=offset,period=period)
    if history_report is not None:
        from .history_register import annotate_history
        annotate_history(business,history_report)
    if formatting_accepted:
        business['О выгрузке'].append(('Приёмка оформления','Четыре правки оформления приняты пользователем; не приёмка связей или полноты периода'))
    output=Path(output)
    diagnostics_output=Path(diagnostics_output) if diagnostics_output is not None else output.with_name(output.stem+'_diagnostics.xlsx')
    if output.resolve()==diagnostics_output.resolve() or output.exists() or diagnostics_output.exists():
        raise RegisterError('new_separate_outputs_required')
    write_register(sheets,diagnostics_output,generated_at=generated_at)
    result=write_register(business,Path(output),generated_at=generated_at)
    if before!=source_state():raise RegisterError('source_file_changed_after_export')
    return result,stats,business


class _Parser(argparse.ArgumentParser):
    def error(self,message):
        raise RegisterError('invalid_cli_arguments')


def main(argv=None):
    parser=_Parser(allow_abbrev=False)
    parser.add_argument('--trial-root',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--diagnostics-output',type=Path)
    parser.add_argument('--ui-zone',required=True);parser.add_argument('--expected-count',type=int,required=True)
    parser.add_argument('--with-replies',action='store_true');parser.add_argument('--formatting-accepted',action='store_true')
    parser.add_argument('--manual-set-accepted',action='store_true');parser.add_argument('--manual-authors-accepted',action='store_true')
    try:
        args=parser.parse_args(argv)
        path,stats,_=export_trial(args.trial_root,args.output,ui_zone=args.ui_zone,expected_count=args.expected_count,
            manual_set=args.manual_set_accepted,manual_authors=args.manual_authors_accepted,diagnostics_output=args.diagnostics_output,with_replies=args.with_replies,formatting_accepted=args.formatting_accepted)
        print(json.dumps({'status':'exported','path':str(path),**stats},ensure_ascii=True));return 0
    except (Exception,KeyboardInterrupt,BaseExceptionGroup):
        print(json.dumps({'status':'failed','code':'message_register_failed'}));return 1


if __name__=='__main__':raise SystemExit(main())

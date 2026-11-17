"""Intermediate offline XLSX of the shared saved-flight projection. No DB writes."""
from dataclasses import dataclass
from datetime import UTC,date,datetime,time
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile
import math,os,re

from .flight_corrections import project_snapshot
from .saved_flights import offset_value


class ExportError(RuntimeError):pass


ACCEPTED=('Дата рейса','Номер рейса','Код отправления','Терминал отправления','Страна отправления','Регион отправления','Дивизион отправления',
          'Код назначения','Терминал назначения','Страна назначения','Регион назначения','Дивизион назначения','Дата сообщения','Время сообщения','Автор','Исходный текст','Ссылка на сообщение')
REVIEW=('Дата сообщения','Время сообщения','Автор','Исходный текст','Предполагаемый номер или номера','Причина уточнения','Ссылка на сообщение')
EXCLUDED=('Дата сообщения','Время сообщения','Автор','Исходный текст','Предполагаемый номер','Причина исключения','Ссылка на сообщение')


@dataclass(frozen=True)
class ExportBook:
    projection: object
    sheets: dict
    generated_at: datetime
    summary: object = None
    monthly: object = None


@dataclass(frozen=True)
class TargetState:
    device: int
    inode: int
    size: int
    modified_ns: int
    digest: str


def target_state(path):
    path=Path(path)
    try:st=path.stat(follow_symlinks=False)
    except FileNotFoundError:return None
    if not path.is_file() or path.is_symlink() or path.is_junction():raise ExportError('Выберите обычный файл .xlsx, а не папку или ссылку.')
    content=path.read_bytes();again=path.stat(follow_symlinks=False)
    if (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns)!=(again.st_dev,again.st_ino,again.st_size,again.st_mtime_ns):raise ExportError('Файл изменился. Выберите его заново и подтвердите перезапись.')
    return TargetState(st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,sha256(content).hexdigest())


def _chunks(value):
    if not isinstance(value,str):return (value,)
    if re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]',value):raise ExportError('Текст содержит символ, недопустимый в Excel. Файл не сохранён; исходные данные не изменены.')
    try:value.encode('utf-16-le')
    except UnicodeEncodeError as exc:raise ExportError('Текст содержит непредставимый символ Unicode. Файл не сохранён.') from exc
    parts=[];start=units=lines=0
    for i,char in enumerate(value):
        amount=2 if ord(char)>0xffff else 1
        if units+amount>32767 or (char=='\n' and lines==250):
            parts.append(value[start:i]);start=i;units=lines=0
        units+=amount;lines+=char=='\n'
    parts.append(value[start:]);return tuple(parts)


def _expand(headers,rows):
    for row in rows:
        for label,value in zip(headers,row):
            if label=='Ссылка на сообщение' and len(value)>2048:raise ExportError('Ссылка слишком длинная для Excel. Файл не сохранён.')
    split=[tuple(_chunks(value) for value in row) for row in rows]
    widths=[max((len(row[i]) for row in split),default=1) for i in range(len(headers))]
    if sum(widths)>16384 or len(rows)+1>1048576 or len(rows)>65530:raise ExportError('Набор превышает ограничения одного листа Excel. Файл не сохранён.')
    expanded=[tuple(label if part==0 else label+' (продолжение '+str(part+1)+')' for label,n in zip(headers,widths) for part in range(n))]
    expanded.extend(tuple(parts[i] if i<len(parts) else None for parts,n in zip(row,widths) for i in range(n)) for row in split)
    return expanded


def _message(row):
    return (date.fromisoformat(row.message_date) if row.message_date!='—' else 'не установлена',
            time.fromisoformat(row.message_time) if row.message_time!='—' else 'не установлено',
            row.record.current_version.author_name or 'не установлен',row.record.current_version.text)


def _terminal(t):
    country=t.country+(' ('+t.country_code+')' if t.country_code else '') if t.country else 'Страна не установлена'
    return (t.code,t.name or 'Название не установлено',country,
        t.region if t.confirmed else 'Принадлежность не определена',
        (t.division or 'Без дивизиона') if t.confirmed else 'Принадлежность не определена')


def _accepted_order(row):
    if row.flight_date is None or len(row.route)!=2:raise ExportError('Для принятой записи не загружены дата рейса или справочник.')
    # ISO date / HH:MM sort chronologically; unknown time sorts after known time.
    return (-row.flight_date.toordinal(),row.message_date,row.message_time,row.key)


def checked_period(period):
    if period is None:return None
    if not isinstance(period,(tuple,list)) or len(period)!=2 or any(type(d) is not date for d in period):
        raise ExportError('Укажите обе даты периода рейсов.')
    if period[0]>period[1]:raise ExportError('Дата «с» не может быть позже даты «по». Исправьте период рейсов.')
    return tuple(period)


def prepare_export(snapshot,*,ui_offset=None,generated_at=None,period=None):
    period=checked_period(period)
    projection=project_snapshot(snapshot,ui_offset=ui_offset)
    generated_at=generated_at or datetime.now(UTC)
    if generated_at.tzinfo is None or generated_at.utcoffset() is None:raise ExportError('Не определён часовой пояс формирования.')
    generated_at=generated_at.replace(microsecond=0);offset=offset_value(ui_offset) or UTC
    selected=tuple(row for row in sorted(projection.accepted,key=_accepted_order) if period is None or period[0]<=row.flight_date<=period[1])
    rows=[]
    for row in selected:
        rows.append((row.flight_date,row.number_text,*_terminal(row.route[0]),*_terminal(row.route[1]),*_message(row),row.link))
    total=len(snapshot.messages)
    if total!=len(projection.accepted)+len(projection.clarification)+len(projection.excluded)+projection.not_included:raise ExportError('Нарушена согласованность количества сообщений.')
    unknown=sum(r.current_version.text is None for r in snapshot.messages)
    zone='UTC'+ui_offset if ui_offset else 'UTC (формирование); единого подтверждённого пояса сообщений нет'
    metadata=[('Параметр','Значение'),
        ('Сформировано',generated_at.astimezone(offset).replace(tzinfo=None)),('Часовой пояс',zone),
        ('Источник','Текущий сохранённый набор. Чат повторно не проверялся; поиск и вкладка приложения не ограничивают выгрузку.'),
        ('Всего сообщений',total),('Принятые',len(projection.accepted)),('Требуют уточнения',len(projection.clarification)),
        ('Исключены вручную',len(projection.excluded)),('Не включены автоматически',projection.not_included),
        ('Собственный текст не подтверждён',unknown),
        ('Ограничение исходных данных','Записи без подтверждённого состояния собственного текста нельзя считать доказанно пустыми или доказанно не содержащими рейса. Повторное извлечение не выполнялось.'),
        ('Полнота','Отчёт построен по сохранённым данным; полнота истории чата не подтверждена'),
        ('Правила','Каждое принятое сообщение - отдельная строка. Уточнения, ручные исключения и автоматически не включённые сообщения не входят в число принятых нарушений.'),
        ('Принадлежность','Структура разрешена на дату рейса по сохранённой истории. «Без дивизиона» означает подтверждённое отсутствие дивизиона; «Принадлежность не определена» не является распределением по региону.'),
        ('Ручные решения','Учтены действующие исправления, исключения и отмена. Устаревшие и конфликтные решения показаны в уточнении по действующим правилам приложения.'),
        ('Длинные тексты','Полные значения сохранены в колонках продолжения, если не помещаются в одну ячейку. Высоту строки можно увеличить; содержимое доступно в строке формул.')]
    scope=('с '+period[0].strftime('%d.%m.%Y')+' по '+period[1].strftime('%d.%m.%Y')+' включительно') if period else 'весь сохранённый набор'
    metadata.extend([('Период по дате рейса',scope),('Принятые за период',len(selected)),
        ('Область счётчиков','Общие счётчики выше относятся ко всему сохранённому набору; число принятых за период указано отдельно.'),
        ('Лист «Принятые»','Принятые по дате рейса: '+scope),
        ('Лист «Сводка по отправлениям»','Сводка и детализация по дате рейса: '+scope),
        ('Лист «Требуют уточнения»','Весь сохранённый набор, без ограничения периодом; дата рейса не подтверждена.'),
        ('Лист «Исключённые вручную»','Весь сохранённый набор активных ручных исключений, без ограничения периодом; дата рейса не назначается.'),
        ('Лист «О выгрузке»','Метаданные всего сохранённого набора и явно выбранного периода.')])
    sheets={'Принятые':_expand(ACCEPTED,rows),
        'Требуют уточнения':_expand(REVIEW,[(*_message(r),r.number_text,r.reason_text,r.link) for r in projection.clarification]),
        'Исключённые вручную':_expand(EXCLUDED,[(*_message(r),r.number_text,r.exclusion_reason,r.link) for r in projection.excluded]),
        'О выгрузке':metadata}
    from .departure_summary import NAME,prepare
    summary=prepare(selected,period,_expand);sheets[NAME]=summary.rows
    from .monthly_summary import prepare as prepare_monthly,TERMINALS,REGIONS
    monthly=prepare_monthly(selected,period,generated_at.astimezone(offset),_expand)
    sheets.update(monthly.sheets)
    metadata.extend([('Лист «'+name+'»','Только принятые по дате рейса: '+scope) for name in (TERMINALS,REGIONS)])
    from .refresh_state import freshness_rows
    metadata.extend(freshness_rows(getattr(snapshot,'collection_runs',()),backup_state=getattr(snapshot,'collection_backup',None)))
    return ExportBook(projection,sheets,generated_at,summary,monthly)


def _workbook(book):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment,Font,PatternFill
    from openpyxl.utils import get_column_letter
    from .message_register import _text_cell
    wb=Workbook();wb.remove(wb.active);wb.properties.creator='max-logistics-collector'
    wb.properties.created=wb.properties.modified=book.generated_at.astimezone(UTC).replace(tzinfo=None)
    for name,rows in book.sheets.items():
        from .departure_summary import NAME,format_sheet
        from .monthly_summary import TERMINALS,REGIONS,format_sheet as format_monthly
        if name in (TERMINALS,REGIONS) and book.monthly is not None:
            ws=wb.create_sheet(name);ws.sheet_view.showGridLines=False
            for i,row in enumerate(rows,1):
                for j,value in enumerate(row,1):_text_cell(ws.cell(i,j),value)
            format_monthly(ws,book.monthly)
            ws.page_setup.orientation='landscape';ws.page_setup.paperSize=ws.PAPERSIZE_A3
            ws.page_setup.fitToWidth=1;ws.page_setup.fitToHeight=1;ws.sheet_properties.pageSetUpPr.fitToPage=True
            continue
        if name==NAME and book.summary is not None:
            ws=wb.create_sheet(name);ws.sheet_view.showGridLines=False
            for i,row in enumerate(rows,1):
                for j,value in enumerate(row,1):
                    if isinstance(value,date) and value.year<1900:raise ExportError('Дата до 1900 года не представима выбранным форматом Excel.')
                    _text_cell(ws.cell(i,j),value)
            format_sheet(ws,book.summary)
            ws.page_setup.orientation='landscape';ws.page_setup.paperSize=ws.PAPERSIZE_A3
            ws.page_setup.fitToWidth=1;ws.page_setup.fitToHeight=0;ws.sheet_properties.pageSetUpPr.fitToPage=True
            continue
        ws=wb.create_sheet(name);ws.freeze_panes='A2' if name=='О выгрузке' else 'C2';ws.sheet_view.showGridLines=False
        sizes=[]
        for label in rows[0]:
            width=(44 if name=='О выгрузке' and not sizes else 110 if name=='О выгрузке' else
                   76 if 'текст' in label else 60 if 'Причина' in label else 48 if 'Ссылка' in label else 28 if 'номер' in label.lower() else 26 if any(x in label for x in ('Терминал','Страна','Регион','Дивизион')) else 24 if label=='Автор' else 18)
            sizes.append(width)
        for i,row in enumerate(rows,1):
            for j,value in enumerate(row,1):
                if isinstance(value,date) and value.year<1900:raise ExportError('Дата до 1900 года не представима выбранным форматом Excel. Файл не сохранён.')
                cell=ws.cell(i,j);_text_cell(cell,value)
                cell.font=Font(name='Calibri',size=11,color='183541');cell.alignment=Alignment(vertical='top',wrap_text=True)
                if isinstance(value,datetime):cell.number_format='dd.mm.yyyy hh:mm:ss'
                elif isinstance(value,date):cell.number_format='dd.mm.yyyy'
                elif isinstance(value,time):cell.number_format='hh:mm'
                if i==1:cell.fill=PatternFill('solid',fgColor='183153');cell.font=Font(name='Calibri',size=11,bold=True,color='FFFFFF')
                elif i%2==0:cell.fill=PatternFill('solid',fgColor='F0F5F8')
                if i>1 and rows[0][j-1]=='Ссылка на сообщение':
                    cell.hyperlink=value;cell.font=Font(name='Calibri',size=11,color='0563C1',underline='single')
            lines=max((sum(max(1,math.ceil(len(line)/max(8,sizes[j]-3))) for line in str(value or '').split('\n')) for j,value in enumerate(row)),default=1)
            ws.row_dimensions[i].height=46 if i==1 else min(160,max(32,lines*16+8))
        for i,width in enumerate(sizes,1):ws.column_dimensions[get_column_letter(i)].width=width
        ws.auto_filter.ref=ws.dimensions
        ws.print_title_rows='1:1';ws.page_setup.orientation='landscape';ws.page_setup.paperSize=ws.PAPERSIZE_A3
        ws.page_setup.fitToWidth=1;ws.page_setup.fitToHeight=0;ws.sheet_properties.pageSetUpPr.fitToPage=True;ws.print_area=ws.dimensions
    return wb


def _save(book,path):
    """Use the existing text/readback contract; preserve literal CR on Windows XML."""
    from openpyxl import LXML
    from openpyxl.utils.escape import unescape
    from .message_register import verify_workbook
    wb=_workbook(book)
    try:
        encoded=BytesIO();wb.save(encoded)
    finally:wb.close()
    with ZipFile(BytesIO(encoded.getvalue())) as source,path.open('xb') as stream:
        with ZipFile(stream,'w') as target:
            for item in source.infolist():
                content=source.read(item.filename)
                if item.filename.startswith('xl/worksheets/') and item.filename.endswith('.xml'):
                    if not LXML and os.linesep=='\r\n':content=content.replace(b'\r\n',b'\n')
                    # Escape only the lead underscore, including overlapping patterns.
                    # After serialization avoids openpyxl truncating the expanded XML text.
                    content=re.sub(rb'_x(?=[0-9A-Fa-f]{4}_)',b'_x005F_x',content)
                    content=content.replace(b'\r',b'&#13;')
                target.writestr(item,content)
        stream.flush();os.fsync(stream.fileno())
    verify_workbook(path,book.sheets,text_decoder=unescape)
    if book.summary is not None:
        from .departure_summary import verify_chart
        verify_chart(path,book.summary)
    if book.monthly is not None:
        from .monthly_summary import verify_charts
        verify_charts(path,book.monthly)


def write_export(book,path,*,expected=None):
    from .desktop_workspace import outside
    from .private_files import private_directory
    path=outside(path)
    if path.suffix.lower()!='.xlsx':raise ExportError('Укажите файл с расширением .xlsx.')
    if not path.parent.is_dir():raise ExportError('Папка сохранения не существует.')
    if target_state(path)!=expected:raise ExportError('Файл уже существует или изменился. Выберите его заново и подтвердите перезапись.')
    staging=path.parent/('.excel-'+str(uuid4()));temporary=staging/'book.xlsx'
    private_directory(staging,exclusive=True)
    try:
        _save(book,temporary)
        if target_state(path)!=expected:raise ExportError('Файл изменился во время выгрузки. Исходный файл сохранён; подтвердите перезапись заново.')
        if expected is None:
            os.link(temporary,path)  # Atomic no-clobber publication, also on Windows.
        else:os.replace(temporary,path)
    finally:
        try:
            temporary.unlink(missing_ok=True);staging.rmdir()
        except OSError:pass  # A private orphan must not turn a successful publication into failure.
    return path

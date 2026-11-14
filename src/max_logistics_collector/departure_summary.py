"""Presentation of accepted saved messages only; no admission or directory rules."""
from collections import Counter
from dataclasses import dataclass
import math

NAME='Сводка по отправлениям'
DETAIL=('Дата рейса','Отправление','Регион отправления','Получение','Номер рейса','Автор','Сообщение','Ссылка на сообщение')
UNKNOWN='Принадлежность не определена'

@dataclass(frozen=True)
class DepartureSummary:
    rows: tuple
    groups: tuple
    detail_header: int
    count_column: int
    table_columns: int
    detail_columns: int
    chart_column: int
    total: int


def region(terminal):
    return terminal.region if terminal.confirmed and terminal.region else UNKNOWN


def prepare(rows,period,expand):
    counts=Counter((r.route[0].code,region(r.route[0])) for r in rows)
    groups=tuple((code,area,count) for (code,area),count in sorted(counts.items(),key=lambda v:(-v[1],v[0][0],v[0][1])))
    table=expand(('Терминал отправления','Регион отправления','Количество нарушений'),[*groups,('Итого',None,len(rows))])
    details=expand(DETAIL,[(r.flight_date,r.route[0].code,region(r.route[0]),r.route[1].code,r.number_text,
        r.record.current_version.author_name or 'не установлен',r.record.current_version.text,r.link) for r in rows])
    if period:span=period
    elif rows:span=(min(r.flight_date for r in rows),max(r.flight_date for r in rows))
    else:span=None
    title='Нарушения по терминалам отправления: '+(span[0].strftime('%d.%m.%Y')+' - '+span[1].strftime('%d.%m.%Y') if span else 'весь сохранённый набор (нет принятых рейсов)')
    scope='Дата рейса, обе границы включительно.' if period else 'Весь сохранённый набор; показаны крайние даты принятых рейсов.'
    if not rows:scope+=' За выбранный период принятых записей нет. Итого: 0.'
    # Native Excel chart is 13 cm high. Rows 4 onward have 24 pt height.
    detail_header=max(4+len(table)+3,4+math.ceil(13/2.54*72/24)+3)+1
    width=max(8,len(table[0]),len(details[0]))
    grid=[[title],[scope],[],*table]
    while len(grid)<detail_header-2:grid.append([])
    grid.append(['Детализация по дате рейса'])
    grid.extend(details)
    padded=tuple(tuple(row)+(None,)*(width-len(row)) for row in grid)
    return DepartureSummary(padded,groups,detail_header,table[0].index('Количество нарушений')+1,len(table[0]),len(details[0]),max(5,len(table[0])+2),len(rows))


def format_sheet(ws,summary):
    from openpyxl.chart import BarChart,Reference
    from openpyxl.chart.label import DataLabelList
    from openpyxl.styles import Font,PatternFill,Alignment
    from openpyxl.utils import get_column_letter
    dark=PatternFill('solid',fgColor='183153')
    for row in ws:
        for c in row:
            c.font=Font(name='Calibri',size=11,color='183541');c.alignment=Alignment(vertical='top',wrap_text=True)
    # Detail column sizing also fits the group table. Long values stay complete.
    sizes=(16,18,28,18,25,24,68,44)
    for i in range(1,ws.max_column+1):ws.column_dimensions[get_column_letter(i)].width=sizes[i-1] if i<=8 else 48
    ws.row_dimensions[1].height=38;ws.row_dimensions[2].height=42
    ws.merge_cells(start_row=1,start_column=1,end_row=1,end_column=ws.max_column)
    ws.merge_cells(start_row=2,start_column=1,end_row=2,end_column=ws.max_column)
    ws.cell(1,1).font=Font(name='Calibri',size=16,bold=True,color='183153')
    for n in range(4,summary.detail_header-1):ws.row_dimensions[n].height=24
    total_row=5+len(summary.groups)
    for n in (4,summary.detail_header):
        for c in ws[n][:summary.table_columns if n==4 else summary.detail_columns]:c.fill=dark;c.font=Font(name='Calibri',size=11,bold=True,color='FFFFFF')
        ws.row_dimensions[n].height=40
    for c in ws[total_row][:summary.table_columns]:c.fill=PatternFill('solid',fgColor='D2E9E5');c.font=Font(name='Calibri',size=11,bold=True,color='183541')
    ws.merge_cells(start_row=summary.detail_header-1,start_column=1,end_row=summary.detail_header-1,end_column=ws.max_column)
    for n in range(5,total_row):
        line_count=max((sum(max(1,math.ceil(len(line)/max(8,sizes[j]-3))) for line in str(value or '').split('\n')) for j,value in enumerate(summary.rows[n-1][:summary.table_columns]) if j<len(sizes)),default=1)
        ws.row_dimensions[n].height=min(160,max(24,line_count*16+8))
    headers=summary.rows[summary.detail_header-1]
    for n in range(summary.detail_header+1,len(summary.rows)+1):
        values=summary.rows[n-1]
        for j,label in enumerate(headers,1):
            if label=='Ссылка на сообщение' and values[j-1]:
                ws.cell(n,j).hyperlink=values[j-1];ws.cell(n,j).font=Font(name='Calibri',size=11,color='0563C1',underline='single')
            if label=='Дата рейса':ws.cell(n,j).number_format='dd.mm.yyyy'
        lines=max((sum(max(1,math.ceil(len(line)/max(8,ws.column_dimensions[get_column_letter(j)].width-3))) for line in str(value or '').split('\n')) for j,value in enumerate(values,1)),default=1)
        ws.row_dimensions[n].height=min(160,max(34,lines*16+8))
    if summary.groups:
        chart=BarChart();chart.type='col';chart.style=10;chart.title='Нарушения по терминалам отправления'
        chart.y_axis.title='Количество нарушений';chart.x_axis.title=None;chart.legend=None
        chart.title.overlay=False;chart.y_axis.title.overlay=False
        chart.height=13;chart.width=max(22,len(summary.groups)*0.65)
        chart.add_data(Reference(ws,min_col=summary.count_column,min_row=4,max_row=4+len(summary.groups)),titles_from_data=True)
        from openpyxl.chart.data_source import AxDataSource,MultiLevelStrRef
        chart.series[0].cat=AxDataSource(multiLvlStrRef=MultiLevelStrRef(f=str(Reference(ws,min_col=1,max_col=2,min_row=5,max_row=4+len(summary.groups)))))
        chart.x_axis.noMultiLvlLbl=False
        chart.dataLabels=DataLabelList();chart.dataLabels.showVal=True
        chart.dataLabels.showLegendKey=False;chart.dataLabels.showCatName=False;chart.dataLabels.showSerName=False
        chart.dataLabels.showPercent=False;chart.dataLabels.showLeaderLines=False;chart.dataLabels.dLblPos='outEnd'
        chart.x_axis.delete=False;chart.y_axis.delete=False
        chart.x_axis.axPos='b';chart.y_axis.axPos='l';chart.x_axis.tickLblPos='low';chart.y_axis.tickLblPos='nextTo'
        chart.y_axis.scaling.min=0;chart.y_axis.majorUnit=max(1,math.ceil(max(g[2] for g in summary.groups)/6));chart.y_axis.numFmt='0'
        # Let native Excel reserve space for all multi-level labels.
        chart.layout=None
        ws.add_chart(chart,get_column_letter(summary.chart_column)+'4')
    # Keep only the title fixed: freezing the group/detail block can fill the viewport.
    ws.freeze_panes='A2'
    ws.auto_filter.ref='A'+str(summary.detail_header)+':'+get_column_letter(summary.detail_columns)+str(len(summary.rows))
    ws.print_title_rows=str(summary.detail_header)+':'+str(summary.detail_header)
    # Include the whole chart, with no arbitrary group limit or blank print tail.
    print_columns=ws.max_column
    if summary.groups:
        right=sum(ws.column_dimensions[get_column_letter(j)].width*7+5 for j in range(1,summary.chart_column))+chart.width*96/2.54
        covered=sum(ws.column_dimensions[get_column_letter(j)].width*7+5 for j in range(1,print_columns+1))
        while covered<right:
            print_columns+=1;covered+=ws.column_dimensions[get_column_letter(print_columns)].width*7+5
    ws.print_area='A1:'+get_column_letter(print_columns)+str(len(summary.rows))


def verify_chart(path,summary):
    """Readback the actual chart references; never publish a mismatched chart."""
    from openpyxl import load_workbook
    from openpyxl.chart import BarChart
    with path.open('rb') as stream:
        wb=load_workbook(stream,data_only=False)
        try:
            ws=wb[NAME]
            if not summary.groups:
                if ws._charts:raise ValueError('Unexpected chart for empty period')
                return
            if len(ws._charts)!=1:raise ValueError('Summary chart missing')
            chart=ws._charts[0]
            if not isinstance(chart,BarChart) or chart.type!='col' or len(chart.series)!=1:raise ValueError('Invalid summary chart')
            from openpyxl.chart import Reference
            values=str(Reference(ws,min_col=summary.count_column,min_row=5,max_row=4+len(summary.groups)))
            categories=str(Reference(ws,min_col=1,max_col=2,min_row=5,max_row=4+len(summary.groups)))
            if chart.series[0].val.numRef.f!=values or chart.series[0].cat.multiLvlStrRef.f!=categories:raise ValueError('Summary chart range mismatch')
            actual=tuple((ws.cell(i,1).value,ws.cell(i,summary.count_column).value) for i in range(5,5+len(summary.groups)))
            if actual!=tuple((g[0],g[2]) for g in summary.groups):raise ValueError('Summary chart values mismatch')
            if chart.anchor._from.row!=3 or chart.anchor._from.col!=summary.chart_column-1:raise ValueError('Summary chart anchor mismatch')
        finally:wb.close()

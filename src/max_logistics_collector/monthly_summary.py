"""Monthly presentation of the export's already selected, accepted messages."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
import math

from .departure_summary import UNKNOWN

TERMINALS='Терминалы по месяцам'
REGIONS='Регионы отправления'
MONTHS=('янв','фев','мар','апр','май','июн','июл','авг','сен','окт','ноя','дек')


@dataclass(frozen=True)
class MonthlySummary:
    sheets: dict
    months: tuple
    terminal_groups: tuple
    region_groups: tuple
    total: int
    terminal_total_row: int
    region_total_row: int
    period_header: int
    terminal_month_column: int
    region_month_column: int
    terminal_columns: int
    region_columns: int
    period_columns: int


def month_axis(rows,period):
    span=period or ((min(r.flight_date for r in rows),max(r.flight_date for r in rows)) if rows else None)
    if span is None:return ()
    first=span[0].year*12+span[0].month-1;last=span[1].year*12+span[1].month-1
    return tuple(date(n//12,n%12+1,1) for n in range(first,last+1))


def _region(t):
    # A migrated legacy basis is an independent historical geography namespace.
    # Unknown membership has no known regional identity, even with a known country.
    return (t.region_basis or 'catalog',t.region_code) if t.confirmed and t.region_code and t.region else None


def prepare(rows,period,generated_at,expand):
    months=month_axis(rows,period)
    labels=tuple(MONTHS[d.month-1]+' '+str(d.year) for d in months)
    terminal=Counter();regional=Counter();names={};countries={}
    # Latest selected historical display label wins for a stable ID; no name grouping.
    for r in sorted(rows,key=lambda r:(r.flight_date,r.key)):
        t=r.route[0];key=_region(t);month=r.flight_date.replace(day=1)
        terminal[t.code,key,month]+=1;regional[key,month]+=1
        names[key]=t.region if key is not None else UNKNOWN
        countries[key]=t.region_country_name or t.region_country_ref or 'Страна не установлена'
    by_name=defaultdict(list)
    for key,name in names.items():by_name[name].append(key)
    display={key:(name+' ('+countries[key]+')' if key is not None and len(by_name[name])>1 else name) for key,name in names.items()}
    # Same country names or missing country facts still must not hide distinct IDs.
    collisions=Counter(display.values())
    display={key:(value+' ['+key[1]+'; '+key[0]+']' if key is not None and collisions[value]>1 else value) for key,value in display.items()}
    region_keys=sorted(names,key=lambda k:(k is None,display[k],k or ''))
    terminal_keys=sorted({(code,key) for code,key,_ in terminal},key=lambda k:(k[0],k[1] is None,display[k[1]],k[1] or ''))
    tgroups=tuple((code,display[key],tuple(terminal[code,key,d] for d in months)) for code,key in terminal_keys)
    rgroups=tuple((display[key],tuple(regional[key,d] for d in months)) for key in region_keys)
    totals=tuple(sum(regional[key,d] for key in region_keys) for d in months)
    ttable=expand(('Терминал отправления','Регион отправления',*labels,'Итого'),
        [(code,area,*values,sum(values)) for code,area,values in tgroups]+[('Итого',None,*totals,len(rows))])
    rtable=expand(('Регион отправления',*labels,'Итого'),
        [(area,*values,sum(values)) for area,values in rgroups]+[('Итого',*totals,len(rows))])
    # Period table uses the same identities and counts as the monthly table.
    period_groups=sorted(((area,sum(values)) for area,values in rgroups),key=lambda p:(-p[1],p[0]))
    ptable=expand(('Регион отправления','Количество нарушений'),[*period_groups,('Итого',len(rows))])
    scope=('с '+period[0].strftime('%d.%m.%Y')+' по '+period[1].strftime('%d.%m.%Y')+' включительно') if period else 'Весь сохранённый набор'
    if not period and months:
        scope+='; даты рейса '+min(r.flight_date for r in rows).strftime('%d.%m.%Y')+' - '+max(r.flight_date for r in rows).strftime('%d.%m.%Y')
    note='Сформировано '+generated_at.strftime('%d.%m.%Y %H:%M:%S %z')+'. Учёт по дате рейса. '+scope+'.'
    if not rows:note+=' Принятых нарушений нет. Итого: 0.'
    tgrid=[['Нарушения по терминалам отправления, по месяцам: '+scope],[note],[],*ttable]
    rgrid=[['Нарушения по регионам отправления: '+scope],[note],[],*rtable,[],[],['Сводка за период: '+scope],*ptable]
    def pad(grid):
        width=max(8,max(map(len,grid)))
        return tuple(tuple(row)+(None,)*(width-len(row)) for row in grid)
    return MonthlySummary({TERMINALS:pad(tgrid),REGIONS:pad(rgrid)},months,tgroups,rgroups,len(rows),
        4+len(tgroups)+1,4+len(rgroups)+1,4+len(rgroups)+5,
        ttable[0].index(labels[0])+1 if labels else len(ttable[0]),
        rtable[0].index(labels[0])+1 if labels else len(rtable[0]),
        len(ttable[0]),len(rtable[0]),len(ptable[0]))


def _specs(summary,name):
    # (kind, header row, data start/end row, value start/end col, categories row/cols)
    if name==TERMINALS:
        if not summary.months or not summary.terminal_groups:return ()
        return (('line',4,summary.terminal_total_row,summary.terminal_total_row,
            summary.terminal_month_column,summary.terminal_month_column+len(summary.months)-1),)
    if not summary.region_groups:return ()
    return (('bar',summary.period_header,summary.period_header+1,
        summary.period_header+len(summary.region_groups),summary.period_columns,summary.period_columns),)


def format_sheet(ws,summary):
    from openpyxl.chart import BarChart,LineChart,Reference
    from openpyxl.chart.label import DataLabelList
    from openpyxl.styles import Alignment,Font,PatternFill
    from openpyxl.utils import get_column_letter as col
    terminal=ws.title==TERMINALS
    endcol=summary.terminal_columns if terminal else summary.region_columns
    totalrow=summary.terminal_total_row if terminal else summary.region_total_row
    monthcol=summary.terminal_month_column if terminal else summary.region_month_column
    headers=[4]+([] if terminal else [summary.period_header])
    totals=[totalrow]+([] if terminal else [summary.period_header+len(summary.region_groups)+1])
    for row in ws:
        for c in row:
            c.font=Font(name='Calibri',size=11,color='183541');c.alignment=Alignment(vertical='top',wrap_text=True)
            if isinstance(c.value,int):c.number_format='0'
    for j in range(1,ws.max_column+1):
        ws.column_dimensions[col(j)].width=20 if terminal and j==1 else 44 if j<monthcol else 14
    for row in ws:
        n=row[0].row
        lines=max((sum(max(1,math.ceil(len(line)/max(8,ws.column_dimensions[col(c.column)].width-3))) for line in str(c.value or '').split('\n')) for c in row),default=1)
        ws.row_dimensions[n].height=min(180,max(25,lines*16+8))
    for n in (1,2):
        ws.merge_cells(start_row=n,start_column=1,end_row=n,end_column=ws.max_column)
        ws.row_dimensions[n].height=46 if n==1 else 60
    ws.cell(1,1).font=Font(name='Calibri',size=16,bold=True,color='183153')
    if not terminal:
        n=summary.period_header-1
        ws.merge_cells(start_row=n,start_column=1,end_row=n,end_column=ws.max_column)
        ws.row_dimensions[n].height=46;ws.cell(n,1).font=Font(name='Calibri',size=13,bold=True,color='183153')
    for n in headers:
        width=endcol if n==4 else summary.period_columns
        for c in ws[n][:width]:c.fill=PatternFill('solid',fgColor='183153');c.font=Font(name='Calibri',size=11,bold=True,color='FFFFFF')
        ws.row_dimensions[n].height=46
    for n in totals:
        width=endcol if n==totalrow else summary.period_columns
        for c in ws[n][:width]:c.fill=PatternFill('solid',fgColor='D2E9E5');c.font=Font(name='Calibri',size=11,bold=True,color='183541')
    printcol=ws.max_column;printrow=ws.max_row
    for kind,header,start,end,first,last in _specs(summary,ws.title):
        chart=LineChart() if kind=='line' else BarChart()
        chart.style=13 if kind=='line' else 10
        chart.title='Всего нарушений по месяцам' if kind=='line' else 'Нарушения по регионам отправления за период'
        chart.legend=None;chart.y_axis.title='Количество нарушений';chart.title.overlay=False;chart.y_axis.title.overlay=False
        chart.height=13;chart.width=max(24,(len(summary.months) if kind=='line' else len(summary.region_groups))*1.1)
        if kind=='line':
            chart.add_data(Reference(ws,min_col=first,max_col=last,min_row=start,max_row=end),from_rows=True,titles_from_data=False)
            chart.set_categories(Reference(ws,min_col=first,max_col=last,min_row=header,max_row=header))
            chart.series[0].marker.symbol='circle';chart.series[0].marker.size=5;chart.series[0].smooth=False;chart.smooth=False
            anchor_col=1;anchor_row=totalrow+3
        else:
            chart.type='col'
            chart.add_data(Reference(ws,min_col=first,min_row=header,max_row=end),titles_from_data=True)
            if first==2:chart.set_categories(Reference(ws,min_col=1,min_row=start,max_row=end))
            else:
                from openpyxl.chart.data_source import AxDataSource,MultiLevelStrRef
                chart.series[0].cat=AxDataSource(multiLvlStrRef=MultiLevelStrRef(f=str(Reference(ws,min_col=1,max_col=first-1,min_row=start,max_row=end))))
            anchor_col=max(4,summary.period_columns+2);anchor_row=header
        chart.dataLabels=DataLabelList();chart.dataLabels.showVal=True;chart.dataLabels.showLegendKey=False
        chart.dataLabels.showCatName=False;chart.dataLabels.showSerName=False
        chart.dataLabels.dLblPos='t' if kind=='line' else 'outEnd'
        chart.x_axis.delete=False;chart.y_axis.delete=False;chart.x_axis.tickLblPos='low';chart.y_axis.tickLblPos='nextTo'
        chart.y_axis.scaling.min=0;chart.y_axis.numFmt='0'
        maximum=max((sum(g[2][i] for g in summary.terminal_groups) for i in range(len(summary.months))),default=0) if kind=='line' else max(sum(g[1]) for g in summary.region_groups)
        chart.y_axis.majorUnit=max(1,math.ceil(maximum/6))
        ws.add_chart(chart,col(anchor_col)+str(anchor_row))
        right=sum(ws.column_dimensions[col(j)].width*7+5 for j in range(1,anchor_col))+chart.width*96/2.54
        covered=sum(ws.column_dimensions[col(j)].width*7+5 for j in range(1,printcol+1))
        while covered<right:
            printcol+=1;ws.column_dimensions[col(printcol)].width=14;covered+=14*7+5
        bottom=sum(ws.row_dimensions[j].height or 25 for j in range(1,anchor_row))+chart.height/2.54*72
        height=sum(ws.row_dimensions[j].height or 25 for j in range(1,printrow+1))
        while height<bottom:printrow+=1;ws.row_dimensions[printrow].height=25;height+=25
    # Four tall heading rows can consume a compact window at enlarged zoom.
    ws.freeze_panes='A2'
    ws.auto_filter.ref='A4:'+col(endcol)+str(totalrow-1 if totalrow>5 else 4)
    ws.print_title_rows='1:4';ws.print_area='A1:'+col(printcol)+str(printrow)


def verify_charts(path,summary):
    """Validate persisted chart categories and values before atomic publication."""
    from openpyxl import load_workbook
    from openpyxl.chart import LineChart,BarChart,Reference
    with path.open('rb') as stream:
        wb=load_workbook(stream)
        try:
            for name in (TERMINALS,REGIONS):
                ws=wb[name];specs=_specs(summary,name)
                if len(ws._charts)!=len(specs):raise ValueError('Monthly chart count mismatch')
                for chart,(kind,header,start,end,first,last) in zip(ws._charts,specs):
                    if not isinstance(chart,LineChart if kind=='line' else BarChart) or len(chart.series)!=1:raise ValueError('Monthly chart type mismatch')
                    series=chart.series[0]
                    values=str(Reference(ws,min_col=first,max_col=last,min_row=start,max_row=end))
                    if series.val.numRef.f!=values:raise ValueError('Monthly chart values range mismatch')
                    categories=str(Reference(ws,min_col=first if kind=='line' else 1,max_col=last if kind=='line' else first-1,min_row=header if kind=='line' else start,max_row=header if kind=='line' else end))
                    cat=series.cat.multiLvlStrRef if kind=='bar' and first>2 else series.cat.numRef
                    if cat is None or cat.f!=categories:raise ValueError('Monthly chart category range mismatch')
                    if kind=='line':
                        actual=tuple(ws.cell(start,j).value for j in range(first,last+1))
                        expected=tuple(sum(g[1][i] for g in summary.region_groups) for i in range(len(summary.months)))
                    else:
                        actual=tuple(ws.cell(i,first).value for i in range(start,end+1))
                        expected=tuple(sorted((sum(g[1]) for g in summary.region_groups),reverse=True))
                    if actual!=expected:raise ValueError('Monthly chart values mismatch')
        finally:wb.close()

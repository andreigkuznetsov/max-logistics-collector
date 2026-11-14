"""Generated typography must never rewrite source, author, reason or journal."""
from datetime import date
from copy import deepcopy
from openpyxl import load_workbook
from max_logistics_collector.offline_excel import prepare_export,write_export
from tests.test_offline_excel import state

def test_short_generated_dashes_preserve_original_text_author_reason_and_history(tmp_path):
    original='0711GOJMOI1\nИсходный текст — оставить – буквально'
    reason='Пользовательская причина — оставить – буквально'
    author='Автор — имя – буквально'
    s=state((original,'0711gojmoi1 — уточнение','0711gojmoi1 – исключение'))
    s.messages[0].current_version.author_name=author
    event=dict(id=1,message_id=3,source_revision=1,kind='exclude',number=None,
        after=dict(decision_id=1,source_revision=1,kind='exclude'),reason=reason)
    s.decisions.update(history=[event],states={3:dict(active_id=1)})
    history=deepcopy(s.decisions);sources=deepcopy(s.messages)
    b=prepare_export(s,period=(date(2026,11,7),date(2026,11,7)))
    assert (len(b.projection.accepted),len(b.projection.clarification),len(b.projection.excluded))==(1,1,1)
    assert b.summary.total==1 and '07.11.2026 - 07.11.2026' in b.summary.rows[0][0]
    assert '—' not in dict(b.sheets['О выгрузке'])['Правила']
    wb=load_workbook(write_export(b,tmp_path/'preserved.xlsx'))
    try:
        assert wb['Принятые'].cell(2,15).value==author and wb['Принятые'].cell(2,16).value==original
        assert wb['Требуют уточнения'].cell(2,4).value==sources[1].current_version.text
        assert wb['Исключённые вручную'].cell(2,6).value==reason
        ws=wb['Сводка по отправлениям'];n=b.summary.detail_header+1
        assert ws.cell(n,6).value==author and ws.cell(n,7).value==original
    finally:wb.close()
    assert s.decisions==history and s.messages==tuple(sources)

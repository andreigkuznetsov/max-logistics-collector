"""Capture real Qt widgets on one isolated synthetic workspace; retain raw evidence."""
import sys
sys.dont_write_bytecode = True
from pathlib import Path
import argparse, json, hashlib
from uuid import uuid4


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--task',type=Path,required=True)
    parser.add_argument('--only',help='Update one named screenshot while preserving the other verified captures')
    args=parser.parse_args();task=args.task
    source=Path(__file__).resolve().parents[1];sys.path.insert(0,str(source/'src'))
    from PySide6.QtCore import Qt,QPoint,QRect,QDate,QTimer
    from PySide6.QtGui import QPainter,QColor,QPen,QFont,QPixmap
    from PySide6.QtWidgets import QApplication,QWidget,QLineEdit,QComboBox,QPushButton,QDateEdit
    from PySide6.QtTest import QTest
    from max_logistics_collector.synthetic_demo import prepare_workspace,chat_fixture
    from max_logistics_collector.flight_corrections import CorrectionSession
    from max_logistics_collector.desktop_workspace import DesktopSession
    from max_logistics_collector.offline_desktop import make_window
    from max_logistics_collector.terminal_desktop import make_directory_dialog,make_add_dialog,make_entity_dialog,make_terminal_details
    from max_logistics_collector.directory_editor_desktop import make_edit_dialog,make_membership_dialog,make_archive_dialog
    from max_logistics_collector.desktop_style import CONTROL_STYLE
    app=QApplication.instance() or QApplication([])
    app.setStyleSheet(CONTROL_STYLE)
    raw=task/'raw-screens';raw.mkdir(exist_ok=True)
    output=source/'src/max_logistics_collector/data/help/images'
    fixture=chat_fixture()
    for record in fixture['messages']:
        if record['id']=='A5':record['author']='Автор неизвестен'
    workspace=task/'synthetic'/'saved'
    if not workspace.exists():workspace=prepare_workspace(task/'synthetic',config=fixture)
    with DesktopSession(workspace) as desktop:
        if desktop.schema_version < 11:desktop.store.enable_manual_authors(task/'synthetic/before-v11.sqlite3')
    manifest=[]
    if args.only and (output.parent/'screenshots.json').exists():
        manifest=json.loads((output.parent/'screenshots.json').read_text(encoding='utf8'))['screens']
        manifest=[item for item in manifest if item['file']!=args.only]
    def widget(dialog,name,kind=QWidget):
        value=dialog.findChild(kind,name)
        if value is None:raise RuntimeError('Missing Qt element '+name)
        return value
    def fill(dialog,name,value):widget(dialog,name,QLineEdit).setText(value)
    def choose(dialog,name,value):
        box=widget(dialog,name,QComboBox);index=box.findData(value)
        if index<0:raise RuntimeError('Missing option '+name+': '+str(value))
        box.setCurrentIndex(index)
    def capture(dialog,name,annotations):
        if args.only and name!=args.only:return
        dialog.show();dialog.raise_();app.processEvents();QTest.qWait(140);app.processEvents()
        grab=dialog.grab();grab.setDevicePixelRatio(1)
        if not grab.save(str(raw/name)):raise RuntimeError('Raw PNG save failed')
        scale=grab.width()/dialog.width();top=38;bottom=34+len(annotations)*30
        canvas=QPixmap(grab.width()+40,grab.height()+top+bottom);canvas.fill(QColor('#ffffff'))
        painter=QPainter(canvas);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(QFont('Segoe UI',11));painter.setPen(QColor('#173b58'))
        painter.drawText(20,25,'Учебный пример • синтетические данные')
        painter.drawPixmap(20,top,grab)
        for number,(object_name,caption) in enumerate(annotations,1):
            target=widget(dialog,object_name)
            center=target.mapTo(dialog,target.rect().center())
            x=int(center.x()*scale)+20;y=int(center.y()*scale)+top
            start=QPoint(max(24,x-60),max(top+12,y-25));end=QPoint(x,y)
            painter.setPen(QPen(QColor('#cb3a20'),3));painter.drawLine(start,end)
            painter.drawLine(end,QPoint(x-10,y-2));painter.drawLine(end,QPoint(x-4,y-10))
            painter.setBrush(QColor('#cb3a20'));painter.drawEllipse(start,12,12)
            painter.setPen(QColor('white'));painter.drawText(QRect(start.x()-10,start.y()-11,20,22),Qt.AlignmentFlag.AlignCenter,str(number))
            painter.setPen(QColor('#173b58'));painter.drawText(20,top+grab.height()+26+(number-1)*30,str(number)+'. '+caption)
        painter.end()
        if not canvas.save(str(output/name)):raise RuntimeError('Annotated PNG save failed')
        manifest.append(dict(file=name,sha256=hashlib.sha256((output/name).read_bytes()).hexdigest(),width=canvas.width(),height=canvas.height(),elements=[a[0] for a in annotations]))
        print('Captured '+name,flush=True)
    with CorrectionSession(workspace,ui_offset='+03:00') as controller:
        def manage(kind,mode,code,values=None):
            return controller.manage_directory(operation_key=str(uuid4()),entity_kind=kind,mode=mode,code=code,values=values,reason='Учебная операция справочника',expected_revision=controller.directory()['revision'])
        if not any(c['ref']=='ZZ' for c in controller.directory()['countries']):
            manage('country','add','ZZ',dict(name='Учебная страна'))
            for suffix,label in [('N','Север'),('S','Юг')]:
                manage('region','add','ZZ-'+suffix,dict(name='Учебный регион '+label,country_ref='ZZ'))
                manage('division','add','ZZ-D'+suffix,dict(name='Учебный дивизион '+label,region_code='ZZ-'+suffix))
            controller.add_terminal(operation_key=str(uuid4()),code='Z99',name='Учебный терминал',country_ref='ZZ',organization_state='division',region_code='ZZ-N',division_code='ZZ-DN')
        def terminal():return next(r for r in controller.directory()['entries'] if r['code']=='Z99')
        window=make_window(controller.projection(),controller,directory=controller.directory())
        window.show();app.processEvents()
        capture(window,'main-window.png',[('openHelp','Откройте руководство здесь или клавишей F1.')])
        directory=make_directory_dialog(window,controller,lambda v:None)
        capture(directory,'directory-list.png',[('directoryKind','Выберите вид справочника.'),('terminalSearch','Найдите запись по коду или названию.'),('showArchived','Включите для просмотра архивных записей.')]);directory.close()
        add=make_add_dialog(window,controller,lambda v:None)
        widget(add,'terminalCode',QComboBox).setEditText('Z98');fill(add,'terminalName','Новый учебный терминал')
        choose(add,'terminalCountry','ZZ');choose(add,'terminalOrganization','division');choose(add,'terminalRegion','ZZ-N');choose(add,'terminalDivision','ZZ-DN')
        capture(add,'terminal-add.png',[('terminalCode','Заполните уникальный код.'),('terminalOrganization','Выберите подтверждённую структуру.'),('saveTerminal','Сохраните терминал и связанные черновики.')]);add.close()
        state=controller.directory();draft=dict(countries={c['ref']:c for c in state['countries']},regions=state['regions'],divisions=state['divisions'])
        for kind,name,code,parent in [('country','country-draft.png','ZY',None),('region','region-draft.png','ZZ-E','ZZ'),('division','division-draft.png','ZZ-DE','ZZ-N')]:
            dialog=make_entity_dialog(window,kind,draft,lambda *a:None,parent_code=parent)
            fill(dialog,'entityCode',code);fill(dialog,'entityName','Учебная новая запись')
            marks=[('entityCode','Укажите код; для страны — две латинские буквы.')]
            if parent:marks.append(('entityParent','Проверьте родительскую запись.'))
            marks.append(('saveEntity','Это черновик до сохранения терминала.'))
            capture(dialog,name,marks);dialog.close()
        edit=make_edit_dialog(window,controller,lambda v:None,'terminal',terminal())
        fill(edit,'directoryName','Учебный терминал — исправленное название');fill(edit,'directoryReason','Исправлена опечатка в названии')
        capture(edit,'terminal-edit.png',[('directoryCode','Сохранённый код не меняется.'),('directoryName','Исправьте название.'),('directoryReason','Укажите причину изменения.')]);edit.close()
        if not any(r['code']=='Z97' for r in controller.directory()['entries']):
            controller.add_terminal(operation_key=str(uuid4()),code='Z97',name='Учебный терминал перевода',country_ref='ZZ',organization_state='division',region_code='ZZ-N',division_code='ZZ-DN')
        transfer_row=next(r for r in controller.directory()['entries'] if r['code']=='Z97')
        transfer=make_membership_dialog(window,controller,lambda v:None,transfer_row,transfer=True)
        choose(transfer,'membershipRegion','ZZ-S');choose(transfer,'membershipDivision','ZZ-DS')
        widget(transfer,'membershipDate',QDateEdit).setDate(QDate(2026,11,8));fill(transfer,'directoryReason','Учебный перевод с 08.11.2026')
        capture(transfer,'terminal-transfer.png',[('membershipDate','Новая принадлежность действует с этой даты включительно.'),('membershipAfter','Сверьте новую структуру и дату.'),('saveDirectory','Создайте новый период, сохранив прежний.')])
        if len(transfer_row['periods'])==1:
            widget(transfer,'saveDirectory',QPushButton).click();app.processEvents()
            if transfer.result()!=1:raise RuntimeError('Synthetic transfer failed')
        else:transfer.close()
        correct=make_membership_dialog(window,controller,lambda v:None,terminal())
        widget(correct,'membershipPeriod',QComboBox).setCurrentIndex(0)
        choose(correct,'membershipOrganization','region_direct');choose(correct,'membershipRegion','ZZ-N');fill(correct,'directoryReason','Исправление прежней ошибки: дивизиона не было')
        capture(correct,'terminal-correct.png',[('membershipPeriod','Выберите ошибочный ПРЕЖНИЙ период.'),('membershipAfter','Исправление сохраняет обе границы периода.'),('directoryReason','Объясните прежнюю ошибку; это не новый перевод.')]);correct.close()
        detail=make_terminal_details(window,terminal())
        capture(detail,'terminal-history.png',[('terminalDetailsText','Проверьте прежний период и переход с 08.11.2026.')]);detail.close()
        archive=make_archive_dialog(window,controller,lambda v:None,'terminal',terminal());fill(archive,'directoryReason','Учебное архивирование')
        capture(archive,'terminal-archive.png',[('directoryReason','Укажите основание.'),('saveDirectory','Запись будет архивирована, история останется.')]);widget(archive,'saveDirectory',QPushButton).click();app.processEvents()
        restore=make_archive_dialog(window,controller,lambda v:None,'terminal',terminal());fill(restore,'directoryReason','Учебное восстановление')
        capture(restore,'terminal-restore.png',[('directoryReason','Укажите причину восстановления.'),('saveDirectory','Верните запись в действующие.')]);widget(restore,'saveDirectory',QPushButton).click();app.processEvents()
        invalid=make_edit_dialog(window,controller,lambda v:None,'country');fill(invalid,'directoryCode','X');fill(invalid,'directoryName','Учебная страна ошибки формата');fill(invalid,'directoryReason','Проверка формата кода');widget(invalid,'saveDirectory',QPushButton).click()
        capture(invalid,'terminal-error.png',[('directoryCode','Ошибочный код: нужна пара латинских букв.'),('directoryError','Исправьте указанную причину отказа.')]);invalid.close()
        region=controller.directory()['regions']['ZZ-S'];dependency=make_archive_dialog(window,controller,lambda v:None,'region',region)
        fill(dependency,'directoryReason','Проверка активных зависимостей');widget(dependency,'saveDirectory',QPushButton).click()
        capture(dependency,'directory-dependency.png',[('directoryError','Активные дочерние записи блокируют архивирование.')]);dependency.close()
        from max_logistics_collector.correction_dialog import make_dialog
        row=next(r for r in controller.projection().clarification if r.record.source_message_id=='C8')
        correction=make_dialog(window,row,controller,lambda v:None)
        widget(correction,'flightNumber',QComboBox).setEditText('0711GOJMOI7');fill(correction,'decisionReason','Учебная проверка исходного рейса')
        capture(correction,'flight-correction.png',[('flightNumber','Выберите подсказку или введите полный номер.'),('decisionReason','Причину подсказки можно изменить.'),('confirmDecision','Проверьте данные перед применением.')]);correction.close()
        from max_logistics_collector.manual_author_dialog import make_author_dialog
        author=make_author_dialog(window,'',lambda name:None,suggestions=('Учебный диспетчер Север','Учебный диспетчер Юг'))
        fill(author,'manualAuthorName','Учебный диспетчер Север')
        capture(author,'author-edit.png',[('manualAuthorName','Подсказки после двух символов; свободный ввод сохранён.'),('applyManualAuthor','Выбор имени не сохраняет: нажмите «Применить».')]);author.close()
        window.tables[0].selectRow(0)
        def take_details():
            dialog=window.findChild(QWidget,'messageDetails')
            if dialog is None:raise RuntimeError('Message details did not open')
            capture(dialog,'message-details.png',[('messageAuthor','Проверьте автора и время сообщения.'),('fullText','Исходный текст сообщения.'),('decisionHistory','История ручных решений, не все исходные редакции.')]);dialog.reject()
        QTimer.singleShot(80,take_details);window.open_detail(0,0)
        from max_logistics_collector.export_parameters import make_parameters_dialog
        excel=make_parameters_dialog(window)
        capture(excel,'excel-parameters.png',[('reportPeriodEnabled','Включите только для ограничения по дате РЕЙСА.')]);excel.close()
        from datetime import datetime, date, UTC
        from threading import Event
        from max_logistics_collector.refresh_sources import SyntheticSource
        from max_logistics_collector.refresh_dialog import request_dialog
        from max_logistics_collector.refresh_state import selected_period
        from max_logistics_collector.message_refresh import RefreshResult
        refresh=request_dialog(window,(),SyntheticSource(fixture),clock=lambda:datetime(2026,11,21,10,tzinfo=UTC))
        widget(refresh,'messageDateFrom',QDateEdit).setDate(QDate(2026,11,7));widget(refresh,'messageDateTo',QDateEdit).setDate(QDate(2026,11,7))
        capture(refresh,'refresh-period.png',[('messageDateFrom','Дата отправки сообщения, по Москве.'),('startMessageRefresh','Запускайте только после проверки периода.')])
        period=selected_period(date(2026,11,7),date(2026,11,7),datetime(2026,11,21,10,tzinfo=UTC))
        refresh.begin(Event())
        value=RefreshResult('incomplete',period,(),{'no_change':15},run_id=None,messages_read=15,message_counts={'no_change':15},stop_reason='reading_not_advancing',stop_stage='reading')
        refresh.finish(value,(),None)
        capture(refresh,'refresh-partial.png',[('refreshResult','Частичный результат не подтверждает полный день.'),('refreshTechnicalToggle','Технические сведения помогают сопровождению.')]);refresh.close()
        window.close()
    provenance=dict(format=1,fixture='SYNTHETIC-CHAT-V1',method='Actual PySide6 widgets; QWidget.grab; QPainter numbered arrows. Raw captures retained in task evidence.',base_commit='1c46b7daf0ef56a5484a2e56500d803543247c29',screens=manifest)
    (output.parent/'screenshots.json').write_text(json.dumps(provenance,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print('Captured',len(manifest),'real Qt screenshots')

if __name__=='__main__':main()

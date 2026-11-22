"""Capture real Qt widgets on one isolated synthetic workspace; retain raw evidence."""
import sys
sys.dont_write_bytecode = True
from pathlib import Path
import argparse, json, hashlib, subprocess
from uuid import uuid4


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--task',type=Path,required=True)
    parser.add_argument('--only',help='Update one named screenshot while preserving the other verified captures')
    args=parser.parse_args();task=args.task
    source=Path(__file__).resolve().parents[1];sys.path.insert(0,str(source/'src'))
    from PySide6.QtCore import Qt,QPoint,QRect,QDate,QTimer,QEvent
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
        record['author'] = 'Марина Ветрова' if record['id'] in ('A1','A5','CORRECTED','C8') else 'Илья Соснов'
        if record['id']=='A1':
            record['text']='0311GOJMOI1. При проверке загрузки обнаружена повреждённая пломба.'
        if record['id']=='A5':
            record['author']='Автор неизвестен'
    workspace=task/'synthetic'/'saved'
    if not workspace.exists():workspace=prepare_workspace(task/'synthetic',config=fixture,terminal_names=dict(GOJ='Речной',MOI='Сосновый',LED='Портовый',ROV='Степной',VGD='Луговой'),decision_reasons={'flight':'Номер сверен с маршрутным листом'})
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
    def place_badge(rect, occupied, background):
        size = 19
        edges = [('left',rect.left(),rect.top(),rect.bottom()),
                 ('right',rect.right(),rect.top(),rect.bottom()),
                 ('top',rect.top(),rect.left(),rect.right()),
                 ('bottom',rect.bottom(),rect.left(),rect.right())]
        def empty(chip):
            if not background.rect().contains(chip) or any(chip.intersects(block) for block in occupied):
                return False
            color = background.pixel(chip.left(),chip.top())
            return all(background.pixel(x,y)==color
                       for y in range(chip.top(),chip.bottom()+1)
                       for x in range(chip.left(),chip.right()+1))
        for gap in range(2,35,2):
            for side, border, first, last in edges:
                for position in range(first,max(last-size+2,first+1),4):
                    mid = position+size//2
                    if side == 'left':
                        chip = QRect(border-gap-size,position,size,size)
                        start,end = QPoint(chip.right()+1,mid),QPoint(border,mid)
                    elif side == 'right':
                        chip = QRect(border+gap,position,size,size)
                        start,end = QPoint(chip.left()-1,mid),QPoint(border,mid)
                    elif side == 'top':
                        chip = QRect(position,border-gap-size,size,size)
                        start,end = QPoint(mid,chip.bottom()+1),QPoint(mid,border)
                    else:
                        chip = QRect(position,border+gap,size,size)
                        start,end = QPoint(mid,chip.top()-1),QPoint(mid,border)
                    if not empty(chip):
                        continue
                    bridge = QRect(start,end).normalized()
                    if not background.rect().contains(bridge):
                        continue
                    if any(bridge.intersects(block) and block!=rect for block in occupied):
                        continue
                    if gap > 4:
                        # A longer connector may only cross uniform background
                        # (including the white exterior border).
                        midline = bridge.adjusted(1 if bridge.width()>2 else 0,
                                                  1 if bridge.height()>2 else 0,
                                                  -1 if bridge.width()>2 else 0,
                                                  -1 if bridge.height()>2 else 0)
                        pixels = {background.pixel(x,y)
                                  for y in range(midline.top(),midline.bottom()+1)
                                  for x in range(midline.left(),midline.right()+1)}
                        if len(pixels)>2:
                            continue
                    return chip,start,end
        raise RuntimeError('No unobstructed badge position for '+str(rect))

    def capture(dialog,name,annotations,*,popup=None):
        if args.only and name!=args.only:return
        dialog.show();dialog.raise_();app.processEvents();QTest.qWait(140);app.processEvents()
        if popup is None:
            # The documented selection remains, but incidental focus and
            # default-button paint must not look like a numbered instruction.
            dialog.setFocus(Qt.FocusReason.OtherFocusReason)
        for button in dialog.findChildren(QPushButton):
            button.setAutoDefault(False)
            button.setDefault(False)
        for child in [dialog, *dialog.findChildren(QWidget)]:
            child.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, False)
            QApplication.sendEvent(child, QEvent(QEvent.Type.Leave))
        grab = dialog.grab()
        grab.setDevicePixelRatio(1)
        if not grab.save(str(raw/name)):
            raise RuntimeError('Raw PNG save failed')
        scale = grab.width()/dialog.width()
        margin = 33
        offset = QPoint(margin, margin)
        popup_rect = QRect()
        if popup is not None:
            if not popup.isVisible():
                raise RuntimeError('Expected visible completion list')
            popup_grab = popup.grab()
            popup_grab.setDevicePixelRatio(1)
            origin = dialog.mapFromGlobal(popup.mapToGlobal(QPoint()))
            popup_rect = QRect(QPoint(round(origin.x()*scale), round(origin.y()*scale)) + offset,
                               popup_grab.size())
        width = max(grab.width()+2*margin, popup_rect.right()+margin)
        height = max(grab.height()+2*margin, popup_rect.bottom()+margin)
        canvas = QPixmap(width,height)
        canvas.fill(QColor('#ffffff'))
        with QPainter(canvas) as painter:
            painter.drawPixmap(offset, grab)
            if popup is not None:
                painter.drawPixmap(popup_rect.topLeft(), popup_grab)

        def target_rect(object_name):
            if object_name == 'authorCompletionList':
                return popup_rect
            target = widget(dialog, object_name)
            if not target.isVisible():
                raise RuntimeError('Annotation target is hidden: '+object_name)
            if object_name.endswith('Table'):
                cell = target.visualItemRect(target.currentItem())
                region = QRect(0,cell.y(),target.viewport().width(),cell.height())
                region = target.viewport().rect().intersected(region)
                origin = target.viewport().mapTo(dialog,region.topLeft())
            else:
                region = target.rect()
                origin = target.mapTo(dialog,region.topLeft())
            return QRect(round(origin.x()*scale)+offset.x(), round(origin.y()*scale)+offset.y(),
                         round(region.width()*scale), round(region.height()*scale))

        rectangles = []
        for object_name,_ in annotations:
            names = object_name.split('+')
            region = target_rect(names[0])
            for other in names[1:]:
                region = region.united(target_rect(other))
            if not region.isValid() or not canvas.rect().contains(region):
                raise RuntimeError('Annotation target outside screenshot: '+object_name)
            rectangles.append(region)
        # Place numbers in empty pixels next to their targets. Expand the
        # exterior margin when needed, but never paint a badge over form content.
        original = canvas.toImage()
        occupied = list(rectangles)
        marks = []
        with QPainter(canvas) as painter:
            painter.setFont(QFont('Segoe UI', 10, QFont.Weight.Bold))
            color = QColor('#9c2435')
            for number, ((object_name, caption), rect) in enumerate(zip(annotations,rectangles,strict=True),1):
                chip, leader, end = place_badge(rect, occupied, original)
                painter.setPen(QPen(color,2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(rect.adjusted(0,0,-1,-1))
                painter.drawLine(leader,end)
                painter.fillRect(chip,color)
                painter.setPen(QColor('white'))
                painter.drawText(chip,Qt.AlignmentFlag.AlignCenter,str(number))
                occupied.append(chip)
                marks.append(dict(number=number, element=object_name, text=caption,
                                  rect=list(rect.getRect()), badge=list(chip.getRect()),
                                  line=[leader.x(),leader.y(),end.x(),end.y()]))
        if not canvas.save(str(output/name)):
            raise RuntimeError('Annotated PNG save failed')
        manifest.append(dict(file=name,sha256=hashlib.sha256((output/name).read_bytes()).hexdigest(),
                             width=canvas.width(),height=canvas.height(),
                             elements=[mark['element'] for mark in marks],annotations=marks))
        print('Captured '+name,flush=True)
    with CorrectionSession(workspace,ui_offset='+03:00') as controller:
        def manage(kind,mode,code,values=None):
            return controller.manage_directory(operation_key=str(uuid4()),entity_kind=kind,mode=mode,code=code,values=values,reason='Уточнение структуры по реестру',expected_revision=controller.directory()['revision'])
        if not any(c['ref']=='RU' for c in controller.directory()['countries']):
            manage('country','add','RU',dict(name='Россия'))
            for suffix,label in [('N','Северный округ'),('S','Южный округ')]:
                manage('region','add','ZZ-'+suffix,dict(name=''+label,country_ref='RU'))
                manage('division','add','ZZ-D'+suffix,dict(name='Северная линия' if suffix=='N' else 'Южная линия',region_code='ZZ-'+suffix))
            controller.add_terminal(operation_key=str(uuid4()),code='Z99',name='Береговой',country_ref='RU',organization_state='division',region_code='ZZ-N',division_code='ZZ-DN')
        def terminal():return next(r for r in controller.directory()['entries'] if r['code']=='Z99')
        window=make_window(controller.projection(),controller,directory=controller.directory())
        window.freshness_label.hide()
        window.show();app.processEvents()
        window.search.setText('пломба');window.tables[0].setCurrentCell(0,3)
        capture(window,'main-window.png',[('search','Введите часть текста сообщения.'),('acceptedTable','Дважды щёлкните по найденной строке или нажмите Enter.')])
        capture(window,'exclude-action.png',[('acceptedTable','Выберите сообщение.'),('excludeFlight','Откройте форму исключения из статистики.')])
        window.tabs.setCurrentIndex(1);window.search.setText('0711gojmoi7')
        window.tables[1].setCurrentCell(0,3)
        capture(window,'flight-action.png',[('clarificationTable','Выберите сообщение на вкладке «Требуют уточнения».'),('correctFlight','Нажмите «Исправить номер рейса» внизу слева.')])
        window.search.clear();window.tabs.setCurrentIndex(0);window.search.clear()
        directory=make_directory_dialog(window,controller,lambda v:None)
        capture(directory,'directory-list.png',[('directoryKind','Выберите вид справочника.'),('terminalSearch','Найдите запись по коду или названию.'),('showArchived','Включите для просмотра архивных записей.')]);directory.close()
        add=make_add_dialog(window,controller,lambda v:None)
        widget(add,'terminalCode',QComboBox).setEditText('Z98');fill(add,'terminalName','Лесная станция')
        choose(add,'terminalCountry','RU');choose(add,'terminalOrganization','division');choose(add,'terminalRegion','ZZ-N');choose(add,'terminalDivision','ZZ-DN')
        capture(add,'terminal-add.png',[('terminalCode','Заполните уникальный код.'),('terminalOrganization','Выберите подтверждённую структуру.'),('saveTerminal','Сохраните терминал и связанные черновики.')]);add.close()
        state=controller.directory();draft=dict(countries={c['ref']:c for c in state['countries']},regions=state['regions'],divisions=state['divisions'])
        for kind,name,code,parent in [('country','country-draft.png','NO',None),('region','region-draft.png','ZZ-E','RU'),('division','division-draft.png','ZZ-DE','ZZ-N')]:
            dialog=make_entity_dialog(window,kind,draft,lambda *a:None,parent_code=parent)
            fill(dialog,'entityCode',code);fill(dialog,'entityName',{'country':'Норвегия','region':'Карельский округ','division':'Приозёрная линия'}[kind])
            marks=[('entityCode','Укажите две латинские буквы.' if kind=='country' else 'Укажите уникальный код.')]
            if parent:marks.append(('entityParent','Выберите страну, к которой относится регион.' if kind=='region' else 'Выберите регион, в который входит дивизион.'))
            marks.append(('saveEntity','Это черновик до сохранения терминала.'))
            capture(dialog,name,marks);dialog.close()
        edit=make_edit_dialog(window,controller,lambda v:None,'terminal',terminal())
        fill(edit,'directoryName','Береговой грузовой');fill(edit,'directoryReason','Исправлена опечатка в названии')
        capture(edit,'terminal-edit.png',[('directoryCode','Сохранённый код не меняется.'),('directoryName','Исправьте название.'),('directoryReason','Укажите причину изменения.')]);edit.close()
        if not any(r['code']=='Z97' for r in controller.directory()['entries']):
            controller.add_terminal(operation_key=str(uuid4()),code='Z97',name='Озёрный',country_ref='RU',organization_state='division',region_code='ZZ-N',division_code='ZZ-DN')
        transfer_row=next(r for r in controller.directory()['entries'] if r['code']=='Z97')
        transfer=make_membership_dialog(window,controller,lambda v:None,transfer_row,transfer=True)
        choose(transfer,'membershipRegion','ZZ-S');choose(transfer,'membershipDivision','ZZ-DS')
        widget(transfer,'membershipDate',QDateEdit).setDate(QDate(2026,11,8));fill(transfer,'directoryReason','Новая схема обслуживания с 08.11.2026')
        capture(transfer,'terminal-transfer.png',[('membershipDate','Новая принадлежность действует с этой даты включительно.'),('membershipAfter','Сверьте новую структуру и дату.'),('saveDirectory','Создайте новый период, сохранив прежний.')])
        if len(transfer_row['periods'])==1:
            widget(transfer,'saveDirectory',QPushButton).click();app.processEvents()
            if transfer.result()!=1:raise RuntimeError('Synthetic transfer failed')
        else:transfer.close()
        if len(terminal()['periods']) == 1:
            controller.change_membership(operation_key=str(uuid4()), code='Z99', mode='transfer',
                country_ref='RU', organization_state='division', region_code='ZZ-S', division_code='ZZ-DS',
                from_date='2026-11-08', reason='Перевод обслуживания в Южный округ',
                expected_revision=controller.directory()['revision'])
        if 'ZZ-L' not in controller.directory()['regions']:
            manage('region','add','ZZ-L',dict(name='Приозёрный округ',country_ref='RU'))
        correct=make_membership_dialog(window,controller,lambda v:None,terminal())
        widget(correct,'membershipPeriod',QComboBox).setCurrentIndex(0)
        choose(correct,'membershipOrganization','region_direct');choose(correct,'membershipRegion','ZZ-L');fill(correct,'directoryReason','Прежний округ исправлен по реестру')
        capture(correct,'terminal-correct.png',[('membershipPeriod','Выберите ошибочный ПРЕЖНИЙ период.'),('membershipAfter','Исправление сохраняет обе границы периода.'),('directoryReason','Объясните прежнюю ошибку; это не новый перевод.')])
        widget(correct,'saveDirectory',QPushButton).click()
        if correct.result()!=1:raise RuntimeError('Historical correction failed')
        detail=make_terminal_details(window,terminal())
        capture(detail,'terminal-history.png',[('terminalDetailsText','Проверьте прежний период и переход с 08.11.2026.')]);detail.close()
        archive=make_archive_dialog(window,controller,lambda v:None,'terminal',terminal());fill(archive,'directoryReason','Терминал выведен из эксплуатации')
        capture(archive,'terminal-archive.png',[('directoryReason','Укажите основание.'),('saveDirectory','Запись будет архивирована, история останется.')]);widget(archive,'saveDirectory',QPushButton).click();app.processEvents()
        restore=make_archive_dialog(window,controller,lambda v:None,'terminal',terminal());fill(restore,'directoryReason','Терминал возобновил работу')
        capture(restore,'terminal-restore.png',[('directoryReason','Укажите причину восстановления.'),('saveDirectory','Верните запись в действующие.')]);widget(restore,'saveDirectory',QPushButton).click();app.processEvents()
        invalid=make_edit_dialog(window,controller,lambda v:None,'country');fill(invalid,'directoryCode','X');fill(invalid,'directoryName','Северная область');fill(invalid,'directoryReason','Проверка формата кода');widget(invalid,'saveDirectory',QPushButton).click()
        capture(invalid,'terminal-error.png',[('directoryCode','Проверьте поле «Код *».'),('directoryError','Исправьте код страны: введите две латинские буквы.')]);invalid.close()
        region=controller.directory()['regions']['ZZ-S'];dependency=make_archive_dialog(window,controller,lambda v:None,'region',region)
        fill(dependency,'directoryReason','Проверка активных зависимостей');widget(dependency,'saveDirectory',QPushButton).click()
        capture(dependency,'directory-dependency.png',[('directoryError','В предупреждении перечислены записи, которые используют регион.')]);dependency.close()
        from max_logistics_collector.correction_dialog import make_dialog
        row=next(r for r in controller.projection().clarification if r.record.source_message_id=='C8')
        correction=make_dialog(window,row,controller,lambda v:None)
        widget(correction,'flightNumber',QComboBox).setEditText('0711GOJMOI7');fill(correction,'decisionReason','Номер сверен с маршрутным листом')
        capture(correction,'flight-correction.png',[('flightNumber','Выберите подсказку или введите полный номер.'),('decisionReason','Причину подсказки можно изменить.'),('confirmDecision','Нажмите «Применить».')]);correction.close()
        from max_logistics_collector.manual_author_dialog import make_author_dialog
        author=make_author_dialog(window,'',lambda name:None,suggestions=('Марина Ветрова','Илья Соснов'))
        author.show()
        editor = widget(author,'manualAuthorName',QLineEdit)
        editor.setFocus()
        editor.setText('Вет')
        completer = editor.completer()
        completer.setCompletionPrefix(editor.text())
        completer.complete()
        app.processEvents()
        capture(author,'author-suggestions.png',[
            ('manualAuthorName','Введите часть имени или фамилии.'),
            ('authorCompletionList','Выберите подходящее имя в списке.')
        ],popup=completer.popup())
        QTest.keyClick(editor,Qt.Key.Key_Return)
        assert editor.text() == 'Марина Ветрова'
        capture(author,'author-edit.png',[
            ('manualAuthorName','Сверьте подставленное имя.'),
            ('applyManualAuthor','Нажмите «Применить».')
        ])
        author.close()
        entry = next(entry for entry in controller.projection().accepted if entry.record.source_message_id=='A1')
        controller.set_manual_author(entry,'Анна Кленова')
        window.load_projection(controller.projection())
        window.search.setText('пломба');window.tables[0].selectRow(0)
        def take_conflict():
            dialog = QApplication.activeModalWidget()
            try:
                keep = next(button for button in dialog.findChildren(QPushButton) if button.text() == 'Оставить ручное имя')
                keep.setObjectName('keepManualAuthor')
                capture(dialog,'author-conflict.png',[
                    ('messageAuthor','Сравните указанное и считанное имя.'),
                    ('cancelManualAuthor','Покажите считанное имя.'),
                    ('keepManualAuthor','Сохраните указанное вручную имя.')
                ])
            finally:
                dialog.reject()
        QTimer.singleShot(80,take_conflict);window.open_detail(0,0)
        if not any(item['file']=='author-conflict.png' for item in manifest) and args.only in (None, 'author-conflict.png'):
            raise RuntimeError('Author conflict screenshot failed')
        window.search.setText('0711gojmoi5');window.tables[0].selectRow(0)
        def take_details():
            dialog=QApplication.activeModalWidget()
            if dialog is None or dialog.objectName()!='messageDetails':
                raise RuntimeError('Message details did not open')
            try:
                capture(dialog,'message-details.png',[('messageAuthor','Сверьте автора.'),('fullText','Прочитайте текст.'),('decisionHistory','История ручных решений.')])
            finally:
                dialog.reject()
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
        refresh=request_dialog(window,(),SyntheticSource(fixture),clock=lambda:datetime(2026,11,21,10,tzinfo=UTC),on_report=lambda _:None)
        widget(refresh,'refreshSource').hide()
        widget(refresh,'refreshHistory').hide()
        widget(refresh,'messageDateFrom',QDateEdit).setDate(QDate(2026,11,7));widget(refresh,'messageDateTo',QDateEdit).setDate(QDate(2026,11,7))
        capture(refresh,'refresh-period.png',[('messageDateFrom+messageDateTo','Укажите даты отправки сообщений в полях «с» и «по».'),('startMessageRefresh','Проверьте период и нажмите «Обновить».')])
        period=selected_period(date(2026,11,7),date(2026,11,7),datetime(2026,11,21,10,tzinfo=UTC))
        for status, filename, counts, categories, reason in (
            ('success','refresh-success.png',{'no_change':7},dict(accepted=3,clarification=2,excluded=1,not_included=1),None),
            ('incomplete','refresh-partial.png',{'inserted':2,'updated':1,'no_change':2},dict(accepted=3,clarification=1,excluded=0,not_included=1),'reading_not_advancing'),
            ('error','refresh-error.png',{},None,'authorization_required'),
            ('cancelled','refresh-cancelled.png',{'no_change':3},dict(accepted=2,clarification=1,excluded=0,not_included=0),None),
        ):
            refresh.begin(Event())
            checked = ((period.requested_from,period.requested_to),) if status=='success' else ()
            value = RefreshResult(status,period,checked,counts,messages_read=sum(counts.values()),
                                  message_counts=counts,categories=categories,stop_reason=reason)
            refresh.finish(value,(),None)
            widget(refresh,'refreshHistory').hide()
            widget(refresh,'refreshResult').setMinimumHeight(330)
            marks=[('refreshResult','Прочитайте итог обновления.')]
            if status!='success':
                marks.append(('reportRefreshProblem','Сохраните ZIP для передачи в поддержку.'))
            capture(refresh,filename,marks)
        refresh.close()
        window.close()
    provenance=dict(format=1,fixture='SYNTHETIC-CHAT-V1',method='Actual PySide6 widgets; QWidget.grab; QPainter target outlines with adjacent numbered badges. Raw captures retained in task evidence.',base_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=source,text=True).strip(),capture_includes_worktree_changes=True,screens=manifest)
    (output.parent/'screenshots.json').write_text(json.dumps(provenance,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print('Captured',len(manifest),'real Qt screenshots')

if __name__=='__main__':main()

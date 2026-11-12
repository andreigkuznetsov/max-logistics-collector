"""A real PySide6 Widgets window over an explicit isolated saved-data workspace."""
from dataclasses import asdict
from datetime import datetime,timedelta,timezone
from uuid import uuid4
from urllib.parse import quote
import argparse
import json
import re
import sys

from .desktop_workspace import DesktopSession,create_copy
from .flight_candidates import parse_candidates
from .storage import MessageKey
from .storage.cases import CaseError,CaseConflict


def identity(record):
    return (record.source_system,record.identity_namespace,record.chat_id,record.source_message_id)


def message_link(key):
    return 'https://max.ru/c/'+quote(key.chat_id,safe='')+'/'+quote(key.source_message_id,safe='')


def display_time(version,offset):
    if not version.message_time_value:return ('—','—')
    value=version.message_time_value
    if version.message_time_precision=='date':return value,'—'
    if not version.message_time_zone:return value[:10],value[11:16]
    current=datetime.fromisoformat(value+version.message_time_zone).astimezone(offset)
    return current.date().isoformat(),current.strftime('%H:%M')


def make_window(session,*,display_offset='+03:00'):
    from PySide6.QtCore import Qt,QEvent
    from PySide6.QtWidgets import (QMainWindow,QWidget,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,
        QPushButton,QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView,QComboBox,QDialog)
    from .desktop_widgets import ActionFlow,ActionDialog,DetailsDialog
    if not re.fullmatch(r'[+-](?:[01][0-9]|2[0-3]):[0-5][0-9]',display_offset):
        raise CaseError('Некорректный пояс отображения.')
    sign=1 if display_offset[0]=='+' else -1
    offset=timezone(sign*timedelta(hours=int(display_offset[1:3]),minutes=int(display_offset[4:6])))
    kinds={'link':'Привязка к случаю','merge':'Объединение случаев','split':'Выделение в отдельный случай',
           'unlink':'Снятие связи со случаем','undo':'Отмена решения'}

    class Window(QMainWindow):
        def __init__(self):
            super().__init__();self.setObjectName('caseDesktop');self.setWindowTitle('MAX · Сохранённые сообщения и случаи');self.resize(1530,960)
            self.session=session;self.pending=None;self.pending_context=None;self._busy=False;self.details_windows={}
            root=QWidget();self.setCentralWidget(root);layout=QVBoxLayout(root)
            layout.setContentsMargins(24,18,24,16);layout.setSpacing(12)
            title=QLabel('Сообщения и случаи');title.setObjectName('title');layout.addWidget(title)
            note=QLabel('Рабочая копия сохранённых данных. Ручной слой случаев; автоматический подсчёт нарушений по R03 ещё не реализован.')
            note.setWordWrap(True);layout.addWidget(note)
            self.search=QLineEdit();self.search.setPlaceholderText('Поиск по тексту, автору, номеру рейса или случаю');self.search.setObjectName('search');layout.addWidget(self.search)
            flow=ActionFlow();layout.addLayout(flow)
            for attr,name,text in [('link_button','linkCase','Связать выбранные сообщения'),
                ('merge_button','mergeCases','Объединить выбранные случаи'),('reload_button','reload','Обновить'),
                ('split_button','splitCase','Выделить в отдельный случай'),('unlink_button','unlinkCase','Убрать из случая')]:
                button=QPushButton(text);button.setObjectName(name);setattr(self,attr,button);flow.addWidget(button)
            self.counts=QLabel();self.counts.setObjectName('counts');self.counts.setWordWrap(True);layout.addWidget(self.counts)
            self.table=QTableWidget(0,6);self.table.setObjectName('messages')
            self.table.setHorizontalHeaderLabels(['Дата','Время','Автор','Текст сообщения','Номер рейса / кандидат','Случай'])
            self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
            self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);self.table.setAlternatingRowColors(True)
            self.table.setWordWrap(False);self.table.verticalHeader().hide();self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
            for i,width in enumerate((100,75,155,420,180,120)):self.table.setColumnWidth(i,width)
            self.table.horizontalHeader().setSectionResizeMode(3,QHeaderView.ResizeMode.Stretch)
            layout.addWidget(self.table,1)
            historybar=QHBoxLayout();historybar.addWidget(QLabel('Решение для отмены:'))
            self.history=QComboBox();self.history.setObjectName('decisions');self.history.setMinimumWidth(0)
            self.history.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            self.history.setMinimumContentsLength(12);historybar.addWidget(self.history,1)
            self.undo_button=QPushButton('Отменить решение');self.undo_button.setObjectName('undoCase');historybar.addWidget(self.undo_button);layout.addLayout(historybar)
            self.status=QLabel();self.status.setTextFormat(Qt.TextFormat.PlainText);self.status.setWordWrap(True);self.status.setObjectName('status');layout.addWidget(self.status)
            footer=QLabel('Счётчики относятся к показанному сохранённому набору. Полный текст и история: двойной щелчок по строке или Enter.')
            footer.setWordWrap(True);footer.setObjectName('footer');layout.addWidget(footer)
            self.setStyleSheet('QMainWindow{background:#f4f7f8;color:#1a3440} QLabel#title{font-size:25px;font-weight:650} QLineEdit,QComboBox{padding:8px;border:1px solid #b8c9d1;border-radius:5px;background:white} QPushButton{padding:9px 13px;border-radius:5px;background:#1b655f;color:white} QPushButton:disabled{background:#c5d0d4;color:#53636c} QTableWidget,QTextEdit,QPlainTextEdit{background:white;border:1px solid #d6e0e5;selection-background-color:#d2e9e5;selection-color:#183a37} QHeaderView::section{background:#e6eef1;border:0;padding:8px} QLabel#footer{color:#5c707b;font-size:11px} QLabel#status{padding:8px;background:#e9f1f2}')
            self.link_button.clicked.connect(self.link_selected);self.merge_button.clicked.connect(self.merge_selected)
            self.split_button.clicked.connect(lambda:self.adjust_selected('split'));self.unlink_button.clicked.connect(lambda:self.adjust_selected('unlink'))
            self.undo_button.clicked.connect(self.undo_selected);self.reload_button.clicked.connect(self.refresh)
            self.search.textChanged.connect(self.render);self.table.itemSelectionChanged.connect(self.selection_changed)
            self.table.installEventFilter(self);self.table.viewport().installEventFilter(self)
            self.refresh()

        def eventFilter(self,obj,event):
            if obj is self.table.viewport() and event.type()==QEvent.Type.Resize:
                fixed=sum(self.table.columnWidth(c) for c in (0,1,2,4,5))
                mode=QHeaderView.ResizeMode.Interactive if event.size().width()<fixed+180 else QHeaderView.ResizeMode.Stretch
                if self.table.horizontalHeader().sectionResizeMode(3)!=mode:self.table.horizontalHeader().setSectionResizeMode(3,mode)
                if mode==QHeaderView.ResizeMode.Interactive and self.table.columnWidth(3)!=180:self.table.setColumnWidth(3,180)
            if obj is self.table.viewport() and event.type()==QEvent.Type.MouseButtonDblClick and event.button()==Qt.MouseButton.LeftButton:
                self.show_details(self.table.indexAt(event.position().toPoint()).row());return True
            if obj is self.table and event.type()==QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter):
                self.show_details();return True
            return super().eventFilter(obj,event)

        def selected_keys(self):
            return [MessageKey(*tuple(self.table.item(i.row(),0).data(Qt.ItemDataRole.UserRole))) for i in self.table.selectionModel().selectedRows()]

        def tell(self,text):self.status.setText(text)

        def refresh(self):
            try:
                self.records=self.session.messages();self.by_key={identity(r):r for r in self.records};self.snapshot=self.session.cases()
                self.relations={identity(r):self.session.store.get_reply_relation(MessageKey(*identity(r))) for r in self.records};self.incoming={}
                for record in self.records:
                    rel=self.relations[identity(record)]
                    if rel and rel.current and rel.current.state=='confirmed' and not rel.conflicted:
                        self.incoming.setdefault(identity(rel.current.source),[]).append(record)
                self.membership={identity(k):cid for cid,keys in self.snapshot['groups'].items() for k in keys}
                self.render();self.history.clear()
                byid={d['id']:d for d in self.snapshot['decisions']}
                for did in self.snapshot['undoable']:
                    d=byid[did];self.history.addItem(f"#{did} · {kinds[d['kind']]} · {d['reason']}",did)
                # A lost acknowledgement of undo must not silently target the next decision.
                if self.pending and self.pending_context and self.pending_context['kind']=='undo':
                    did=self.pending_context['data']
                    if self.history.findData(did)<0:self.history.insertItem(0,f'Проверить неподтверждённую отмену #{did}',did);self.history.setCurrentIndex(0)
                text=[]
                for d in self.snapshot['decisions']:
                    text.append(f"#{d['id']} · {d['recorded_at']} · {kinds[d['kind']]}\nПричина: {d['reason']}\nДо: {sum(map(len,d['before'].values()))} связей; после: {sum(map(len,d['after'].values()))}."+(f" Отменяет #{d['undo_of']}." if d['undo_of'] else ''))
                self.history_text='\n\n'.join(text) or 'Решений ещё нет.'
                self.split_button.setEnabled(self.session.can_adjust);self.unlink_button.setEnabled(self.session.can_adjust)
                self.link_button.setEnabled(self.session.enabled);self.merge_button.setEnabled(self.session.enabled);self.undo_button.setEnabled(self.history.count()>0)
                self.tell('Выберите сообщения. Причина запрашивается при действии. Исходные сообщения не изменяются.' if self.session.enabled else 'Сообщения доступны для просмотра. Слой случаев в этой копии не включён.')
                for key,dialog in list(self.details_windows.items()):self.update_details(dialog,MessageKey(*key))
                return True
            except Exception:
                for button in (self.split_button,self.unlink_button,self.link_button,self.merge_button,self.undo_button):button.setEnabled(False)
                self.tell('Не удалось прочитать рабочую копию. Решения заблокированы; проверьте доступ и сохранность БД.');return False

        def render(self):
            if not hasattr(self,'records'):return
            selected={identity(k) for k in self.selected_keys()} if self.table.rowCount() else set()
            query=self.search.text().casefold().strip();self.table.blockSignals(True);self.table.setSortingEnabled(False);self.table.setRowCount(0)
            for record in self.records:
                version=record.current_version;k=identity(record);cid=self.membership.get(k)
                case_name=f"Случай {self.snapshot['numbers'][cid]}" if cid else 'Не связан'
                date,time=display_time(version,offset);candidates=parse_candidates(version.text or '',None)
                flight='; '.join(dict.fromkeys(c.normalized or c.raw for c in candidates)) or '—'
                values=[date,time,version.author_name or 'Автор неизвестен',(version.text or ('[без текста]' if version.text is None else '[пустой текст]')).replace('\n',' ')[:220],flight,case_name]
                link=message_link(MessageKey(*k))
                if query and query not in '\n'.join([*values,link,version.text or '']).casefold():continue
                row=self.table.rowCount();self.table.insertRow(row)
                for col,value in enumerate(values):
                    item=QTableWidgetItem(value);item.setToolTip('Не связан; требует уточнения' if col==5 and not cid else value);self.table.setItem(row,col,item)
                self.table.item(row,0).setData(Qt.ItemDataRole.UserRole,k);self.table.item(row,0).setData(Qt.ItemDataRole.UserRole+1,link)
                if k in selected:
                    from PySide6.QtCore import QItemSelectionModel
                    self.table.selectionModel().select(self.table.model().index(row,0),QItemSelectionModel.SelectionFlag.Select|QItemSelectionModel.SelectionFlag.Rows)
            self.table.setSortingEnabled(True);self.table.blockSignals(False);self.selection_changed()

        def _count(self,keys):
            return len({self.membership[identity(k)] for k in keys if identity(k) in self.membership and self.membership[identity(k)] in self.snapshot['eligible_cases']})

        def selection_changed(self):
            if not hasattr(self,'snapshot'):return
            keys=self.selected_keys();visible=[MessageKey(*tuple(self.table.item(r,0).data(Qt.ItemDataRole.UserRole))) for r in range(self.table.rowCount())]
            self.counts.setText(f'Показано сообщений: {len(visible)} · Связанных случаев набора: {self._count(visible)} · Выбрано сообщений: {len(keys)} · Связанных случаев выбора: {self._count(keys)}')

        def card(self,key,role=''):
            record=self.by_key.get(identity(key))
            if record is None:return dict(key=identity(key),date='—',author='Автор неизвестен',text='Сообщение отсутствует в сохранённом наборе.',link=message_link(key),role=role)
            version=record.current_version;date,time=display_time(version,offset)
            return dict(key=identity(key),date=date+' '+time,author=version.author_name or 'Автор неизвестен',
                text=version.text if version.text is not None else '[Текст отсутствует]',link=message_link(key),role=role)

        def show_details(self,row=None):
            row=self.table.currentRow() if row is None else row
            if row<0 or row>=self.table.rowCount():return
            key=MessageKey(*tuple(self.table.item(row,0).data(Qt.ItemDataRole.UserRole)));k=identity(key)
            dialog=self.details_windows.get(k)
            if dialog is None:
                dialog=DetailsDialog(self);self.details_windows[k]=dialog
                dialog.destroyed.connect(lambda _=None,k=k,d=dialog:self.details_windows.pop(k,None) if self.details_windows.get(k) is d else None)
                self.update_details(dialog,key)
            dialog.show();dialog.raise_();dialog.activateWindow()

        def update_details(self,dialog,key):
            r=self.by_key[identity(key)];v=r.current_version;cid=self.membership.get(identity(key))
            state='Случай: '+(str(self.snapshot['numbers'][cid]) if cid else 'не связан; требует уточнения')
            messages=[self.card(key,'Выбранное сообщение · '+state)]
            outgoing=self.relations.get(identity(key))
            if outgoing and outgoing.current and outgoing.current.source and not outgoing.conflicted:
                messages.append(self.card(outgoing.current.source,'Сообщение, на которое дан ответ'))
            messages.extend(self.card(MessageKey(*identity(other)),'Сохранённый прямой ответ') for other in self.incoming.get(identity(key),[]))
            technical='\n'.join(['Полный ключ: '+json.dumps(asdict(key),ensure_ascii=False),'Версия сообщения: '+str(v.revision),
                'Доступность: '+v.availability,'UUID случая: '+(cid or 'нет'),self.session.verification_text(r),self.session.verification_warning,
                'Сохранённое время: '+str(v.message_time_value),'Точность: '+str(v.message_time_precision),
                'Сохранённый пояс: '+(v.message_time_zone or 'неизвестен'),'Пояс отображения: '+display_offset,
                'Показаны только сохранённые прямые связи; полнота ответов не утверждается.'])
            dialog.set_content(messages,technical,self.history_text)

        def _retry(self,kind,selected):
            context=self.pending_context
            if self.pending and context and context['kind']==kind and {identity(k) for k in selected}=={identity(k) for k in context['selected']}:
                return context

        def request_action(self,kind,data,selected,affected,description,call):
            context=dict(kind=kind,data=data,selected=list(selected),affected=list(affected),description=description,call=call)
            previous=self._retry(kind,selected)
            if previous and previous['data']==data:context=previous
            reason=json.loads(self.pending[0])[2] if previous and previous['data']==data else None
            dialog=ActionDialog(kinds[kind],context['description'],[self.card(k) for k in context['affected']],previous_reason=reason,parent=self)
            revision=self.snapshot['revision']
            result=dialog.exec();value=dialog.reason.toPlainText();dialog.deleteLater()
            if result!=QDialog.DialogCode.Accepted:return
            self._action(context,value,revision)

        def repeat_context(self,context):
            self.request_action(context['kind'],context['data'],context['selected'],context['affected'],context['description'],context['call'])

        def _action(self,context,reason,revision):
            if self._busy:return
            if not reason.strip() or len(reason)>255:self.tell('Укажите причину от 1 до 255 символов.');return
            reason=reason.strip();kind=context['kind'];signature=json.dumps([kind,context['data'],reason],sort_keys=True,ensure_ascii=False)
            if self.pending is None or self.pending[0]!=signature:self.pending=(signature,str(uuid4()))
            self.pending_context=context;self._busy=True
            try:
                result=context['call'](reason,self.pending[1],revision);self.pending=None;self.pending_context=None
                if not self.refresh():self.tell('Решение сохранено, но перечитать БД не удалось. Новые решения заблокированы.');return
                self.tell(('Связь снята. Выбранные сообщения не связаны и требуют уточнения.' if kind=='unlink' else 'Решение сохранено. Исходные сообщения и ответы не изменены.') if not result.get('no_change') else 'Эти сообщения уже связаны одним случаем. Новая запись решения не создана.')
            except Exception as error:
                # A definitive refusal needs fresh consent to the current composition.
                # Unknown results keep their exact request/key for acknowledgement retry.
                if isinstance(error,CaseConflict):self.pending=None;self.pending_context=None
                if not self.refresh():self.tell('Запись не подтверждена; перечитать БД не удалось. Новые решения заблокированы.')
                else:self.tell(str(error) if isinstance(error,CaseError) else 'Запись не подтверждена. При повторе того же действия используется прежний ключ операции.')
            finally:self._busy=False

        def link_selected(self):
            keys=sorted(self.selected_keys(),key=identity)
            if not keys:self.tell('Выберите хотя бы одно сообщение.');return
            retry=self._retry('link',keys)
            if retry:self.repeat_context(retry);return
            cids={self.membership[identity(k)] for k in keys if identity(k) in self.membership}
            if len(cids)>1:self.tell('Выбраны разные случаи. Используйте «Объединить выбранные случаи».');return
            affected={identity(k):k for k in keys}
            for cid in cids:affected.update((identity(k),k) for k in self.snapshot['groups'][cid])
            self.request_action('link',[asdict(k) for k in keys],keys,sorted(affected.values(),key=identity),
                f'Связать выбранные сообщения ({len(keys)}) одним случаем. '+('Остальной состав выбранного случая сохранится.' if cids else 'Будет создан один случай.'),
                lambda why,op,rev:self.session.store.link_case_messages(keys,reason=why,operation_key=op,expected_revision=rev))

        def merge_selected(self):
            keys=sorted(self.selected_keys(),key=identity)
            if not keys:self.tell('Выберите сообщения хотя бы из двух случаев.');return
            retry=self._retry('merge',keys)
            if retry:self.repeat_context(retry);return
            cids={self.membership.get(identity(k)) for k in keys}
            if None in cids:self.tell('Сначала свяжите сообщения без случая; затем выберите существующие случаи.');return
            if len(cids)<2:self.tell('Выберите сообщения хотя бы из двух разных случаев.');return
            affected=sorted((k for cid in cids for k in self.snapshot['groups'][cid]),key=identity)
            self.request_action('merge',sorted(cids),keys,affected,f'Объединить {len(cids)} случая. Будет затронут весь состав ({len(affected)} сообщений), включая невыбранные строки.',
                lambda why,op,rev:self.session.store.merge_cases(cids,reason=why,operation_key=op,expected_revision=rev))

        def adjust_selected(self,kind):
            keys=sorted(self.selected_keys(),key=identity)
            if not keys:self.tell('Выберите сообщения одного случая.');return
            retry=self._retry(kind,keys)
            if retry:self.repeat_context(retry);return
            cids={self.membership.get(identity(k)) for k in keys}
            if None in cids:self.tell('Выбраны несвязанные сообщения. Выберите сообщения одного случая.');return
            if len(cids)!=1:self.tell('Выбраны разные случаи. Выберите сообщения только одного случая.');return
            cid=next(iter(cids));remaining=len(self.snapshot['groups'][cid])-len(keys)
            if kind=='split' and not remaining:self.tell('Выбран весь состав. Для выделения оставьте хотя бы одно сообщение в прежнем случае.');return
            description=f"Случай {self.snapshot['numbers'][cid]}: выбрано {len(keys)} из {len(self.snapshot['groups'][cid])}; останется {remaining}.\n"
            description+=('Выбранные сообщения перейдут в новый случай.' if kind=='split' else 'Выбранные сообщения станут несвязанными и будут требовать уточнения. Новый случай не создаётся.')
            if not remaining:description+=' Пустой случай перестанет быть активным.'
            method=self.session.store.split_case_messages if kind=='split' else self.session.store.unlink_case_messages
            self.request_action(kind,[asdict(k) for k in keys],keys,keys,description,
                lambda why,op,rev:method(keys,reason=why,operation_key=op,expected_revision=rev))

        def undo_selected(self):
            did=self.history.currentData()
            if did is None:self.tell('Нет доступных решений для отмены.');return
            retry=self.pending_context
            if self.pending and retry and retry['kind']=='undo' and retry['data']==did:self.repeat_context(retry);return
            decision=next(d for d in self.snapshot['decisions'] if d['id']==did)
            ids={mid for patch in (decision['before'],decision['after']) for members in patch.values() for mid in members}
            keys=sorted((MessageKey(*identity(r)) for r in self.records if r.id in ids),key=identity)
            self.request_action('undo',did,keys,keys,f"Отменить решение #{did}: {kinds[decision['kind']]}. Будет восстановлен прежний состав для показанных сообщений ({len(keys)}).",
                lambda why,op,rev:self.session.store.undo_case_decision(did,reason=why,operation_key=op,expected_revision=rev))

        def closeEvent(self,event):
            for dialog in list(self.details_windows.values()):dialog.close()
            super().closeEvent(event)

    return Window()


def main(argv=None):
    parser=argparse.ArgumentParser(description='Просмотр рабочей копии и ручные случаи; MAX не запускается.',allow_abbrev=False)
    parser.add_argument('--workspace',required=True)
    parser.add_argument('--copy-from',help='Явно создать новую отдельную рабочую копию завершённого снимка')
    parser.add_argument('--enable-cases',action='store_true',help='Явно включить v5 после проверенного backup рабочей копии')
    parser.add_argument('--enable-case-adjustments',action='store_true',help='Явно включить v6 после проверенного backup v5 рабочей копии')
    parser.add_argument('--verification');parser.add_argument('--verification-sha256');parser.add_argument('--display-offset',default='+03:00')
    args=parser.parse_args(argv)
    try:
        from PySide6.QtWidgets import QApplication
        if args.copy_from:create_copy(args.copy_from,args.workspace)
        with DesktopSession(args.workspace,enable_cases=args.enable_cases,enable_case_adjustments=args.enable_case_adjustments,verification=args.verification,verification_sha256=args.verification_sha256) as session:
            app=QApplication.instance() or QApplication(sys.argv[:1]);window=make_window(session,display_offset=args.display_offset);window.show()
            return app.exec()
    except ImportError:
        print('Установите зависимости desktop: python -m pip install ".[desktop]"',file=sys.stderr);return 1
    except Exception:
        print('Не удалось открыть рабочую копию. Проверьте папку, доступ, версию БД и явное расширение схемы. Источник не изменяется.',file=sys.stderr);return 1


if __name__=='__main__':raise SystemExit(main())

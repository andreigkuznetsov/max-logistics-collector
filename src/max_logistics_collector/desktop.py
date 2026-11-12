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
from .storage.cases import CaseError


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
    from PySide6.QtCore import Qt,QUrl
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import (QMainWindow,QWidget,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,
        QPushButton,QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView,QSplitter,QTextEdit,QComboBox,QMessageBox,QTabWidget,QToolButton,QInputDialog,QDialog,QDialogButtonBox,QPlainTextEdit)
    if not re.fullmatch(r'[+-](?:[01][0-9]|2[0-3]):[0-5][0-9]',display_offset):raise CaseError('Некорректный пояс отображения.')
    sign=1 if display_offset[0]=='+' else -1
    offset=timezone(sign*timedelta(hours=int(display_offset[1:3]),minutes=int(display_offset[4:6])))

    class Window(QMainWindow):
        def __init__(self):
            super().__init__();self.setObjectName('caseDesktop');self.setWindowTitle('MAX · Сохранённые сообщения и случаи');self.resize(1530,960)
            self.session=session;self.pending=None;self._busy=False
            root=QWidget();self.setCentralWidget(root);layout=QVBoxLayout(root);layout.setContentsMargins(24,18,24,16);layout.setSpacing(12)
            title=QLabel('Сообщения и случаи');title.setObjectName('title');layout.addWidget(title)
            note=QLabel('Рабочая копия сохранённых данных. Ручной слой случаев; автоматический подсчёт нарушений по R03 ещё не реализован.')
            note.setWordWrap(True);layout.addWidget(note)
            self.search=QLineEdit();self.search.setPlaceholderText('Поиск по тексту, автору, номеру рейса или случаю');self.search.setObjectName('search');layout.addWidget(self.search)
            bar=QHBoxLayout();self.reason=QLineEdit();self.reason.setPlaceholderText('Причина решения — обязательна');self.reason.setMaxLength(2000);self.reason.setObjectName('reason');bar.addWidget(self.reason,1)
            self.link_button=QPushButton('Связать выбранные сообщения');self.link_button.setToolTip('Связать сообщения одним случаем или добавить к единственному выбранному случаю.');self.link_button.setObjectName('linkCase');bar.addWidget(self.link_button)
            self.merge_button=QPushButton('Объединить выбранные случаи');self.merge_button.setToolTip('Объединить весь состав случаев, сообщения которых выбраны в таблице.');self.merge_button.setObjectName('mergeCases');bar.addWidget(self.merge_button)
            self.reload_button=QPushButton('Обновить');self.reload_button.setObjectName('reload');bar.addWidget(self.reload_button);layout.addLayout(bar)
            adjustments=QHBoxLayout()
            self.split_button=QPushButton('Выделить в отдельный случай');self.split_button.setObjectName('splitCase');adjustments.addWidget(self.split_button)
            self.unlink_button=QPushButton('Убрать из случая');self.unlink_button.setObjectName('unlinkCase');adjustments.addWidget(self.unlink_button);adjustments.addStretch();layout.addLayout(adjustments)
            self.counts=QLabel();self.counts.setObjectName('counts');layout.addWidget(self.counts)
            split=QSplitter(Qt.Orientation.Vertical);layout.addWidget(split,1)
            self.table=QTableWidget(0,6);self.table.setObjectName('messages');self.table.setHorizontalHeaderLabels(['Дата','Время','Автор','Текст сообщения','Номер рейса / кандидат','Случай'])
            self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
            self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);self.table.setAlternatingRowColors(True)
            self.table.setWordWrap(False);self.table.verticalHeader().hide();self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
            for i,width in enumerate((100,75,155,420,180,120)):self.table.setColumnWidth(i,width)
            self.table.horizontalHeader().setSectionResizeMode(3,QHeaderView.ResizeMode.Stretch)
            split.addWidget(self.table)
            panel=QWidget();pl=QVBoxLayout(panel);pl.setContentsMargins(0,8,0,0)
            dl=QHBoxLayout();dl.addWidget(QLabel('Полный текст, источник и ответы'));self.open_button=QPushButton('Открыть ссылку в MAX');self.open_button.setObjectName('openMax');dl.addWidget(self.open_button);dl.addStretch();pl.addLayout(dl)
            self.detail=QTextEdit();self.detail.setReadOnly(True);self.detail.setObjectName('fullText')
            message_tab=QWidget();message_layout=QVBoxLayout(message_tab);message_layout.setContentsMargins(0,0,0,0);message_layout.addWidget(self.detail,1)
            self.technical_toggle=QToolButton();self.technical_toggle.setText('Технические сведения');self.technical_toggle.setObjectName('technicalToggle');self.technical_toggle.setCheckable(True)
            self.technical_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon);self.technical_toggle.setArrowType(Qt.ArrowType.RightArrow);message_layout.addWidget(self.technical_toggle)
            self.technical=QTextEdit();self.technical.setObjectName('technicalDetails');self.technical.setReadOnly(True);self.technical.setMaximumHeight(180);self.technical.hide();message_layout.addWidget(self.technical)
            self.technical_toggle.toggled.connect(self.technical.setVisible)
            self.technical_toggle.toggled.connect(lambda checked:self.technical_toggle.setArrowType(Qt.ArrowType.DownArrow if checked else Qt.ArrowType.RightArrow))
            self.decision_detail=QTextEdit();self.decision_detail.setReadOnly(True);self.decision_detail.setObjectName('decisionHistory')
            tabs=QTabWidget();tabs.addTab(message_tab,'Полный текст и ответы');tabs.addTab(self.decision_detail,'История решений');pl.addWidget(tabs);split.addWidget(panel);split.setSizes([570,220])
            historybar=QHBoxLayout();historybar.addWidget(QLabel('Решение для отмены:'));self.history=QComboBox();self.history.setObjectName('decisions');historybar.addWidget(self.history,1)
            self.undo_button=QPushButton('Отменить решение');self.undo_button.setObjectName('undoCase');historybar.addWidget(self.undo_button);layout.addLayout(historybar)
            self.status=QLabel();self.status.setTextFormat(Qt.TextFormat.PlainText);self.status.setWordWrap(True);self.status.setObjectName('status');layout.addWidget(self.status)
            footer=QLabel('Счётчики относятся к показанному сохранённому набору, а не к итоговой статистике чата.')
            footer.setWordWrap(True);footer.setObjectName('footer');layout.addWidget(footer)
            self.setStyleSheet('QMainWindow{background:#f4f7f8;color:#1a3440} QLabel#title{font-size:25px;font-weight:650} QLineEdit,QComboBox{padding:8px;border:1px solid #b8c9d1;border-radius:5px;background:white} QPushButton{padding:9px 13px;border-radius:5px;background:#1b655f;color:white} QPushButton:disabled{background:#c5d0d4;color:#53636c} QTableWidget,QTextEdit{background:white;border:1px solid #d6e0e5;selection-background-color:#d2e9e5;selection-color:#183a37} QHeaderView::section{background:#e6eef1;border:0;padding:8px;text-align:left} QLabel#footer{color:#5c707b;font-size:11px} QLabel#status{padding:8px;background:#e9f1f2}')
            self.link_button.clicked.connect(self.link_selected);self.merge_button.clicked.connect(self.merge_selected);self.undo_button.clicked.connect(self.undo_selected)
            self.split_button.clicked.connect(lambda:self.adjust_selected('split'));self.unlink_button.clicked.connect(lambda:self.adjust_selected('unlink'))
            self.reload_button.clicked.connect(self.refresh);self.search.textChanged.connect(self.render)
            self.table.itemSelectionChanged.connect(self.selection_changed);self.open_button.clicked.connect(self.open_link)
            self.refresh()

        def selected_keys(self):
            return [MessageKey(*tuple(self.table.item(i.row(),0).data(Qt.ItemDataRole.UserRole))) for i in self.table.selectionModel().selectedRows()]

        def tell(self,text):self.status.setText(text)

        def refresh(self):
            try:
                self.records=self.session.messages();self.by_key={identity(r):r for r in self.records};self.snapshot=self.session.cases()
                self.relations={identity(r):self.session.store.get_reply_relation(MessageKey(*identity(r))) for r in self.records}
                self.incoming={}
                for record in self.records:
                    rel=self.relations[identity(record)]
                    if rel and rel.current and rel.current.state=='confirmed' and not rel.conflicted:
                        self.incoming.setdefault(identity(rel.current.source),[]).append(record)
                self.membership={identity(k):cid for cid,keys in self.snapshot['groups'].items() for k in keys}
                self.render();self.history.clear()
                byid={d['id']:d for d in self.snapshot['decisions']}
                for did in self.snapshot['undoable']:
                    d=byid[did];kind={'link':'Привязка','merge':'Объединение','split':'Выделение','unlink':'Снятие связи'}[d['kind']]
                    self.history.addItem(f"#{did} · {kind} · {d['reason']}",did)
                history_text=[]
                for d in self.snapshot['decisions']:
                    kind={'link':'Привязка к случаю','merge':'Объединение случаев','undo':'Отмена решения','split':'Выделение в отдельный случай','unlink':'Снятие связи со случаем'}[d['kind']]
                    history_text.append(f"#{d['id']} · {d['recorded_at']} · {kind}\nПричина: {d['reason']}\nДо: {sum(map(len,d['before'].values()))} связей; после: {sum(map(len,d['after'].values()))}."+(f" Отменяет #{d['undo_of']}." if d['undo_of'] else ''))
                self.decision_detail.setPlainText('\n\n'.join(history_text) or 'Решений ещё нет.')
                self.split_button.setEnabled(self.session.can_adjust);self.unlink_button.setEnabled(self.session.can_adjust);self.link_button.setEnabled(self.session.enabled);self.merge_button.setEnabled(self.session.enabled);self.undo_button.setEnabled(self.history.count()>0)
                if not self.session.enabled:self.tell('Сообщения доступны для просмотра. Для случаев явно включите v5 через --enable-cases с проверенным backup.')
                else:self.tell('Выберите сообщения и укажите причину. Исходные сообщения не изменяются.')
                return True
            except Exception:
                self.split_button.setEnabled(False);self.unlink_button.setEnabled(False);self.link_button.setEnabled(False);self.merge_button.setEnabled(False);self.undo_button.setEnabled(False)
                self.tell('Не удалось прочитать рабочую копию. Решения заблокированы; проверьте доступ и сохранность БД.')
                return False

        def render(self):
            if not hasattr(self,'records'):return
            selected={identity(k) for k in self.selected_keys()} if self.table.rowCount() else set()
            query=self.search.text().casefold().strip();self.table.blockSignals(True);self.table.setSortingEnabled(False);self.table.setRowCount(0)
            for record in self.records:
                version=record.current_version;k=identity(record);cid=self.membership.get(k)
                case_name=f"Случай {self.snapshot['numbers'][cid]}" if cid else 'Не связан'
                date,time=display_time(version,offset)
                candidates=parse_candidates(version.text or '',None)
                flight='; '.join(dict.fromkeys(c.normalized or c.raw for c in candidates)) or '—'
                values=[date,time,version.author_name or 'Автор неизвестен',(version.text or ('[без текста]' if version.text is None else '[пустой текст]')).replace('\n',' ')[:220],flight,case_name]
                link=message_link(MessageKey(*k))
                if query and query not in '\n'.join([*values,link,version.text or '']).casefold():continue
                row=self.table.rowCount();self.table.insertRow(row)
                for col,value in enumerate(values):
                    item=QTableWidgetItem(value);item.setToolTip('Не связан; требует уточнения' if col==5 and not cid else value);self.table.setItem(row,col,item)
                self.table.item(row,0).setData(Qt.ItemDataRole.UserRole,k)
                self.table.item(row,0).setData(Qt.ItemDataRole.UserRole+1,link)
                if k in selected:
                    from PySide6.QtCore import QItemSelectionModel
                    self.table.selectionModel().select(self.table.model().index(row,0),QItemSelectionModel.SelectionFlag.Select|QItemSelectionModel.SelectionFlag.Rows)
            self.table.setSortingEnabled(True);self.table.blockSignals(False);self.selection_changed()

        def _count(self,keys):
            return len({self.membership[identity(k)] for k in keys if identity(k) in self.membership and self.membership[identity(k)] in self.snapshot['eligible_cases']})

        def selection_changed(self):
            if not hasattr(self,'snapshot'):return
            keys=self.selected_keys();visible=[MessageKey(*tuple(self.table.item(r,0).data(Qt.ItemDataRole.UserRole))) for r in range(self.table.rowCount()) if self.table.item(r,0) is not None and self.table.item(r,0).data(Qt.ItemDataRole.UserRole) is not None]
            self.counts.setText(f'Показано сообщений: {len(visible)} · Связанных случаев набора: {self._count(visible)} · Выбрано сообщений: {len(keys)} · Связанных случаев выбора: {self._count(keys)}')
            self.open_button.setEnabled(len(keys)==1)
            self.technical_toggle.setEnabled(len(keys)==1)
            if len(keys)==1:
                key=keys[0];r=self.by_key[identity(key)];v=r.current_version;cid=self.membership.get(identity(key))
                lines=[v.text if v.text is not None else '[Собственный текст отсутствует]', '', 'Автор: '+(v.author_name or 'неизвестен'),message_link(key),
                    'Случай: '+(str(self.snapshot['numbers'][cid]) if cid else 'не связан; требует уточнения'),'','Связи ответов (сохранённые прямые рёбра):']
                self.technical.setPlainText('\n'.join(['Полный ключ: '+json.dumps(asdict(key),ensure_ascii=False),'Версия сообщения: '+str(v.revision),
                    'Доступность: '+v.availability,'UUID случая: '+(cid or 'нет'),self.session.verification_text(r),self.session.verification_warning,
                    'Сохранённое время: '+str(v.message_time_value),'Точность: '+str(v.message_time_precision),
                    'Сохранённый пояс: '+(v.message_time_zone or 'неизвестен'),'Пояс отображения: '+display_offset]))
                outgoing=self.relations.get(identity(key))
                if outgoing and outgoing.current and outgoing.current.source and not outgoing.conflicted:lines.append('Это ответ на: '+message_link(outgoing.current.source))
                incoming=[]
                # Existing direct graph, never a guessed relation from text/flight.
                for other in self.incoming.get(identity(key),[]):
                    ok=MessageKey(*identity(other));incoming.append(message_link(ok)+'\n'+(other.current_version.text or '[без текста]'))
                lines.extend(incoming or ['Подтверждённых входящих связей в сохранённом наборе нет; полнота ответов не утверждается.'])
                self.detail.setPlainText('\n'.join(lines))
            else:
                self.detail.setPlainText('Выберите одну строку для полного текста и ответов. Для общего случая можно выбрать несколько строк (Ctrl/Shift).')
                self.technical.clear()

        def open_link(self):
            keys=self.selected_keys()
            if len(keys)==1:QDesktopServices.openUrl(QUrl(message_link(keys[0])))

        def _action(self,kind,data,call,*,reason=None):
            if self._busy:return
            reason=(self.reason.text() if reason is None else reason).strip()
            if not reason:self.tell('Укажите причину решения.');return
            signature=json.dumps([kind,data,reason],sort_keys=True,ensure_ascii=False)
            if self.pending is None or self.pending[0]!=signature:self.pending=(signature,str(uuid4()))
            self._busy=True
            try:
                result=call(reason,self.pending[1],self.snapshot['revision']);self.pending=None
                if not self.refresh():
                    self.tell('Решение сохранено, но перечитать БД не удалось. Новые решения заблокированы.');return
                self.tell(('Связь снята. Выбранные сообщения не связаны и требуют уточнения.' if kind=='unlink' else 'Решение сохранено. Исходные сообщения и ответы не изменены.') if not result.get('no_change') else 'Эти сообщения уже связаны одним случаем. Новая запись решения не создана.')
            except Exception as error:
                read_ok=self.refresh()
                if not read_ok:self.tell('Запись не подтверждена; перечитать БД не удалось. Новые решения заблокированы.')
                else:self.tell(str(error) if isinstance(error,CaseError) else 'Запись не подтверждена. Состав перечитан; при повторе того же действия используется прежний ключ операции.')
            finally:self._busy=False

        def link_selected(self):
            keys=self.selected_keys()
            if not keys:self.tell('Выберите хотя бы одно сообщение.');return
            self._action('link',[asdict(k) for k in sorted(keys,key=identity)],lambda reason,op,rev:self.session.store.link_case_messages(keys,reason=reason,operation_key=op,expected_revision=rev))

        def merge_selected(self):
            keys=self.selected_keys()
            if not keys:self.tell('Выберите сообщения хотя бы из двух случаев.');return
            cids={self.membership.get(identity(k)) for k in keys}
            if None in cids:self.tell('Сначала свяжите сообщения без случая; затем выберите существующие случаи.');return
            if len(cids)<2:self.tell('Выберите сообщения хотя бы из двух разных случаев.');return
            if not self.reason.text().strip():self.tell('Укажите причину объединения.');return
            total=sum(len(self.snapshot['groups'][c]) for c in cids)
            if QMessageBox.question(self,'Объединить случаи?',f'Будут объединены {len(cids)} случая, все их сообщения ({total}) сохранятся. Продолжить?')!=QMessageBox.StandardButton.Yes:return
            self._action('merge',sorted(cids),lambda reason,op,rev:self.session.store.merge_cases(cids,reason=reason,operation_key=op,expected_revision=rev))

        def adjust_selected(self,kind):
            keys=sorted(self.selected_keys(),key=identity)
            if not keys:self.tell('Выберите сообщения одного случая.');return
            data=[asdict(k) for k in keys]
            previous=json.loads(self.pending[0]) if self.pending else None
            retry=previous is not None and previous[:2]==[kind,data]
            initial=previous[2] if retry else ''
            cids={self.membership.get(identity(k)) for k in keys}
            if not retry:
                if None in cids:self.tell('Выбраны несвязанные сообщения. Выберите сообщения одного случая.');return
                if len(cids)!=1:self.tell('Выбраны разные случаи. Выберите сообщения только одного случая.');return
            cid=next(iter(cids)) if len(cids)==1 and None not in cids else None
            remaining=len(self.snapshot['groups'][cid])-len(keys) if cid else 0
            if not retry and kind=='split' and not remaining:
                self.tell('Выбран весь состав. Для выделения оставьте хотя бы одно сообщение в прежнем случае.');return
            title='Выделить в отдельный случай' if kind=='split' else 'Убрать из случая'
            dialog=QDialog(self);dialog.setObjectName('caseAdjustment');dialog.setWindowTitle(title);dialog.resize(680,480)
            layout=QVBoxLayout(dialog)
            outcome=('Выбранные сообщения перейдут в новый случай.' if kind=='split' else
                'Выбранные сообщения станут несвязанными и будут требовать уточнения. Новый случай не создаётся.')
            summary=QLabel(f"Случай {self.snapshot['numbers'].get(cid,'—')}: выбрано {len(keys)} из {len(self.snapshot['groups'].get(cid,[]))}; останется {remaining}.\n"+outcome+
                (' Пустой случай перестанет быть активным.' if not remaining else ''))
            if retry:summary.setText(f'Повтор команды для {len(keys)} выбранных сообщений.\nС прежней причиной будет проверено прежнее решение без повторного изменения состава. Новая причина означает новую команду с повторной проверкой состава.')
            summary.setObjectName('affectedSummary');summary.setWordWrap(True);layout.addWidget(summary)
            preview=QTextEdit();preview.setReadOnly(True);preview.setObjectName('affectedMessages');parts=[]
            for key in keys:
                version=self.by_key[identity(key)].current_version;date,time=display_time(version,offset)
                parts.append(date+' '+time+' · '+(version.author_name or 'Автор неизвестен')+'\n'+
                    (version.text or '[без текста]')[:220]+'\n'+message_link(key))
            preview.setPlainText('\n\n'.join(parts));layout.addWidget(preview,1)
            layout.addWidget(QLabel('Причина (обязательна):'))
            reason=QPlainTextEdit(initial);reason.setObjectName('adjustmentReason');reason.setMaximumHeight(95);layout.addWidget(reason)
            buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
            buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Применить');buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('Отмена')
            buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
            if dialog.exec()!=QDialog.DialogCode.Accepted:return
            action=self.session.store.split_case_messages if kind=='split' else self.session.store.unlink_case_messages
            self._action(kind,data,lambda why,op,rev:action(keys,reason=why,operation_key=op,expected_revision=rev),reason=reason.toPlainText())

        def undo_selected(self):
            did=self.history.currentData()
            if did is None:self.tell('Нет доступных решений для отмены.');return
            previous=json.loads(self.pending[0]) if self.pending else None
            initial=previous[2] if previous and previous[:2]==['undo',did] else ''
            reason,accepted=QInputDialog.getMultiLineText(self,'Отменить решение','Причина отмены (обязательна):',initial)
            if not accepted:return
            if not reason.strip():self.tell('Укажите причину отмены.');return
            self._action('undo',did,lambda reason,op,rev:self.session.store.undo_case_decision(did,reason=reason,operation_key=op,expected_revision=rev),reason=reason)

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

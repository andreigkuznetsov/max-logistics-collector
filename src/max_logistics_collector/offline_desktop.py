"""Saved-message view with optional explicit flight decision controller."""
import argparse
from html import escape
import sys
from .offline_snapshot import read_saved


def make_window(projection, controller=None, *, directory=None, snapshot_loader=None, ui_offset=None, export_directory=None):
    from PySide6.QtCore import Qt, QUrl, QTimer, QEvent
    from PySide6.QtGui import QDesktopServices, QShortcut, QKeySequence
    from PySide6.QtWidgets import (QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
        QLabel, QLineEdit, QTabWidget, QTableWidget, QTableWidgetItem, QHeaderView,
        QAbstractItemView, QDialog, QTextEdit, QPushButton, QDialogButtonBox)

    class FlightTable(QTableWidget):
        def __init__(self, columns):
            self._fitting_text = False
            self._manual_text_width = False
            self._table_width = None
            super().__init__(0, columns)
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
            self.horizontalHeader().sectionResized.connect(self.column_resized)

        def fill_text_space(self):
            if self._fitting_text or self.columnCount() < 5:
                return
            self._fitting_text = True
            try:
                other_width = sum(self.columnWidth(c) for c in range(self.columnCount()) if c != 3)
                self.setColumnWidth(3, max(260, self.viewport().width() - other_width))
            finally:
                self._fitting_text = False

        def column_resized(self, column, old, new):
            if self._fitting_text:
                return
            self._manual_text_width = column == 3
            if not self._manual_text_width:
                self.fill_text_space()

        def viewportEvent(self, event):
            result = super().viewportEvent(event)
            if event.type() == QEvent.Type.Resize:
                # Scrollbars resize the viewport while the table itself stays
                # the same width. Preserve a manual drag through that change.
                if self.width() != self._table_width:
                    self._table_width = self.width()
                    self._manual_text_width = False
                if not self._manual_text_width:
                    self.fill_text_space()
            return result

    class Window(QMainWindow):
        def __init__(self):
            super().__init__()
            self.setObjectName('offlineFlights')
            self.setWindowTitle('MAX · Сохранённые сообщения с рейсом')
            self.resize(1280, 820)
            root = QWidget()
            self.setCentralWidget(root)
            layout = QVBoxLayout(root)
            layout.setContentsMargins(20, 18, 20, 16)
            title = QLabel('Сообщения с рейсом')
            title.setObjectName('title')
            heading = QHBoxLayout()
            heading.addWidget(title); heading.addStretch()
            self.catalog_button=QPushButton('Справочник терминалов')
            self.catalog_button.setObjectName('openTerminalDirectory')
            heading.addWidget(self.catalog_button)
            self.export_button=QPushButton('Выгрузить Excel');self.export_button.setObjectName('exportExcel')
            self.export_button.setToolTip('Период по дате рейса или весь сохранённый набор; поиск и вкладка не ограничивают выгрузку')
            loader=controller.saved_snapshot if controller else snapshot_loader
            self.export_button.setVisible(loader is not None)
            from .excel_dialog import export_current
            self.export_button.clicked.connect(lambda:export_current(self,loader,ui_offset=controller.ui_offset if controller else ui_offset,directory=controller.workspace if controller else export_directory))
            heading.addWidget(self.export_button);layout.addLayout(heading)
            self.directory_snapshot=directory or (controller.directory() if controller else dict(entries=(),countries=(),regions={},divisions={},operations=()))
            self.catalog_button.clicked.connect(self.open_catalog)
            from PySide6.QtCore import QDate
            from PySide6.QtWidgets import QCheckBox,QDateEdit
            period_line=QHBoxLayout()
            self.period_enabled=QCheckBox('Период по дате рейса');self.period_enabled.setObjectName('reportPeriodEnabled')
            self.period_from=QDateEdit(QDate.currentDate().addDays(-3));self.period_from.setObjectName('reportFrom')
            self.period_to=QDateEdit(QDate.currentDate());self.period_to.setObjectName('reportTo')
            period_line.addWidget(self.period_enabled);period_line.addWidget(QLabel('с'))
            period_line.addWidget(self.period_from);period_line.addWidget(QLabel('по'));period_line.addWidget(self.period_to);period_line.addStretch()
            for editor in (self.period_from,self.period_to):
                editor.setCalendarPopup(True);editor.setDisplayFormat('dd.MM.yyyy');editor.setEnabled(False)
            layout.addLayout(period_line)
            self.period_scope=QLabel();self.period_scope.setObjectName('reportPeriodScope');self.period_scope.setWordWrap(True)
            layout.addWidget(self.period_scope)
            self.period_enabled.toggled.connect(self.update_report_scope)
            self.period_from.dateChanged.connect(self.update_report_scope);self.period_to.dateChanged.connect(self.update_report_scope)
            self.period_enabled.setChecked(True)
            self.update_report_scope()
            self.summary = QLabel(f'Сохранённый набор: {len(projection.accepted) + len(projection.clarification) + len(projection.excluded) + projection.not_included} · '
                f'Принятые: {len(projection.accepted)} · Требуют уточнения: {len(projection.clarification)} · Исключённые вручную: {len(projection.excluded)} · Не включены автоматически: {projection.not_included} · '
                f'Историческая структура подтверждена: {sum(r.organization_confirmed for r in projection.accepted)} из {len(projection.accepted)} принятых')
            self.summary.setWordWrap(True)
            layout.addWidget(self.summary)
            self.search = QLineEdit()
            self.search.setObjectName('search')
            self.search.setPlaceholderText('Поиск по текущей вкладке: текст, автор, номер рейса или ссылка')
            self.search.setClearButtonEnabled(True)
            layout.addWidget(self.search)
            self.tabs = QTabWidget()
            self.tabs.setObjectName('flightTabs')
            layout.addWidget(self.tabs, 1)
            self.tables = []
            self.rows = (projection.accepted, projection.clarification, projection.excluded)
            self.queries = ['', '', '']
            self.active_tab = 0
            for index, (name, rows) in enumerate(zip(('Принятые', 'Требуют уточнения', 'Исключённые вручную'), self.rows)):
                table = FlightTable(5 + bool(index))
                table.setObjectName(('acceptedTable', 'clarificationTable', 'excludedTable')[index])
                headers = ['Дата сообщения', 'Время', 'Автор', 'Текст сообщения', 'Номер рейса']
                if index:
                    headers.append('Причина уточнения' if index==1 else 'Причина исключения')
                table.setHorizontalHeaderLabels(headers)
                table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
                table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
                table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
                table.setWordWrap(False)
                table.setAlternatingRowColors(True)
                table.verticalHeader().hide()
                table.verticalHeader().setDefaultSectionSize(32)
                header = table.horizontalHeader()
                header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
                for col, width in enumerate((135, 70, 155, 360, 190, 290)[:5+bool(index)]):
                    table.setColumnWidth(col, width)
                table.cellDoubleClicked.connect(lambda row, col, i=index: self.open_detail(i, row))
                for key in ('Return', 'Enter'):
                    shortcut = QShortcut(QKeySequence(key), table)
                    shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
                    shortcut.activated.connect(lambda i=index: self.open_detail(i, self.tables[i].currentRow()))
                self.tables.append(table)
                self.tabs.addTab(table, f'{name} ({len(rows)})')
            self.correct_button = self.undo_button = self.exclude_button = self.undo_exclusion_button = self.add_terminal_button = None
            if controller is not None:
                actions = QHBoxLayout()
                self.correct_button = QPushButton('Исправить номер рейса')
                self.correct_button.setObjectName('correctFlight')
                self.undo_button = QPushButton('Отменить исправление')
                self.undo_button.setObjectName('undoFlight')
                self.correct_button.clicked.connect(lambda: self.open_decision(False))
                self.undo_button.clicked.connect(lambda: self.open_decision(True))
                self.exclude_button = QPushButton('Не является номером рейса')
                self.exclude_button.setObjectName('excludeFlight')
                self.undo_exclusion_button = QPushButton('Отменить исключение')
                self.undo_exclusion_button.setObjectName('undoExclusion')
                self.exclude_button.clicked.connect(lambda: self.open_exclusion(False))
                self.undo_exclusion_button.clicked.connect(lambda: self.open_exclusion(True))
                self.add_terminal_button=QPushButton('Добавить терминал')
                self.add_terminal_button.setObjectName('addUnknownTerminal')
                self.add_terminal_button.clicked.connect(self.add_unknown_terminal)
                actions.addWidget(self.add_terminal_button)
                actions.addWidget(self.correct_button); actions.addWidget(self.exclude_button)
                actions.addWidget(self.undo_button); actions.addWidget(self.undo_exclusion_button); actions.addStretch()
                layout.addLayout(actions)
                for table in self.tables:
                    table.itemSelectionChanged.connect(self.update_actions)
            self.visible_count = QLabel()
            layout.addWidget(self.visible_count)
            footer = QLabel(('Ручные решения сохраняются в копии. ' if controller else 'Только чтение копии. ') +
                'Счётчики не доказывают полноту чата. Enter или двойной щелчок — подробности.')
            footer.setWordWrap(True)
            footer.setObjectName('footer')
            layout.addWidget(footer)
            self.search.textChanged.connect(self.search_changed)
            self.tabs.currentChanged.connect(self.tab_changed)
            self.setStyleSheet('QMainWindow{background:#f4f7f8;color:#183541} QLabel#title{font-size:25px;font-weight:600} '
                'QLineEdit{padding:8px;background:white;border:1px solid #b6c8ce;border-radius:5px} '
                'QTableWidget,QTextEdit{background:white;border:1px solid #d6e0e5;selection-background-color:#d2e9e5;selection-color:#183a37} '
                'QHeaderView::section{background:#e6eef1;border:0;padding:8px} '
                'QTabBar::tab{padding:10px 20px} QTabBar::tab:selected{background:#d2e9e5} '
                'QLabel#footer{color:#526a76} QPushButton{padding:8px 12px}')
            for index in range(3):
                self.render(index)
            self.update_visible()

        def update_report_scope(self,*args):
            enabled=self.period_enabled.isChecked()
            self.period_from.setEnabled(enabled);self.period_to.setEnabled(enabled)
            span=('с '+self.period_from.date().toString('dd.MM.yyyy')+' по '+self.period_to.date().toString('dd.MM.yyyy')+' включительно') if enabled else 'весь сохранённый набор'
            self.period_scope.setText('Excel · Дата рейса: '+span+'. Принятые и сводка — по этому периоду; уточнения и ручные исключения — весь набор. Поиск и вкладка не влияют.')

        def report_period(self):
            from .offline_excel import checked_period
            return checked_period((self.period_from.date().toPython(),self.period_to.date().toPython())) if self.period_enabled.isChecked() else None

        def search_changed(self, text):
            self.queries[self.active_tab] = text
            self.render(self.active_tab)
            self.update_visible()

        def tab_changed(self, index):
            self.active_tab = index
            self.search.blockSignals(True)
            self.search.setText(self.queries[index])
            self.search.blockSignals(False)
            self.update_visible()

        def update_visible(self):
            index = self.tabs.currentIndex()
            self.visible_count.setText(f'Показано на вкладке: {self.tables[index].rowCount()} из {len(self.rows[index])}')
            self.update_actions()

        def render(self, index):
            table = self.tables[index]
            selected = table.item(table.currentRow(), 0)
            key = selected.data(Qt.ItemDataRole.UserRole).key if selected else None
            sort_col = table.horizontalHeader().sortIndicatorSection()
            sort_order = table.horizontalHeader().sortIndicatorOrder()
            table.setSortingEnabled(False)
            table.setRowCount(0)
            query = self.queries[index].strip().casefold()
            for entry in self.rows[index]:
                version = entry.record.current_version
                values = [entry.message_date, entry.message_time, version.author_name or 'Автор неизвестен',
                          (version.text or '').replace('\n', ' ')[:220], entry.number_text]
                if index:
                    values.append(entry.reason_text if index==1 else entry.exclusion_reason)
                full = '\n'.join([*values, version.text or '', entry.link]).casefold()
                if query and query not in full:
                    continue
                row = table.rowCount()
                table.insertRow(row)
                for col, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    item.setToolTip('<qt>' + escape(value).replace('\n', '<br>') + '</qt>')
                    if col == 0:
                        item.setData(Qt.ItemDataRole.UserRole, entry)
                    table.setItem(row, col, item)
            table.setSortingEnabled(True)
            table.sortItems(sort_col, sort_order)
            if key is not None:
                for row in range(table.rowCount()):
                    if table.item(row, 0).data(Qt.ItemDataRole.UserRole).key == key:
                        table.selectRow(row)
                        break

        def selected_entry(self):
            table = self.tables[self.tabs.currentIndex()]
            item = table.item(table.currentRow(), 0)
            return item.data(Qt.ItemDataRole.UserRole) if item else None

        def update_actions(self):
            if self.correct_button is None:
                return
            entry = self.selected_entry()
            self.correct_button.setEnabled(entry is not None and self.tabs.currentIndex()==1)
            self.undo_button.setEnabled(entry is not None and entry.correction is not None)
            self.exclude_button.setEnabled(entry is not None and self.tabs.currentIndex()==1 and controller.can_exclude)
            self.undo_exclusion_button.setEnabled(entry is not None and entry.exclusion is not None)
            self.correct_button.setVisible(self.tabs.currentIndex()==1)
            self.exclude_button.setVisible(self.tabs.currentIndex()==1 and controller.can_exclude)
            self.undo_button.setVisible(self.tabs.currentIndex()==0 or bool(entry and entry.correction))
            self.undo_exclusion_button.setVisible(self.tabs.currentIndex()==2 or bool(entry and entry.exclusion))
            from .terminal_desktop import unknown_codes
            can_add=bool(entry and self.tabs.currentIndex()==1 and controller.can_add_terminal and
                unknown_codes(entry,{r['code'] for r in self.directory_snapshot['entries']}))
            self.add_terminal_button.setVisible(can_add);self.add_terminal_button.setEnabled(can_add)

        def open_catalog(self):
            from .terminal_desktop import make_directory_dialog
            make_directory_dialog(self,controller,self.load_projection,directory=self.directory_snapshot).exec()

        def add_unknown_terminal(self):
            from .terminal_desktop import unknown_codes,make_add_dialog
            entry=self.selected_entry()
            if entry is None or self.tabs.currentIndex()!=1 or not controller.can_add_terminal:return
            codes=unknown_codes(entry,{r['code'] for r in self.directory_snapshot['entries']})
            if codes:make_add_dialog(self,controller,self.load_projection,codes=codes,source_entry=entry).exec()

        def load_projection(self, value, *, directory=None):
            if directory is not None:self.directory_snapshot=directory
            elif controller:self.directory_snapshot=controller.directory()
            self.rows = (value.accepted, value.clarification, value.excluded)
            for index, name in enumerate(('Принятые', 'Требуют уточнения', 'Исключённые вручную')):
                self.tabs.setTabText(index, f'{name} ({len(self.rows[index])})')
                self.render(index)
            self.summary.setText(f'Сохранённый набор: {len(value.accepted)+len(value.clarification)+len(value.excluded)+value.not_included} · '
                f'Принятые: {len(value.accepted)} · Требуют уточнения: {len(value.clarification)} · Исключённые вручную: {len(value.excluded)} · Не включены автоматически: {value.not_included} · '
                f'Историческая структура подтверждена: {sum(r.organization_confirmed for r in value.accepted)} из {len(value.accepted)} принятых')
            self.update_visible()

        def open_decision(self, undo):
            entry = self.selected_entry()
            if entry is None or (undo and not entry.correction) or (not undo and self.tabs.currentIndex()!=1):
                return
            from .correction_dialog import make_dialog
            dialog = make_dialog(self, entry, controller, self.load_projection, undo=undo)
            dialog.exec()

        def open_exclusion(self, undo):
            entry = self.selected_entry()
            if entry is None or (undo and not entry.exclusion) or (not undo and
                    (self.tabs.currentIndex()!=1 or not controller.can_exclude)):
                return
            from .correction_dialog import make_dialog
            make_dialog(self, entry, controller, self.load_projection, undo=undo, exclude=True).exec()

        def open_detail(self, index, row):
            table = self.tables[index]
            if row < 0 or row >= table.rowCount():
                return
            entry = table.item(row, 0).data(Qt.ItemDataRole.UserRole)
            version = entry.record.current_version
            dialog = QDialog(self)
            dialog.setObjectName('messageDetails')
            dialog.setWindowTitle('Полный текст и источник')
            dialog.resize(800, 600)
            layout = QVBoxLayout(dialog)
            label = QLabel(f'Дата сообщения: {entry.message_date} · {entry.message_time}')
            label.setObjectName('messageTimestamp')
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            layout.addWidget(label)
            author = QLabel('Автор: ' + (version.author_name or 'не установлен'))
            author.setObjectName('messageAuthor')
            author.setTextFormat(Qt.TextFormat.PlainText)
            author.setWordWrap(True)
            layout.addWidget(author)
            flight = 'Дата рейса: ' + (entry.flight_date.isoformat() if entry.flight_date else 'не подтверждена')
            description = ('Причина уточнения: '+entry.reason_text if entry.reasons else
                'Исключено вручную: '+entry.exclusion_reason if entry.exclusion else
                'Строгий номер проверен по сохранённой дате и справочнику')
            status = QLabel(flight + '\n' + description + ('\n'+entry.organization_note if entry.organization_note else ''))
            status.setObjectName('flightStatus')
            status.setTextFormat(Qt.TextFormat.PlainText)
            status.setWordWrap(True)
            layout.addWidget(status)
            text = QTextEdit()
            text.setObjectName('fullText')
            text.setReadOnly(True)
            text.setPlainText(version.text or '')
            layout.addWidget(text, 1)
            from .correction_dialog import history_text
            history = QTextEdit(); history.setObjectName('decisionHistory'); history.setReadOnly(True)
            history.setPlainText(history_text(entry)); history.setMaximumHeight(165)
            layout.addWidget(history)
            link = QLineEdit(entry.link)
            link.setObjectName('sourceLink')
            link.setReadOnly(True)
            layout.addWidget(link)
            buttons = QHBoxLayout()
            open_button = QPushButton('Открыть в MAX')
            open_button.setObjectName('openMax')
            open_button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(entry.link)))
            copy_button = QPushButton('Копировать ссылку')
            copy_button.setObjectName('copyLink')
            copied = QLabel('')
            copied.setObjectName('copyStatus')
            timer = QTimer(dialog)
            timer.setSingleShot(True)
            timer.timeout.connect(copied.clear)
            def copy():
                from PySide6.QtWidgets import QApplication
                QApplication.clipboard().setText(entry.link)
                copied.setText('Ссылка скопирована')
                timer.start(2200)
            copy_button.clicked.connect(copy)
            buttons.addWidget(open_button)
            buttons.addWidget(copy_button)
            buttons.addWidget(copied)
            buttons.addStretch()
            layout.addLayout(buttons)
            close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
            close.button(QDialogButtonBox.StandardButton.Close).setText('Закрыть')
            close.rejected.connect(dialog.reject)
            layout.addWidget(close)
            dialog.exec()

    return Window()


def main(argv=None):
    parser = argparse.ArgumentParser(description='Офлайн-просмотр сохранённых сообщений с рейсом. MAX не запускается.', allow_abbrev=False)
    parser.add_argument('--workspace', required=True, help='Отдельная зарегистрированная демонстрационная копия')
    parser.add_argument('--ui-offset', help='Явно подтверждённое смещение UI, например +03:00; без него неизвестный пояс не подтверждается')
    parser.add_argument('--edit-flights', action='store_true', help='Явно включить исправления в заранее подготовленной копии v7/v8/v9/v10')
    args = parser.parse_args(argv)
    controller = None
    try:
        from PySide6.QtWidgets import QApplication
        from .flight_corrections import CorrectionSession, project_snapshot
        if args.edit_flights:
            controller = CorrectionSession(args.workspace, ui_offset=args.ui_offset)
            projection = controller.projection()
        else:
            saved = read_saved(args.workspace)
            projection = project_snapshot(saved,ui_offset=args.ui_offset)
        app = QApplication.instance() or QApplication(sys.argv[:1])
        window = make_window(projection, controller, directory=saved.directory if controller is None else None,
            snapshot_loader=(lambda:read_saved(args.workspace)) if controller is None else None,ui_offset=args.ui_offset,export_directory=args.workspace)
        window.show()
        return app.exec()
    except ImportError:
        print('Установите desktop extra: python -m pip install ".[desktop]"', file=sys.stderr)
        return 1
    except Exception:
        print('Не удалось прочитать демонстрационную копию. Проверьте регистрацию, доступ и целостность сохранённых данных. Источник не изменяется.', file=sys.stderr)
        return 1
    finally:
        if controller is not None:
            controller.close()


if __name__ == '__main__':
    raise SystemExit(main())

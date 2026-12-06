"""Saved-message view with optional explicit flight decision controller."""
import argparse
from html import escape
import sys
from .offline_snapshot import read_saved
from .desktop_style import CONTROL_STYLE


def make_window(projection, controller=None, *, directory=None, snapshot_loader=None, ui_offset=None, export_directory=None, refresh_source=None, support_identity=None, help_transform=None,
                synthetic_refresh_only=False):
    if synthetic_refresh_only and refresh_source is not None:
        from .refresh_sources import SyntheticSource
        if not isinstance(refresh_source, SyntheticSource):
            raise ValueError('Живой MAX запрещён в офлайн-демо.')
    from .application_ui import configure_application,about_button,header_actions
    configure_application()
    from PySide6.QtCore import Qt, QUrl, QTimer, QEvent
    from PySide6.QtGui import QDesktopServices, QShortcut, QKeySequence
    from PySide6.QtWidgets import (QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
        QLabel, QLineEdit, QTabWidget, QTableWidget, QTableWidgetItem, QHeaderView,
        QAbstractItemView, QDialog, QTextEdit, QPushButton, QDialogButtonBox)

    class MessageClockItem(QTableWidgetItem):
        def __init__(self, text, sort_key):
            super().__init__(text)
            self.sort_key = sort_key

        def __lt__(self, other):
            return self.sort_key < other.sort_key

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
            self.refresh_busy=False
            self._refresh_close_failed=False
            self.login_busy=False
            self._reopened_controller=None
            self._help_dialog=None
            self.last_refresh_result=None
            self.refresh_source=refresh_source
            self.refresh_configuration_error='Источник обновления не настроен. Excel работает по сохранённым данным.'
            if self.refresh_source is None and controller is not None and not synthetic_refresh_only:
                from .refresh_sources import load_source
                try:self.refresh_source=load_source(controller.workspace)
                except Exception:pass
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
            self.export_button=QPushButton('Выгрузить Excel');self.export_button.setObjectName('exportExcel')
            self.refresh_button=QPushButton('Обновить сообщения');self.refresh_button.setObjectName('refreshMessages')
            self.refresh_button.setEnabled(controller is not None or snapshot_loader is not None)
            self.refresh_button.setToolTip(self.refresh_source.label if self.refresh_source else self.refresh_configuration_error)
            self.refresh_button.clicked.connect(self.open_refresh)
            self.export_button.setToolTip('Период по дате рейса или весь сохранённый набор; поиск и вкладка не ограничивают выгрузку')
            loader=controller.saved_snapshot if controller else snapshot_loader
            self.export_button.setVisible(loader is not None)
            from .excel_dialog import export_current
            def export():
                if self.refresh_busy or self._storage_unavailable():
                    return
                export_current(self,controller.saved_snapshot if controller else snapshot_loader,
                               ui_offset=controller.ui_offset if controller else ui_offset,
                               directory=controller.workspace if controller else export_directory)
            self.export_button.clicked.connect(export)
            self.about_button=about_button(self,open_login=self.open_login if controller and not synthetic_refresh_only else None,can_login=self.can_login,open_backups=self.open_backups if controller else None,
                open_support=self.export_support if controller else None,can_backups=self.can_backups,identity=support_identity)
            self.help_button=QPushButton('Помощь');self.help_button.setObjectName('openHelp')
            self.help_button.clicked.connect(self.open_help)
            shortcut=QShortcut(QKeySequence('F1'),self);shortcut.activated.connect(self.open_help)
            self._heading_title = title
            self._heading_controls = header_actions((self.refresh_button,self.catalog_button,self.export_button,self.help_button,self.about_button))
            heading.addWidget(self._heading_controls)
            layout.addLayout(heading)
            self.directory_snapshot=directory or (controller.directory() if controller else dict(entries=(),countries=(),regions={},divisions={},operations=()))
            self.catalog_button.clicked.connect(self.open_catalog)
            self.summary = QLabel(f'Сохранённый набор: {len(projection.accepted) + len(projection.clarification) + len(projection.excluded) + projection.not_included} · '
                f'Принятые: {len(projection.accepted)} · Требуют уточнения: {len(projection.clarification)} · Исключённые вручную: {len(projection.excluded)} · Не включены автоматически: {projection.not_included} · '
                f'Историческая структура подтверждена: {sum(r.organization_confirmed for r in projection.accepted)} из {len(projection.accepted)} принятых')
            self.summary.setObjectName('savedSummary')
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
                header.setSortIndicator(0, Qt.SortOrder.DescendingOrder)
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
                from .directory_widgets import ActionFlow
                actions = ActionFlow()
                self.correct_button = QPushButton('Исправить номер рейса')
                self.correct_button.setObjectName('correctFlight')
                self.undo_button = QPushButton('Отменить исправление')
                self.undo_button.setObjectName('undoFlight')
                self.correct_button.clicked.connect(lambda: self.open_decision(False))
                self.undo_button.clicked.connect(lambda: self.open_decision(True))
                self.exclude_button = QPushButton('Исключить из статистики')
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
                actions.addWidget(self.undo_button); actions.addWidget(self.undo_exclusion_button)
                layout.addLayout(actions)
                for table in self.tables:
                    table.itemSelectionChanged.connect(self.update_actions)
            self.visible_count = QLabel()
            self.visible_count.setObjectName('visibleCount')
            layout.addWidget(self.visible_count)
            footer = QLabel(('Ручные решения сохраняются в копии. ' if controller else 'Только чтение копии. ') +
                'Счётчики не доказывают полноту чата. Enter или двойной щелчок - подробности.')
            footer.setWordWrap(True)
            footer.setObjectName('footer')
            layout.addWidget(footer)
            self.freshness_label=footer
            self.render_freshness()
            self.search.textChanged.connect(self.search_changed)
            self.tabs.currentChanged.connect(self.tab_changed)
            self.setStyleSheet(
                'QMainWindow#offlineFlights{background:#f4f7f8} '
                'QLabel#title{font-size:25px;font-weight:600;color:#183541} '
                'QLabel#savedSummary,QLabel#visibleCount{color:#183541} '
                'QTableWidget,QTextEdit{background:white;color:#183541;border:1px solid #d6e0e5;'
                'alternate-background-color:#f4f7f8;selection-background-color:#d2e9e5;selection-color:#183a37} '
                'QTableWidget{gridline-color:#d6e0e5} '
                'QHeaderView::section{background:#e6eef1;color:#183541;border:0;padding:8px} '
                'QTabWidget#flightTabs::pane{border:1px solid #d6e0e5} '
                'QTabWidget#flightTabs QTabBar::tab{background:#e6eef1;color:#183541;'
                'border-top:3px solid transparent;padding:10px 20px} '
                'QTabWidget#flightTabs QTabBar::tab:selected{background:#d2e9e5;color:#183a37;'
                'border-top-color:#307d73} '
                'QLabel#footer{color:#526a76} ' + CONTROL_STYLE
            )
            for index in range(3):
                self.render(index)
            self.update_visible()

        def resizeEvent(self, event):
            super().resizeEvent(event)
            if not hasattr(self, '_heading_controls'):
                return
            layout = self.centralWidget().layout()
            # The window title still identifies the view when the heading would cause buttons to wrap.
            normal_heading_width = self._heading_title.sizeHint().width() + self._heading_controls.sizeHint().width() + 6
            compact = event.size().width() - 40 < normal_heading_width
            if compact != self._heading_title.isHidden():
                self._heading_title.setHidden(compact)
                layout.setSpacing(4 if compact else -1)
                layout.setContentsMargins(20, 12 if compact else 18, 20, 12 if compact else 16)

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
                values = [entry.message_date, entry.message_time, entry.record.effective_author_name or 'Автор неизвестен',
                          (version.text or '').replace('\n', ' ')[:220], entry.number_text]
                if index:
                    values.append(entry.reason_text if index==1 else entry.exclusion_reason)
                full = '\n'.join([*values, version.text or '', entry.link]).casefold()
                if query and query not in full:
                    continue
                row = table.rowCount()
                table.insertRow(row)
                # Both headers sort by the displayed date and time.
                date = entry.message_date if entry.message_date != '—' else ''
                time = entry.message_time if entry.message_time != '—' else ''
                if time:
                    seconds = version.message_time_value[-2:] if version.message_time_precision == 'second' else '00'
                    time += ':' + seconds
                clock_key = (date, time, entry.key)
                for col, value in enumerate(values):
                    item = MessageClockItem(value, clock_key) if col < 2 else QTableWidgetItem(value)
                    tooltip = f'{value}\nИсточник кандидата — {entry.number_source}' if col == 4 and entry.number_source else value
                    item.setToolTip('<qt>' + escape(tooltip).replace('\n', '<br>') + '</qt>')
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
            selected = table.selectionModel().selectedRows(0)
            if len(selected)!=1:
                return None
            item = table.item(selected[0].row(), 0)
            return item.data(Qt.ItemDataRole.UserRole) if item else None

        def _storage_unavailable(self):
            return self._refresh_close_failed or (controller is not None and controller.closed)

        def update_actions(self):
            if self.refresh_busy or self._storage_unavailable():
                for button in (self.correct_button,self.undo_button,self.exclude_button,self.undo_exclusion_button,self.add_terminal_button):
                    if button is not None:button.setEnabled(False)
                return
            if self.correct_button is None:
                return
            entry = self.selected_entry()
            self.correct_button.setEnabled(entry is not None and self.tabs.currentIndex()==1)
            self.undo_button.setEnabled(entry is not None and entry.correction is not None)
            self.exclude_button.setEnabled(entry is not None and self.tabs.currentIndex() in (0,1) and controller.can_exclude)
            self.undo_exclusion_button.setEnabled(entry is not None and entry.exclusion is not None)
            self.correct_button.setVisible(self.tabs.currentIndex()==1)
            self.exclude_button.setVisible(self.tabs.currentIndex() in (0,1) and controller.can_exclude)
            self.undo_button.setVisible(self.tabs.currentIndex()==0 or bool(entry and entry.correction))
            self.undo_exclusion_button.setVisible(self.tabs.currentIndex()==2 or bool(entry and entry.exclusion))
            from .terminal_desktop import unknown_codes
            can_add=bool(entry and self.tabs.currentIndex()==1 and controller.can_add_terminal and
                unknown_codes(entry,{r['code'] for r in self.directory_snapshot['entries']}))
            self.add_terminal_button.setVisible(can_add);self.add_terminal_button.setEnabled(can_add)

        def open_catalog(self):
            if self.refresh_busy or self._storage_unavailable():return
            from .terminal_desktop import make_directory_dialog
            make_directory_dialog(self,controller,self.load_projection,directory=self.directory_snapshot).exec()

        def add_unknown_terminal(self):
            if self.refresh_busy or controller is None or self._storage_unavailable():return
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
            if self.refresh_busy or controller is None or self._storage_unavailable():return
            entry = self.selected_entry()
            if entry is None or (undo and not entry.correction) or (not undo and self.tabs.currentIndex()!=1):
                return
            from .correction_dialog import make_dialog
            dialog = make_dialog(self, entry, controller, self.load_projection, undo=undo)
            dialog.exec()

        def open_exclusion(self, undo):
            if self.refresh_busy or controller is None or self._storage_unavailable():return
            entry = self.selected_entry()
            if entry is None or (undo and not entry.exclusion) or (not undo and
                    (self.tabs.currentIndex() not in (0,1) or not controller.can_exclude)):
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
            from .correction_dialog import display_message_datetime, history_text
            label = QLabel('Дата сообщения: ' + display_message_datetime(entry.message_date, entry.message_time))
            label.setObjectName('messageTimestamp')
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            layout.addWidget(label)
            manual = entry.record.manual_author_name
            from .author_suggestions import author_name_or_none
            automatic = author_name_or_none(version.author_name)
            conflict = bool(manual and automatic and manual.casefold() != automatic.strip().casefold())
            author = QLabel('Автор: ' + (entry.record.effective_author_name or 'не установлен') +
                            (' (указан вручную)' if manual else '') +
                            ('\nАвтоматически считано: ' + automatic if conflict else ''))
            author.setObjectName('messageAuthor')
            author.setTextFormat(Qt.TextFormat.PlainText)
            author.setWordWrap(True)
            author_row = QHBoxLayout()
            author_row.addWidget(author)
            layout.addLayout(author_row)
            if controller and not self._storage_unavailable() and controller.schema_version == 11 and not self.refresh_busy and (manual or not automatic):
                from .manual_author_dialog import add_author_controls
                add_author_controls(dialog, author_row, layout, entry, controller, self.load_projection, conflict)
            author_row.addStretch()
            flight = 'Дата рейса: ' + (entry.flight_date.strftime('%d.%m.%Y') if entry.flight_date else 'не подтверждена')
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
            history = QTextEdit(); history.setObjectName('decisionHistory'); history.setReadOnly(True)
            history.setPlainText(history_text(entry)); history.setMaximumHeight(165)
            layout.addWidget(QLabel('История ручных решений'))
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

        def open_help(self):
            from .help_dialog import make_help_dialog,HelpContentError
            from PySide6.QtWidgets import QMessageBox
            try:
                if self._help_dialog is None:
                    self._help_dialog=make_help_dialog(self,transform=help_transform or getattr(self.refresh_source,'help_transform',None))
                self._help_dialog.show();self._help_dialog.raise_();self._help_dialog.activateWindow()
            except (HelpContentError,OSError,UnicodeError):
                QMessageBox.warning(self,'Помощь недоступна',
                    'Локальные материалы помощи отсутствуют или повреждены. '
                    'Установите полный комплект приложения или обратитесь в сопровождение.')

        def refresh_runs(self):
            return getattr(self.refresh_snapshot(),'collection_runs',())

        def refresh_snapshot(self):
            if self._storage_unavailable():
                return None
            loader=controller.saved_snapshot if controller else snapshot_loader
            return loader() if loader else None

        def render_freshness(self,snapshot=None):
            from .refresh_presentation import history,backup_notice
            snapshot=self.refresh_snapshot() if snapshot is None else snapshot;runs=getattr(snapshot,'collection_runs',());backup_state=getattr(snapshot,'collection_backup',None)
            limited=getattr(self.refresh_source,'limited_history',False)
            state=history(runs,self.refresh_source.scope if self.refresh_source else None,backup_state=backup_state,limited=limited)
            brief=[state['lines'][0]]
            if state['status']:brief.append(state['status'])
            if state['gaps']:brief.append('Есть непроверенные периоды - откройте «Обновить сообщения»')
            backup_pending=backup_state is not None and backup_state['state']!='ready'
            if backup_pending:brief.append(backup_notice(backup_state,reading_complete=state['backup_reading_complete'],saved=False))
            if self.refresh_source:brief.insert(0,self.refresh_source.label)
            self.freshness_label.setText(' · '.join(brief))
            if limited:
                view=self.refresh_source.result_view
                failed=bool(self.last_refresh_result and self.last_refresh_result.requested is not None
                            and view(self.last_refresh_result,saved=True)[1])
                self.freshness_label.setStyleSheet('color:#b42318' if failed or backup_pending or state['status_error'] else '')
                return
            failed=self.last_refresh_result and self.last_refresh_result.status!='success'
            self.freshness_label.setStyleSheet('color:#b42318' if failed or backup_pending or state['status'] else 'color:#526a76')
            if failed and not backup_pending and not state['status']:self.freshness_label.setText(self.freshness_label.text()+' · '+{'error':'Ошибка обновления','incomplete':'Неполное обновление','cancelled':'Обновление отменено'}[self.last_refresh_result.status])

        def refresh_maintenance(self,dialog,snapshot=None):
            # Keep the existing explicit recovery/retry operations inside the same window.
            snapshot=self.refresh_snapshot() if snapshot is None else snapshot;runs=getattr(snapshot,'collection_runs',());backup_state=getattr(snapshot,'collection_backup',None)
            while dialog.maintenance_layout.count():
                item=dialog.maintenance_layout.takeAt(0)
                if item.widget():item.widget().hide();item.widget().deleteLater()
            from .refresh_state import receipt
            pending=tuple(r.id for r in runs if r.status=='running' and receipt(r))
            if pending and controller:
                from .message_refresh import recovery_stamp,recover
                from PySide6.QtWidgets import QMessageBox
                stamp=recovery_stamp(controller.workspace)
                restore=QPushButton('Завершить прерванные попытки')
                dialog.maintenance_layout.addWidget(restore)
                def resolve():
                    if QMessageBox.question(dialog,'Подтвердить прерывание','Завершить выбранные незавершённые обновления '+', '.join(map(str,pending))+'? Данные и история сохранятся. Покрытие не повышается.')!=QMessageBox.StandardButton.Yes:return
                    self.launch_refresh(lambda cancel,progress:recover(controller.workspace,pending,stamp,confirm=True,cancel=cancel,progress=progress),dialog=dialog)
                restore.clicked.connect(resolve)
            if controller:
                backup_pending=backup_state is not None and backup_state['state']!='ready'
                if backup_pending:
                    from .message_refresh import retry_backup
                    retry=QPushButton('Повторить резервное копирование');dialog.maintenance_layout.addWidget(retry)
                    workspace=controller.workspace
                    def retry_copy():
                        self.launch_refresh(lambda cancel,progress:retry_backup(workspace,cancel=cancel,progress=progress),dialog=dialog)
                    retry.clicked.connect(retry_copy)

        def can_backups(self):
            return controller is not None and not self.refresh_busy and not self._storage_unavailable()

        def open_backups(self, parent):
            nonlocal controller
            if not self.can_backups():
                return False
            from .backup_dialog import make_backup_dialog, restore_selected
            from .flight_corrections import CorrectionSession
            from PySide6.QtCore import QTimer

            def restore(choice, expected, *, migrate, confirm_cancel):
                nonlocal controller
                workspace, offset = controller.workspace, controller.ui_offset
                previous = controller.active_database
                sid = controller.store.storage_identity()['storage_id']
                try:
                    controller.close()
                except Exception:
                    outcome = 'unavailable'
                else:
                    outcome = restore_selected(workspace, sid, previous, choice, expected,
                                               migrate=migrate, confirm_cancel=confirm_cancel)
                    if outcome == 'unchanged':
                        try:
                            current = CorrectionSession(workspace,ui_offset=offset)
                            if current.active_database != previous:
                                current.close()
                                raise ValueError('unexpected_active_database')
                            controller = self._reopened_controller = current
                            self.load_projection(current.projection())
                        except Exception:
                            outcome = 'unavailable'
                if outcome != 'unchanged':
                    for button in (self.refresh_button,self.export_button,self.catalog_button,self.about_button):
                        button.setEnabled(False)
                return outcome

            dialog = make_backup_dialog(parent, controller.store, restore, ui_offset=controller.ui_offset)
            restart = bool(dialog.exec())
            if restart:
                QTimer.singleShot(0,self.close)
            return restart

        def can_login(self):
            if synthetic_refresh_only:
                return False
            if self.refresh_busy or self.login_busy or controller is None or self._storage_unavailable():return False
            try:
                from .desktop_login import login_settings
                login_settings(controller.workspace,source=self.refresh_source)
                return True
            except Exception:return False

        def open_login(self,parent):
            if not self.can_login():return
            from .desktop_login import login_dialog
            self.login_busy=True
            self.refresh_button.setEnabled(False)
            try:
                self._login_dialog=login_dialog(parent,controller.workspace,source=self.refresh_source)
                self._login_dialog.exec()
            finally:
                self.login_busy=False
                self.refresh_button.setEnabled(not self.refresh_busy and not self._storage_unavailable())

        def export_support(self, parent):
            if controller is not None:
                from .support_dialog import export_support
                export_support(parent, controller.workspace, busy=self.refresh_busy, identity=support_identity)

        def open_refresh(self):
            if self.refresh_busy or self.login_busy or self._storage_unavailable():return
            from .refresh_dialog import request_dialog
            from .message_refresh import execute
            snapshot=self.refresh_snapshot()
            if snapshot is None:return
            workspace=controller.workspace if controller else None
            def start(dialog):
                period=dialog.period;source=self.refresh_source
                offset=controller.ui_offset
                self.launch_refresh(lambda cancel,progress:execute(workspace,source,period,mode='selected',cancel=cancel,progress=progress,ui_offset=offset),dialog=dialog)
            dialog=request_dialog(self,snapshot.collection_runs,self.refresh_source,backup_state=snapshot.collection_backup,on_start=start,can_start=controller is not None,on_report=self.export_support if controller else None)
            self.refresh_maintenance(dialog,snapshot)
            dialog.exec()

        def launch_refresh(self,operation,*,dialog=None):
            nonlocal controller
            if self.refresh_busy or self.login_busy or controller is None or self._storage_unavailable():return
            if dialog is None:
                from .refresh_dialog import request_dialog
                snapshot=self.refresh_snapshot()
                dialog=request_dialog(self,snapshot.collection_runs,self.refresh_source,backup_state=snapshot.collection_backup,on_report=self.export_support)
            workspace=controller.workspace;offset=controller.ui_offset
            from .managed import ManagedCleanupError
            try:
                controller.close()
            except ManagedCleanupError:
                self._refresh_close_failed=True
                for button in (self.refresh_button,self.export_button,self.catalog_button):
                    button.setEnabled(False)
                self.update_actions()
                message=('Ошибка закрытия SQLite. Обновление не запущено. '
                         'Сохранённые строки доступны для просмотра. '
                         'Для повторной попытки закрытия SQLite закройте главное окно.')
                self.freshness_label.setStyleSheet('color:#b42318')
                self.freshness_label.setText(message)
                dialog.fail_start(message)
                dialog.show()
                return
            self.refresh_busy=True
            for button in (self.refresh_button,self.export_button,self.catalog_button):button.setEnabled(False)
            self.update_actions()
            from .refresh_dialog import start_job
            # Read/verify the large saved view once in the job thread, after the
            # writer has closed. Never transfer a SQLite connection across threads.
            def operation_with_view(cancel,progress):
                result=operation(cancel,progress)
                progress(dict(stage='Подготовка сохранённого результата',counts={}))
                snapshot=read_saved(workspace)
                from .flight_corrections import project_snapshot
                return result,snapshot,project_snapshot(snapshot,ui_offset=offset)
            def complete(value):
                nonlocal controller
                prepared=isinstance(value,tuple)
                result,snapshot,projection=value if prepared else (value,None,None)
                self.last_refresh_result=result
                previous = controller
                candidate = None
                try:
                    if not prepared:raise ValueError('saved_view_not_prepared')
                    from .flight_corrections import CorrectionSession
                    candidate=CorrectionSession(workspace,ui_offset=offset)
                    from .desktop_workspace import digest
                    # A different writer between job release and re-acquiring the
                    # managed gate invalidates the detached view. Fail closed.
                    if digest(candidate.active_database)!=snapshot.sha256:raise ValueError('saved_view_changed_before_reopen')
                    controller=candidate
                    self.load_projection(projection)
                    self._reopened_controller=candidate
                    self.refresh_busy=False
                    for button in (self.refresh_button,self.export_button,self.catalog_button):button.setEnabled(True)
                    self.update_actions();self.render_freshness(snapshot)
                    dialog.finish(result,snapshot.collection_runs,snapshot.collection_backup)
                    self.refresh_maintenance(dialog,snapshot)
                except Exception:
                    controller=previous
                    self._reopened_controller=None
                    self.refresh_busy=False
                    for button in (self.refresh_button,self.export_button,self.catalog_button):button.setEnabled(False)
                    self.update_actions()
                    message='Не удалось безопасно открыть сохранённый результат.'
                    if candidate is not None:
                        try:
                            candidate.close()
                        except Exception:
                            message+=' Завершение работы с хранилищем не подтверждено.'
                    self.freshness_label.setStyleSheet('color:#b42318')
                    self.freshness_label.setText(message+' Закройте окно и проверьте хранилище. Автоматического повтора нет.')
                    dialog.finish(result,(),dict(state='unknown'),safe=False)
            start_job(self,operation_with_view,complete,dialog=dialog)

        def closeEvent(self,event):
            if self.login_busy:
                if getattr(self,'_login_dialog',None):self._login_dialog.reject()
                event.ignore();return
            if self.refresh_busy:
                self._refresh_job[3].set();event.ignore();return
            if self._refresh_close_failed:
                try:
                    controller.retry_close()
                except Exception:
                    self.freshness_label.setText('Закрытие SQLite не подтверждено. '
                                                 'Сохранённые строки доступны для просмотра. '
                                                 'Повторите закрытие главного окна.')
                    event.ignore()
                    return
            elif self._reopened_controller:
                self._reopened_controller.close()
            super().closeEvent(event)

    return Window()


def main(argv=None, *, program_runtime=None):
    parser = argparse.ArgumentParser(description='Офлайн-просмотр сохранённых сообщений с рейсом. MAX не запускается.', allow_abbrev=False)
    parser.add_argument('--workspace', required=True, help='Отдельная зарегистрированная демонстрационная копия')
    parser.add_argument('--ui-offset', help='Явно подтверждённое смещение UI, например +03:00; без него неизвестный пояс не подтверждается')
    parser.add_argument('--edit-flights', action='store_true', help='Явно включить исправления в заранее подготовленной копии v7/v8/v9/v10')
    parser.add_argument('--demo-label', help='Метка отдельной демосборки в заголовке окна')
    parser.add_argument('--synthetic-refresh-only',action='store_true',help='Запретить живой MAX в подготовленном офлайн-демо')
    parser.add_argument('--prepare-manual-authors', metavar='BACKUP',
                        help='Подготовить зарегистрированную рабочую копию v10 и сохранить проверенную копию БД в BACKUP')
    args = parser.parse_args(argv)
    if args.prepare_manual_authors:
        try:
            from .desktop_workspace import DesktopSession
            with DesktopSession(args.workspace) as session:
                if session.schema_version != 10:
                    parser.error('Для подготовки ручных авторов требуется рабочая копия v10.')
                session.store.enable_manual_authors(args.prepare_manual_authors)
        except Exception as error:
            print(str(error), file=sys.stderr)
            return 1
        return 0
    controller = None
    try:
        from PySide6.QtWidgets import QApplication
        from .flight_corrections import CorrectionSession, project_snapshot
        source=None
        from pathlib import Path
        if (Path(args.workspace)/'refresh-source.json').exists():
            from .refresh_sources import load_source,SyntheticSource
            try:source=load_source(args.workspace,program_runtime=program_runtime)
            except Exception:
                if args.synthetic_refresh_only:raise
            if args.synthetic_refresh_only and not isinstance(source,SyntheticSource):
                raise ValueError('Живой MAX запрещён в офлайн-демо. Источник изменён, запуск отказал.')
            if source is not None and args.ui_offset not in (None,'+03:00'):
                raise ValueError('Источник обновления использует подтверждённый пояс Москва UTC+03:00.')
            if source is not None:args.ui_offset='+03:00'
        if args.edit_flights:
            controller = CorrectionSession(args.workspace, ui_offset=args.ui_offset)
            projection = controller.projection()
        else:
            saved = read_saved(args.workspace)
            projection = project_snapshot(saved,ui_offset=args.ui_offset)
        from .application_ui import configure_process_identity
        configure_process_identity()
        app = QApplication.instance() or QApplication(sys.argv[:1])
        window = make_window(projection, controller, directory=saved.directory if controller is None else None,
            snapshot_loader=(lambda:read_saved(args.workspace)) if controller is None else None,ui_offset=args.ui_offset,export_directory=args.workspace,refresh_source=source,
            synthetic_refresh_only=args.synthetic_refresh_only)
        if args.demo_label:
            window.setWindowTitle(window.windowTitle()+' - '+args.demo_label)
        if source is not None:window.setWindowTitle(window.windowTitle()+' - '+source.label)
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

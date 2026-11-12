"""Offline MVP window: immutable saved snapshot, no case or editing commands."""
import argparse
from html import escape
import sys
from .offline_snapshot import read_saved
from .saved_flights import classify


def make_window(projection):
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
            layout.addWidget(title)
            self.summary = QLabel(f'Сохранённый набор: {len(projection.accepted) + len(projection.clarification) + projection.not_included} · '
                f'Принятые: {len(projection.accepted)} · Требуют уточнения: {len(projection.clarification)} · Не включены: {projection.not_included}')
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
            self.rows = (projection.accepted, projection.clarification)
            self.queries = ['', '']
            self.active_tab = 0
            for index, (name, rows) in enumerate(zip(('Принятые', 'Требуют уточнения'), self.rows)):
                table = FlightTable(5 + index)
                table.setObjectName('acceptedTable' if index == 0 else 'clarificationTable')
                headers = ['Дата сообщения', 'Время', 'Автор', 'Текст сообщения', 'Номер рейса']
                if index:
                    headers.append('Причина уточнения')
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
                for col, width in enumerate((135, 70, 155, 360, 190, 290)[:5+index]):
                    table.setColumnWidth(col, width)
                table.cellDoubleClicked.connect(lambda row, col, i=index: self.open_detail(i, row))
                for key in ('Return', 'Enter'):
                    shortcut = QShortcut(QKeySequence(key), table)
                    shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
                    shortcut.activated.connect(lambda i=index: self.open_detail(i, self.tables[i].currentRow()))
                self.tables.append(table)
                self.tabs.addTab(table, f'{name} ({len(rows)})')
            self.visible_count = QLabel()
            layout.addWidget(self.visible_count)
            footer = QLabel('Только чтение сохранённой копии. Счётчики не доказывают полноту чата. '
                'Двойной щелчок или Enter — полный текст и источник. Исправление номера — следующий этап.')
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
            for index in range(2):
                self.render(index)
            self.update_visible()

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
                          (version.text or '').replace('\n', ' ')[:220], '; '.join(entry.fragments)]
                if index:
                    values.append(entry.reason_text)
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
            label = QLabel(f'Дата сообщения: {entry.message_date} · {entry.message_time} · '
                           f'{version.author_name or "Автор неизвестен"}')
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            layout.addWidget(label)
            flight = 'Дата рейса: ' + (entry.flight_date.isoformat() if entry.flight_date else 'не подтверждена')
            status = QLabel(flight + ('\n' + entry.reason_text if entry.reasons else '\nСтрогий номер проверен по сохранённой дате и справочнику'))
            status.setObjectName('flightStatus')
            status.setTextFormat(Qt.TextFormat.PlainText)
            status.setWordWrap(True)
            layout.addWidget(status)
            text = QTextEdit()
            text.setObjectName('fullText')
            text.setReadOnly(True)
            text.setPlainText(version.text or '')
            layout.addWidget(text, 1)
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
            close.rejected.connect(dialog.reject)
            layout.addWidget(close)
            dialog.exec()

    return Window()


def main(argv=None):
    parser = argparse.ArgumentParser(description='Офлайн-просмотр сохранённых сообщений с рейсом. MAX не запускается.', allow_abbrev=False)
    parser.add_argument('--workspace', required=True, help='Отдельная зарегистрированная демонстрационная копия')
    parser.add_argument('--ui-offset', help='Явно подтверждённое смещение UI, например +03:00; без него неизвестный пояс не подтверждается')
    args = parser.parse_args(argv)
    try:
        from PySide6.QtWidgets import QApplication
        saved = read_saved(args.workspace)
        projection = classify(saved.messages, saved.terminal_codes, ui_offset=args.ui_offset)
        app = QApplication.instance() or QApplication(sys.argv[:1])
        window = make_window(projection)
        window.show()
        return app.exec()
    except ImportError:
        print('Установите desktop extra: python -m pip install ".[desktop]"', file=sys.stderr)
        return 1
    except Exception:
        print('Не удалось прочитать демонстрационную копию. Проверьте регистрацию, доступ и целостность сохранённых данных. Источник не изменяется.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())

"""Native Qt events over a separate immutable synthetic copy; browser mocked."""
import pytest
pytest.importorskip('PySide6')
from PySide6.QtCore import QRect, Qt, QTimer
from PySide6.QtGui import QColor, QDesktopServices, QPalette
from PySide6.QtWidgets import QApplication, QDialog, QLineEdit, QPushButton, QTextEdit, QLabel
from PySide6.QtTest import QTest
from max_logistics_collector.offline_desktop import make_window
from max_logistics_collector.offline_snapshot import read_saved
from max_logistics_collector.saved_flights import classify
from tests.test_offline_snapshot import saved_copy


@pytest.fixture(scope='session')
def app():
    value = QApplication.instance() or QApplication([])
    value.setQuitOnLastWindowClosed(False)
    return value


@pytest.fixture
def window(app, saved_copy):
    saved = read_saved(saved_copy[1])
    w = make_window(classify(saved.messages, saved.terminal_codes))
    w.show()
    assert QTest.qWaitForWindowExposed(w, 5000)
    w.activateWindow()
    app.processEvents()
    QTest.qWait(30)
    yield w
    w.close()
    app.processEvents()


@pytest.mark.parametrize('dark', [False, True], ids=['light-system', 'dark-system'])
def test_light_saved_window_keeps_text_readable(app, saved_copy, dark):
    original = app.palette()
    system = QPalette(original)
    colors = ('#202020', '#ffffff') if dark else ('#ffffff', '#202020')
    background, foreground = map(QColor, colors)
    for role in (QPalette.ColorRole.Window, QPalette.ColorRole.Base,
                 QPalette.ColorRole.AlternateBase, QPalette.ColorRole.Button):
        system.setColor(role, background)
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text,
                 QPalette.ColorRole.ButtonText):
        system.setColor(role, foreground)
    system.setColor(QPalette.ColorRole.HighlightedText, foreground)
    app.setPalette(system)
    window = None

    def rendered(widget, rect=None):
        region = widget.rect() if rect is None else rect
        origin = widget.mapTo(window, region.topLeft())
        return window.grab(QRect(origin, region.size())).toImage()

    def check(widget, description, rect=None):
        image = rendered(widget, rect)
        light = dark_text = 0
        for y in range(image.height()):
            for x in range(image.width()):
                color = image.pixelColor(x, y)
                light += min(color.red(), color.green(), color.blue()) >= 190
                dark_text += max(color.red(), color.green(), color.blue()) < 145
        assert light > image.width() * image.height() // 2, description
        assert dark_text > 8, description

    try:
        saved = read_saved(saved_copy[1])
        window = make_window(classify(saved.messages, saved.terminal_codes))
        window.show()
        assert QTest.qWaitForWindowExposed(window, 5000)
        window.activateWindow()
        app.processEvents()
        check(window.findChild(QLabel, 'title'), 'heading')
        check(window.summary, 'summary')
        check(window.visible_count, 'visible count')
        bar = window.tabs.tabBar()
        for index in range(3):
            check(bar, f'tab {index}', bar.tabRect(index).adjusted(10, 5, -10, -5))
        for active in (0, 1, 0):
            window.tabs.setCurrentIndex(active)
            app.processEvents()
            for index in range(3):
                rect = bar.tabRect(index)
                top_edge = QRect(rect.left() + 10, rect.top(), rect.width() - 20, 4)
                image = rendered(bar, top_edge)
                marker = QColor('#307d73')
                has_marker = any(
                    sum(image.pixelColor(x, y) == marker for x in range(image.width()))
                    > image.width() // 2
                    for y in range(image.height())
                )
                assert has_marker == (index == active), (index, active)
        table = window.tables[0]
        assert table.rowCount() >= 1
        header = table.horizontalHeader()
        check(header, 'table header', header.rect().adjusted(5, 5, -8, -5))
        cell = table.visualItemRect(table.item(0, 0)).adjusted(1, 2, -3, -2)
        check(table.viewport(), 'unselected row', cell)
        table.setFocus()
        table.selectRow(0)
        app.processEvents()
        check(table.viewport(), 'selected row', cell)
    finally:
        if window is not None:
            window.close()
        app.setPalette(original)
        app.processEvents()


def entries(table):
    return [table.item(i, 0).data(Qt.ItemDataRole.UserRole) for i in range(table.rowCount())]


def inspect_dialog(expected, opened, *, click_open=True):
    dialog = QApplication.activeModalWidget()
    assert isinstance(dialog, QDialog)
    assert dialog.findChild(QLineEdit, 'sourceLink').text() == expected.link
    assert dialog.findChild(QTextEdit, 'fullText').toPlainText() == expected.record.current_version.text
    link = dialog.findChild(QLineEdit, 'sourceLink')
    assert link.isReadOnly()
    copy = dialog.findChild(QPushButton, 'copyLink')
    QTest.mouseClick(copy, Qt.MouseButton.LeftButton)
    assert QApplication.clipboard().text() == expected.link
    assert dialog.findChild(QLabel, 'copyStatus').text() == 'Ссылка скопирована'
    if click_open:
        QTest.mouseClick(dialog.findChild(QPushButton, 'openMax'), Qt.MouseButton.LeftButton)
        assert opened[-1] == expected.link and dialog.isVisible()
    dialog.reject()


def test_tabs_counts_and_filter_belong_to_current_tab_only(window, app):
    w = window
    assert w.tabs.tabText(0) == 'Принятые (5)' and w.tabs.tabText(1) == 'Требуют уточнения (10)'
    assert [t.rowCount() for t in w.tables] == [5, 10, 0]
    w.search.setText('OWN_REPLY')
    assert w.tables[0].rowCount() == 1 and w.tables[1].rowCount() == 10
    w.tabs.setCurrentIndex(1)
    assert w.search.text() == ''
    w.search.setText('формата')
    assert w.tables[1].rowCount() == 4
    w.tabs.setCurrentIndex(0)
    assert w.search.text() == 'OWN_REPLY' and w.tables[0].rowCount() == 1
    assert '1 из 5' in w.visible_count.text()
    w.search.setText('no matching value')
    assert w.tables[0].rowCount() == 0 and '0 из 5' in w.visible_count.text()
    assert w.catalog_button.isVisible() and w.catalog_button.isEnabled()
    assert not w.refresh_button.isEnabled() and w.export_button.isHidden()
    assert not any(w.findChild(QPushButton, name) for name in
                   ('correctFlight', 'undoFlight', 'excludeFlight', 'undoExclusion'))


def test_sorted_searched_tab_switch_enter_and_copy_open_use_full_identity(window, app, monkeypatch):
    w = window
    opened = []
    monkeypatch.setattr(QDesktopServices, 'openUrl', lambda url: opened.append(url.toString()) or True)
    for index in (0, 1, 0):
        w.tabs.setCurrentIndex(index)
        w.search.clear()
        table = w.tables[index]
        for col in range(table.columnCount()):
            table.sortItems(col, Qt.SortOrder.DescendingOrder)
            for row in (0, table.rowCount()-1):
                expected = entries(table)[row]
                table.setCurrentCell(row, 0)
                table.setFocus()
                w.activateWindow()
                app.processEvents()
                QTest.qWait(25)
                failures = []
                outcomes = []
                def answer(expected=expected):
                    try:
                        inspect_dialog(expected, opened)
                        outcomes.append(True)
                    except BaseException as error:
                        failures.append(error)
                        dialog = QApplication.activeModalWidget()
                        if dialog is not None:
                            dialog.reject()
                QTimer.singleShot(50, answer)
                QTest.keyClick(table, Qt.Key.Key_Return)
                app.processEvents()
                QTest.qWait(80)
                assert outcomes == [True], (index, col, row, table.hasFocus(), w.isActiveWindow(), failures)
                assert not failures, failures
                assert opened[-1] == expected.link
        expected = entries(table)[0]
        w.search.setText(expected.link)
        assert table.rowCount() == 1
        QTimer.singleShot(50, lambda: inspect_dialog(expected, opened, click_open=False))
        table.setCurrentCell(0, 0)
        table.setFocus()
        QTest.keyClick(table, Qt.Key.Key_Enter)


def test_real_double_click_opens_full_text(window, app):
    table = window.tables[0]
    table.setCurrentCell(0, 0)
    expected = entries(table)[0]
    results = []
    def answer():
        dialog = QApplication.activeModalWidget()
        results.append(dialog.findChild(QTextEdit, 'fullText').toPlainText())
        dialog.reject()
    QTimer.singleShot(80, answer)
    rect = table.visualItemRect(table.item(0, 3))
    QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
    QTest.mouseDClick(table.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
    app.processEvents()
    assert results == [expected.record.current_version.text]


def test_normal_small_and_maximized_window_keeps_table_as_main_area(window, app):
    w = window
    for index in (0, 1):
        w.tabs.setCurrentIndex(index)
        table = w.tables[index]
        heights = []
        for width, height in ((1280, 820), (780, 540), (1280, 960)):
            w.showNormal()
            w.resize(width, height)
            app.processEvents()
            assert w.windowHandle().isExposed()
            assert table.height() > w.centralWidget().height()/2
            assert w.search.geometry().bottom() < w.tabs.geometry().top()
            assert table.horizontalHeader().sectionResizeMode(3) == table.horizontalHeader().ResizeMode.Interactive
            assert table.columnWidth(3) >= 260
            bar = table.horizontalScrollBar()
            if table.horizontalHeader().length() > table.viewport().width():
                assert bar.isVisible() and bar.maximum() > 0
                bar.setValue(bar.maximum()); app.processEvents()
                last = table.columnCount() - 1
                assert table.horizontalHeader().sectionViewportPosition(last) + table.columnWidth(last) <= table.viewport().width() + 2
            assert not table.wordWrap()
            assert all(table.rowHeight(r) == 32 for r in range(table.rowCount()))
            heights.append(table.height())
        assert heights[2] > heights[0] and heights[1] < heights[0]
        w.showMaximized()
        app.processEvents()
        QTest.qWait(50)
        assert w.isMaximized() and w.windowHandle().isExposed()
        assert table.height() > w.centralWidget().height()/2


def test_saved_author_and_tooltip_html_are_displayed_literally(app, saved_copy):
    from dataclasses import replace
    from PySide6.QtGui import QTextDocument

    raw = '<b>SYNTHETIC-AUTHOR</b>'
    saved = read_saved(saved_copy[1])
    accepted = classify(saved.messages, saved.terminal_codes).accepted[0]
    record = accepted.record
    row = replace(record, current_version=replace(record.current_version, author_name=raw))
    window = make_window(classify([row], saved.terminal_codes))
    window.show(); window.activateWindow()
    assert QTest.qWaitForWindowExposed(window, 5000)
    app.processEvents(); QTest.qWait(30)
    table = window.tables[0]
    assert table.item(0, 2).text() == raw
    tip = QTextDocument()
    tip.setHtml(table.item(0, 2).toolTip())
    assert tip.toPlainText() == raw
    failures = []
    outcomes = []
    def answer():
        dialog = QApplication.activeModalWidget()
        try:
            assert isinstance(dialog, QDialog)
            label, = [x for x in dialog.findChildren(QLabel) if raw in x.text()]
            assert label.textFormat() == Qt.TextFormat.PlainText
            assert raw in label.text()
            outcomes.append(True)
        except BaseException as error:
            failures.append(error)
        finally:
            if dialog is not None:
                dialog.reject()
    QTimer.singleShot(60, answer)
    table.setCurrentCell(0, 0); table.setFocus()
    QTest.keyClick(table, Qt.Key.Key_Return)
    app.processEvents(); QTest.qWait(80)
    window.close()
    assert not failures and outcomes == [True]


def test_column_drag_scroll_and_full_reason_are_available(window, app, monkeypatch):
    from PySide6.QtCore import QPoint, QEvent
    from PySide6.QtGui import QTextDocument, QHelpEvent
    from PySide6.QtWidgets import QToolTip
    monkeypatch.setattr(QDesktopServices, 'openUrl', lambda url: True)
    w = window
    for tab in (0, 1):
        w.tabs.setCurrentIndex(tab)
        w.showNormal(); w.resize(780, 540)
        w.activateWindow(); app.processEvents(); QTest.qWait(40)
        table = w.tables[tab]
        header = table.horizontalHeader()
        def drag(column, delta):
            before = table.columnWidth(column)
            x = header.sectionViewportPosition(column) + before - 1
            start = QPoint(x, header.height() // 2)
            end = QPoint(x + delta, start.y())
            assert 0 < x < header.viewport().width()
            QTest.mouseMove(header.viewport(), start)
            QTest.mousePress(header.viewport(), Qt.MouseButton.LeftButton, pos=start)
            QTest.mouseMove(header.viewport(), end, delay=25)
            QTest.mouseRelease(header.viewport(), Qt.MouseButton.LeftButton, pos=end)
            app.processEvents()
            assert abs(table.columnWidth(column) - before - delta) <= 3
        drag(2, 50)
        drag(3, -40)
        bar = table.horizontalScrollBar()
        assert bar.isVisible() and bar.maximum() > 0
        bar.setValue(bar.maximum()); app.processEvents()
        last = table.columnCount() - 1
        assert header.sectionViewportPosition(last) + table.columnWidth(last) <= table.viewport().width() + 2
        if tab == 1:
            table.sortItems(2, Qt.SortOrder.DescendingOrder)
            expected = table.item(0, 0).data(Qt.ItemDataRole.UserRole)
            item = table.item(0, last)
            tip = QTextDocument(); tip.setHtml(item.toolTip())
            assert tip.toPlainText() == expected.reason_text
            QTest.mouseMove(w.search, QPoint(5, 5)); QTest.qWait(30)
            QTest.mouseMove(table.viewport(), table.visualItemRect(item).center())
            # Sandbox desktops may not deliver a native hover (widgetAt=None).
            # Exercise Qt's actual help handler and rendering deterministically.
            position = table.visualItemRect(item).center()
            event = QHelpEvent(QEvent.Type.ToolTip, position, table.viewport().mapToGlobal(position))
            QToolTip.hideText(); app.processEvents()
            handled = QApplication.sendEvent(table.viewport(), event)
            app.processEvents(); QTest.qWait(100)
            assert QToolTip.isVisible(), dict(handled=handled, point=(position.x(), position.y()),
                viewport=(table.viewport().width(), table.viewport().height()),
                item_rect=table.visualItemRect(item).getRect(), scroll=bar.value(),
                active=w.isActiveWindow(), tooltip=QToolTip.text())
            tip.setHtml(QToolTip.text())
            assert tip.toPlainText() == expected.reason_text
            QToolTip.hideText()
            outcomes = []; failures = []
            def answer():
                dialog = QApplication.activeModalWidget()
                try:
                    assert isinstance(dialog, QDialog)
                    assert expected.reason_text in dialog.findChild(QLabel, 'flightStatus').text()
                    assert dialog.findChild(QLineEdit, 'sourceLink').text() == expected.link
                    outcomes.append(True)
                except BaseException as error:
                    failures.append(error)
                finally:
                    if dialog is not None: dialog.reject()
            QTimer.singleShot(60, answer)
            table.setCurrentCell(0, last); table.setFocus()
            QTest.keyClick(table, Qt.Key.Key_Return)
            assert not failures and outcomes == [True]


def test_text_column_growth_survives_scrollbar_and_window_resize(window, app):
    from PySide6.QtCore import QPoint
    w = window
    for tab in (0, 1):
        w.tabs.setCurrentIndex(tab)
        w.showNormal(); w.resize(1280, 820)
        w.activateWindow(); app.processEvents(); QTest.qWait(40)
        table = w.tables[tab]; header = table.horizontalHeader()
        assert not table.horizontalScrollBar().isVisible()
        before = table.columnWidth(3)
        x = header.sectionViewportPosition(3) + before - 1
        start = QPoint(x, header.height() // 2)
        end = QPoint(x + 70, start.y())
        assert end.x() < header.viewport().width()
        QTest.mouseMove(header.viewport(), start)
        QTest.mousePress(header.viewport(), Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(header.viewport(), end, delay=40)
        QTest.mouseRelease(header.viewport(), Qt.MouseButton.LeftButton, pos=end)
        app.processEvents(); QTest.qWait(80)
        assert abs(table.columnWidth(3) - before - 70) <= 3
        bar = table.horizontalScrollBar()
        assert bar.isVisible() and bar.maximum() >= 67
        bar.setValue(bar.maximum()); app.processEvents()
        last = table.columnCount() - 1
        assert header.sectionViewportPosition(last) + table.columnWidth(last) <= table.viewport().width() + 2
        w.resize(1400, 820); app.processEvents(); QTest.qWait(80)
        free = table.viewport().width() - sum(table.columnWidth(c) for c in range(table.columnCount()) if c != 3)
        assert table.columnWidth(3) == max(260, free)
        assert not table.horizontalScrollBar().isVisible()


def test_message_date_and_time_sort_as_one_key_on_all_tabs(window):
    from dataclasses import replace

    template = window.rows[0][0]
    times = (
        ('a', '2026-11-26', '03:59', '00'),
        ('b', '2026-11-26', '06:20', '00'),
        ('c', '2026-11-27', '03:55', '00'),
        ('d', '2026-11-27', '15:17', '00'),
        ('e', '2026-11-27', '15:17', '00'),
        ('f', '2026-11-27', '15:17', '01'),
    )

    def make_row(key, day, clock, second):
        version = replace(template.record.current_version, text='match' if key in 'bdf' else 'other',
                          author_name=key.upper(), message_time_precision='second',
                          message_time_value=f'{day}T{clock}:{second}')
        record = replace(template.record, source_message_id=key, current_version=version)
        return replace(template, record=record, message_date=day, message_time=clock)

    rows = tuple(make_row(*item) for item in reversed(times))
    from max_logistics_collector.saved_flights import SavedFlights
    projection = SavedFlights(rows[::2]+rows[1::2], rows, 0, {}, rows[::-1])
    window.load_projection(projection)

    def keys(table):
        return ''.join(table.item(row, 0).data(Qt.ItemDataRole.UserRole).key[-1]
                       for row in range(table.rowCount()))

    for tab, table in enumerate(window.tables):
        window.tabs.setCurrentIndex(tab)
        assert keys(table) == 'fedcba'
        for column in (0, 1):
            table.sortItems(column, Qt.SortOrder.AscendingOrder)
            assert keys(table) == 'abcdef'
            table.sortItems(column, Qt.SortOrder.DescendingOrder)
            assert keys(table) == 'fedcba'
        table.sortItems(1, Qt.SortOrder.AscendingOrder)
        window.search.setText('match')
        assert keys(table) == 'bdf'
        window.load_projection(projection)
        assert keys(table) == 'bdf'
        window.tabs.setCurrentIndex((tab + 1) % 3)
        window.tabs.setCurrentIndex(tab)
        assert keys(table) == 'bdf'
        window.search.clear()
        assert keys(table) == 'abcdef'

        table.sortItems(2, Qt.SortOrder.DescendingOrder)
        assert [table.item(row, 2).text() for row in range(6)] == list('FEDCBA')
        table.sortItems(1, Qt.SortOrder.AscendingOrder)

    # A manual decision moves a row between the same projections used by the GUI.
    window.load_projection(replace(projection, accepted=rows[:-1], excluded=(rows[-1], *rows[:-1])))
    assert keys(window.tables[0]) == 'bcdef'
    assert keys(window.tables[2]) == 'abcdef'

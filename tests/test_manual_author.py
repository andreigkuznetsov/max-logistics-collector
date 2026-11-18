from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton, QTextEdit

from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.offline_desktop import main, make_window
from max_logistics_collector.offline_excel import prepare_export, write_export
from max_logistics_collector.storage import open_store
from max_logistics_collector.synthetic_demo import chat_fixture, prepare_workspace


def test_manual_author_qt_search_excel_restart_and_backup(tmp_path):
    config = chat_fixture()
    keys = ('A1', 'C3', 'EXCLUDED')
    for message in config['messages']:
        if message['id'] in keys:
            message.pop('author', None)
    workspace = prepare_workspace(tmp_path / 'fixture', config=config)
    assert main(['--workspace', str(workspace), '--prepare-manual-authors', str(tmp_path / 'v10.sqlite3')]) == 0

    app = QApplication.instance() or QApplication([])
    with CorrectionSession(workspace, ui_offset='+03:00') as session:
        original = session.projection()
        entry = next(row for row in original.accepted if row.key[-1] == 'A1')
        window = make_window(original, session)
        errors = []

        def change_in_tab(index, key, name, *, conflict=False, blank=False):
            window.tabs.setCurrentIndex(index)
            table = window.tables[index]
            from PySide6.QtCore import Qt
            row = next(i for i in range(table.rowCount())
                       if table.item(i, 0).data(Qt.ItemDataRole.UserRole).key[-1] == key)

            def edit():
                dialog = app.activeModalWidget()
                try:
                    source_button = dialog.findChild(QPushButton, 'openMax')
                    author_button = dialog.findChild(QPushButton, 'editManualAuthor')
                    assert author_button.height() == source_button.height()
                    assert author_button.width() < dialog.width() // 2
                    label = dialog.findChild(QLabel, 'messageAuthor').text()
                    assert ('Автоматически считано: Source Author' in label) == conflict
                    if conflict:
                        history = dialog.findChild(QTextEdit, 'decisionHistory')
                        assert history.isReadOnly() and 'Автор указан' in history.toPlainText()
                        assert dialog.findChild(QLabel, 'messageTimestamp').text() == 'Дата сообщения: 03.11.2026 09:10'

                    def enter_name():
                        author = app.activeModalWidget()
                        try:
                            field = author.findChild(QLineEdit, 'manualAuthorName')
                            apply = author.findChild(QPushButton, 'applyManualAuthor')
                            assert field.height() == field.sizeHint().height()
                            assert 300 <= field.width() <= 500
                            if blank:
                                field.setText('   ')
                                assert not apply.isEnabled() and '#a82b26' in field.styleSheet()
                            field.setText(name)
                            apply.click()
                        except BaseException as error:
                            errors.append(error)
                        finally:
                            author.reject()

                    QTimer.singleShot(0, enter_name)
                    author_button.click()
                except BaseException as error:
                    errors.append(error)
                finally:
                    dialog.reject()

            QTimer.singleShot(0, edit)
            window.open_detail(index, row)
            assert not errors

        for index, key in enumerate(keys):
            change_in_tab(index, key, '  Test Author  ' if index == 0 else 'Other Author', blank=True)
        saved = session.projection()
        assert [row.number_text for row in saved.accepted] == [row.number_text for row in original.accepted]
        assert next(row for row in saved.excluded if row.key[-1] == 'EXCLUDED').record.effective_author_name == 'Other Author'

        from datetime import UTC, datetime
        from max_logistics_collector.refresh_sources import SyntheticSource
        source = SyntheticSource(config)
        message = next(m for m in config['messages'] if m['id'] == 'A1')
        run = session.store.start_run(source.scope, 'browser')
        session.store.observe(run, 'updated-author', source.observation(
            dict(message, author='Source Author', text='Updated text: 0311GOJMOI1'), datetime.now(UTC)))
        session.store.finish_run(run, 'succeeded')
        window.load_projection(session.projection())
        change_in_tab(0, 'A1', '  New Author  ', conflict=True)
        window.search.setText('New Author')
        assert window.tables[0].rowCount() == 1
        window.close()
        export = prepare_export(session.saved_snapshot(), ui_offset='+03:00')
        target = tmp_path / 'report.xlsx'
        write_export(export, target)
        from openpyxl import load_workbook
        workbook = load_workbook(target, read_only=True)
        try:
            assert any('New Author' in row for sheet in workbook for row in sheet.values)
        finally:
            workbook.close()
        session.store.backup_to(tmp_path / 'v11.sqlite3')

    with open_store(tmp_path / 'v10.sqlite3') as store:
        assert all(not row.manual_author_history for row in store.saved_flight_snapshot().messages)
    with open_store(tmp_path / 'v11.sqlite3') as store:
        copied = next(row for row in store.saved_flight_snapshot().messages if row.id == entry.record.id)
        assert [event[1] for event in copied.manual_author_history] == ['Test Author', 'New Author']
    with CorrectionSession(workspace, ui_offset='+03:00') as session:
        row = next(row for row in session.projection().accepted if row.key == entry.key)
        assert row.record.effective_author_name == 'New Author'
        assert row.record.current_version.author_name == 'Source Author'
        updated = session.set_manual_author(row, None)
        row = next(row for row in updated.accepted if row.key == entry.key)
        assert row.record.effective_author_name == 'Source Author'
        assert [event[1] for event in row.record.manual_author_history] == ['Test Author', 'New Author', None]

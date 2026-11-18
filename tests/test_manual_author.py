from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton

from max_logistics_collector.desktop_workspace import DesktopSession
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.offline_desktop import make_window
from max_logistics_collector.offline_excel import prepare_export, write_export
from max_logistics_collector.storage import open_store
from max_logistics_collector.synthetic_demo import prepare_workspace


def test_manual_author_qt_search_excel_restart_and_backup(tmp_path):
    workspace = prepare_workspace(tmp_path / 'fixture')
    with DesktopSession(workspace) as session:
        session.store.enable_manual_authors(tmp_path / 'v10.sqlite3')

    app = QApplication.instance() or QApplication([])
    with CorrectionSession(workspace, ui_offset='+03:00') as session:
        original = session.projection()
        entry = original.accepted[0]
        auto = entry.record.current_version.author_name
        changed = session.set_manual_author(entry, '  Test Author  ')
        assert [row.number_text for row in changed.accepted] == [row.number_text for row in original.accepted]
        window = make_window(changed, session)
        window.search.setText('Test Author')
        assert window.tables[0].rowCount() == 1
        errors = []

        def edit():
            dialog = app.activeModalWidget()
            try:
                dialog.findChild(QPushButton, 'editManualAuthor').click()
                field = dialog.findChild(QLineEdit, 'manualAuthorName')
                field.setText('   ')
                assert not dialog.findChild(QPushButton, 'applyManualAuthor').isEnabled()
                field.setText('  New Author  ')
                dialog.findChild(QPushButton, 'applyManualAuthor').click()
            except BaseException as error:
                errors.append(error)
            finally:
                dialog.reject()

        QTimer.singleShot(0, edit)
        window.open_detail(0, 0)
        assert not errors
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
        assert row.record.current_version.author_name == auto
        updated = session.set_manual_author(row, None)
        row = next(row for row in updated.accepted if row.key == entry.key)
        assert row.record.effective_author_name == auto
        assert [event[1] for event in row.record.manual_author_history] == ['Test Author', 'New Author', None]

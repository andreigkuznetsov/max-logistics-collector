from PySide6.QtCore import Qt, QTimer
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



def test_backup_and_restore_refuse_invalid_manual_author_timestamp(tmp_path):
    from dataclasses import replace
    import hashlib
    import json
    import sqlite3
    from contextlib import closing
    from uuid import uuid4
    import pytest
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QTextEdit
    from max_logistics_collector import backup_catalog
    from max_logistics_collector.flight_corrections import project_snapshot
    from max_logistics_collector.restore_candidate import restore_preparation
    from max_logistics_collector.storage.errors import ManualAuthorTimestampError

    workspace = prepare_workspace(tmp_path / 'fixture')
    assert main(['--workspace', str(workspace), '--prepare-manual-authors', str(tmp_path / 'v10.sqlite3')]) == 0
    control = workspace / 'control'
    valid_id, invalid_id = str(uuid4()), str(uuid4())
    with CorrectionSession(workspace, ui_offset='+03:00') as session:
        entry = session.projection().accepted[0]
        session.set_manual_author(entry, 'Backup author')
        sid = session.store.storage_identity()['storage_id']
        session.store.publish_backup(valid_id)

    root = control / 'backups' / sid
    folder = root / valid_id
    digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    with restore_preparation(sid, profile_dir=control) as restore:
        selected = restore.inspect_backup(valid_id)
        good = restore.prepare_backup(selected, str(uuid4()), confirm_data_loss=True)
    with open_store(good.path) as store:
        projection = project_snapshot(store.saved_flight_snapshot(), ui_offset='+03:00')
    app = QApplication.instance() or QApplication([])
    window = make_window(projection)
    table = window.tables[0]
    row = next(i for i in range(table.rowCount())
               if table.item(i, 0).data(Qt.ItemDataRole.UserRole).key == entry.key)
    histories = []

    def read_history():
        dialog = app.activeModalWidget()
        try:
            histories.append(dialog.findChild(QTextEdit, 'decisionHistory').toPlainText())
        finally:
            dialog.reject()

    QTimer.singleShot(0, read_history)
    window.open_detail(0, row)
    window.close()
    assert histories and 'Автор указан' in histories[0] and 'Backup author' in histories[0]

    def corrupt(path):
        with closing(sqlite3.connect(path)) as db:
            db.execute("UPDATE manual_author_events SET recorded_at='garbage'")
            db.commit()

    index_path = root / 'index.json'
    index_before = index_path.read_bytes()
    # Corrupt after the managed gate opens so the test exercises publication.
    with CorrectionSession(workspace, ui_offset='+03:00') as session:
        corrupt(workspace / 'messages.sqlite3')
        with pytest.raises(ManualAuthorTimestampError, match='Некорректная дата и время'):
            session.store.publish_backup(invalid_id)
    assert index_path.read_bytes() == index_before
    assert not (root / invalid_id).exists()

    # Model an already published legacy backup with consistent file metadata.
    # Updating the file and manifest hashes forces the restore path to reach
    # semantic validation instead of rejecting an outer checksum first.
    database = folder / 'database.sqlite3'
    corrupt(database)
    manifest_path = folder / 'manifest.json'
    manifest = json.loads(manifest_path.read_bytes())
    manifest.update(sha256=digest(database), file_size=database.stat().st_size)
    manifest_path.write_bytes(backup_catalog._json(manifest))
    manifest_hash = digest(manifest_path)
    index = json.loads(index_before)
    index['latest']['manifest_sha256'] = manifest_hash
    index_path.write_bytes(backup_catalog._json(index))
    attempt = str(uuid4())
    with restore_preparation(sid, profile_dir=control) as restore:
        with pytest.raises(ManualAuthorTimestampError, match='Некорректная дата и время'):
            restore.prepare_backup(replace(selected, manifest_sha256=manifest_hash),
                                   attempt, confirm_data_loss=True)
    assert not (control / 'restore-candidates' / sid / attempt / 'ready.json').exists()


def test_qt_author_choice_close_keep_and_remove_with_or_without_source(tmp_path):
    config = chat_fixture()
    next(m for m in config['messages'] if m['id']=='A1').pop('author',None)
    workspace = prepare_workspace(tmp_path/'synthetic',config=config)
    assert main(['--workspace',str(workspace),'--prepare-manual-authors',str(tmp_path/'before.sqlite3')]) == 0
    app = QApplication.instance() or QApplication([])
    with CorrectionSession(workspace,ui_offset='+03:00') as session:
        def entry(key):
            return next(row for row in session.projection().accepted if row.key[-1]==key)
        known = entry('CORRECTED').record.current_version.author_name
        session.set_manual_author(entry('A1'),'Яна Лескова')
        session.set_manual_author(entry('CORRECTED'),'Илья Соснов')
        window = make_window(session.projection(),session)
        window.show()
        def inspect(key, action, expected, *, has_conflict=False):
            table = window.tables[0]
            row = next(i for i in range(table.rowCount())
                       if table.item(i,0).data(Qt.ItemDataRole.UserRole).key[-1]==key)
            errors=[]
            def ready():
                dialog=app.activeModalWidget()
                try:
                    label=dialog.findChild(QLabel,'messageAuthor').text()
                    assert expected in label
                    assert ('Автоматически считано:' in label)==has_conflict
                    options=[button for button in dialog.findChildren(QPushButton) if button.text()==action]
                    assert len(options)==1,(action,label)
                    options[0].click()
                except BaseException as error:
                    errors.append(error)
                finally:
                    if dialog.isVisible():
                        dialog.reject()
            QTimer.singleShot(0,ready)
            window.open_detail(0,row)
            assert not errors, errors
        inspect('CORRECTED','Закрыть','Илья Соснов',has_conflict=True)
        assert entry('CORRECTED').record.manual_author_name=='Илья Соснов'
        inspect('CORRECTED','Оставить ручное имя','Илья Соснов',has_conflict=True)
        assert entry('CORRECTED').record.manual_author_name=='Илья Соснов'
        inspect('CORRECTED','Использовать считанное имя','Илья Соснов',has_conflict=True)
        assert entry('CORRECTED').record.effective_author_name==known
        session.set_manual_author(entry('CORRECTED'),known)
        window.load_projection(session.projection())
        inspect('CORRECTED','Отменить указание',known)
        assert entry('CORRECTED').record.manual_author_name is None
        assert entry('CORRECTED').record.effective_author_name==known
        inspect('A1','Отменить указание','Яна Лескова')
        assert entry('A1').record.effective_author_name is None
        inspect('A1','Закрыть','Автор: не установлен')
        assert 'Автор неизвестен' in [window.tables[0].item(i,2).text()
                                      for i in range(window.tables[0].rowCount())]
        window.close()

from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QListWidget, QMessageBox, QPlainTextEdit, QPushButton

from max_logistics_collector import restore_activation
from max_logistics_collector.collection_workflow import CollectionSession
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.offline_desktop import main, make_window
from max_logistics_collector.synthetic_demo import prepare_workspace


def test_about_backup_cancel_failure_and_restore_in_normal_qt(tmp_path, monkeypatch):
    workspace = prepare_workspace(tmp_path/'fixture')
    assert main(['--workspace', str(workspace), '--prepare-manual-authors', str(tmp_path/'v10.sqlite3')]) == 0
    app = QApplication.instance() or QApplication([])
    original = workspace/'messages.sqlite3'
    controller = CorrectionSession(workspace, ui_offset='+03:00')
    row = controller.projection().accepted[0]
    controller.set_manual_author(row, 'Before backup')
    store = controller.store
    first = store.publish_backup(str(uuid4()))
    sid = store.storage_identity()['storage_id']
    window = make_window(controller.projection(), controller)
    window.show()
    failures = []

    def guarded(callback):
        def run():
            try:
                callback()
            except BaseException as error:
                failures.append(error)
                dialog = app.activeModalWidget()
                if dialog:
                    dialog.reject()
        return run

    def open_dialog(action):
        @guarded
        def about():
            dialog = app.activeModalWidget()
            assert dialog.objectName() == 'aboutApplication'
            QTimer.singleShot(10, guarded(action))
            dialog.findChild(QPushButton, 'openBackups').click()
            if dialog.isVisible():
                dialog.reject()

        QTimer.singleShot(10, about)
        window.findChild(QPushButton, 'openAbout').click()
        assert not failures, failures

    def check_one():
        dialog = app.activeModalWidget()
        assert 'только одна' in dialog.findChild(QLabel, 'backupAvailability').text()
        assert dialog.findChild(QListWidget, 'backupList').count() == 1
        dialog.reject()

    open_dialog(check_one)
    from max_logistics_collector.backup_display_state import last_data_change, moscow_time, restore_status
    assert restore_status(store) == 'Восстановление из копии не выполнялось'
    before_data_at = moscow_time(last_data_change(store._connection))
    from PySide6.QtGui import QDesktopServices
    folder = workspace/'control'/'backups'/sid
    path = folder/first.latest/'database.sqlite3'
    healthy = path.read_bytes()
    opened = []
    with monkeypatch.context() as patch:
        patch.setattr(QDesktopServices, 'openUrl', lambda url: opened.append(url.toLocalFile()))
        path.write_bytes(healthy+b'corrupt')
        def check_invalid():
            dialog = app.activeModalWidget()
            assert 'проверка не пройдена' in dialog.findChild(QListWidget, 'backupList').item(0).text()
            assert not dialog.findChild(QPushButton, 'restoreSelectedBackup').isEnabled()
            dialog.findChild(QPushButton, 'openBackupFolder').click()
            dialog.reject()
        try:
            open_dialog(check_invalid)
            assert [item.replace('/', '\\') for item in opened] == [str(folder)]
        finally:
            path.write_bytes(healthy)
    CollectionSession(store).retry_backup()
    row = next(r for r in controller.projection().accepted if r.key == row.key)
    controller.set_manual_author(row, 'After backup')
    def entry(key, group):
        return next(item for item in getattr(controller.projection(), group) if item.key[-1] == key)

    controller.undo(entry('CORRECTED', 'accepted'), 'Отмена тестового исправления', str(uuid4()))
    controller.apply(entry('CORRECTED', 'clarification'), '0711GOJMOI6', 'Тестовое исправление', str(uuid4()))
    controller.undo_exclusion(entry('EXCLUDED', 'excluded'), 'Отмена тестового исключения', str(uuid4()))
    controller.exclude(entry('EXCLUDED', 'accepted'), 'Тестовое исключение', str(uuid4()))
    from max_logistics_collector.backup_dialog import inspect_backups
    _, pair = inspect_backups(store)
    source_backup_time = pair[1].moscow_time
    assert moscow_time(pair[1].data_at) == before_data_at
    source_hash = sha256(original.read_bytes()).hexdigest()

    registration = workspace/'control/store.json'

    def restore_choice(answer, result_title=None, *, migrate=True):
        dialog = app.activeModalWidget()
        assert dialog.objectName() == 'backupCopies'
        choices = dialog.findChild(QListWidget, 'backupList')
        assert choices.count() == 2 and 'Москва' in choices.item(1).text()
        choices.setCurrentRow(1)
        date_label = choices.item(1).text().split('создана ',1)[1].split(' (Москва)')[0]

        from max_logistics_collector.managed import _load
        descriptor_before = registration.read_bytes()
        active = Path(_load(workspace/'control').active.path)
        database_before = active.read_bytes()

        @guarded
        def accept():
            box = app.activeModalWidget()
            assert isinstance(box, QDialog) and box.objectName() == 'confirmBackupRestore'
            buttons = {button.text(): button for button in box.findChildren(QPushButton)}
            assert buttons['Отмена'].isDefault()
            report = box.findChild(QPlainTextEdit, 'comparisonDetails')
            assert report.isReadOnly()
            buttons['Скопировать отчёт'].click()
            assert registration.read_bytes() == descriptor_before and active.read_bytes() == database_before
            warning = 'Прежняя версия программы не сможет открыть обновлённую регистрацию.'
            assert any(warning in label.text() for label in box.findChildren(QLabel)) == migrate
            action = 'Обновить формат и восстановить' if migrate else 'Восстановить'
            assert action in buttons
            assert app.activeModalWidget() is box
            assert box.findChild(QLabel, 'comparisonCopyFeedback').text() == 'Отчёт скопирован.'
            text = app.clipboard().text()
            for label in (date_label, 'Последнее изменение текущих данных', 'Копия создана',
                          'Данные в копии обновлены', 'Сообщения только в текущей БД'):
                assert label in text
            if migrate:
                for label in ('Автор указан вручную', 'After backup', 'Номер рейса исправлен', '0711GOJMOI6',
                              'Исправление номера отменено', 'Сообщение исключено', 'Исключение отменено'):
                    assert label in text
            assert 'Выбранная копия: Предыдущая\n' in text
            assert 'ID:' not in report.toPlainText()
            assert not migrate or 'ID:' in text
            assert 'После восстановления не будут отображаться' not in report.toPlainText()
            option = action if answer == QMessageBox.StandardButton.Yes else 'Отмена'
            if answer == QMessageBox.StandardButton.Yes:
                @guarded
                def verify_result():
                    notice = app.activeModalWidget()
                    assert notice.windowTitle() == result_title
                    if result_title == 'Восстановление завершено':
                        assert 'Перезапустите приложение' in notice.text()
                    notice.accept()

                @guarded
                def result():
                    notice = app.activeModalWidget()
                    if result_title == 'Восстановление не выполнено':
                        assert notice.windowTitle() == 'Незавершённое восстановление'
                        QTimer.singleShot(100, verify_result)
                        notice.button(QMessageBox.StandardButton.Yes).click()
                    else:
                        verify_result()

                QTimer.singleShot(100, result)
            buttons[option].click()

        QTimer.singleShot(10, accept)
        dialog.findChild(QPushButton, 'restoreSelectedBackup').click()
        if dialog.isVisible():
            dialog.reject()

    original_registration = registration.read_bytes()
    open_dialog(lambda: restore_choice(QMessageBox.StandardButton.No))
    assert controller.active_database == original and not controller.closed
    assert sha256(original.read_bytes()).hexdigest() == source_hash
    assert registration.read_bytes() == original_registration

    open_dialog(lambda: restore_choice(QMessageBox.StandardButton.Yes, 'Восстановление завершено'))
    app.processEvents()
    assert not window.isVisible()
    with CorrectionSession(workspace, ui_offset='+03:00') as restored:
        assert restored.active_database != original
        status = 'Восстановлена из копии от ' + source_backup_time
        assert restore_status(restored.store) == status
        assert moscow_time(last_data_change(restored.store._connection)) == before_data_at
        restarted = make_window(restored.projection(), restored)
        restarted.show()
        restarted.search.setText('Before backup')
        assert restarted.tables[0].rowCount() == 1
        restarted.search.setText('After backup')
        assert restarted.tables[0].rowCount() == 0
        restarted.close()
        row=next(r for r in restored.projection().accepted if r.key[-1]=='A1')
        from datetime import UTC, datetime
        from max_logistics_collector.storage import sqlite
        monkeypatch.setattr(sqlite, '_now_utc', lambda: datetime(2031,1,1,tzinfo=UTC))
        restored.set_manual_author(row,'Updated after restore')
        assert moscow_time(last_data_change(restored.store._connection)) == '01.01.2031 03:00:00'
        assert restore_status(restored.store) == status
    from max_logistics_collector.managed import _load
    controller = CorrectionSession(workspace, ui_offset='+03:00')
    assert _load(workspace/'control').format == 2
    window = make_window(controller.projection(), controller)
    window.show()
    v2_registration = registration.read_bytes()
    active_v2 = controller.active_database
    v2_bytes = active_v2.read_bytes()
    open_dialog(lambda: restore_choice(QMessageBox.StandardButton.No, migrate=False))
    assert registration.read_bytes() == v2_registration and active_v2.read_bytes() == v2_bytes
    publish = restore_activation._publish
    # Raise after an actual pending transition, only on the intended activation.
    def fault(owner, value, previous):
        if value.phase == 'active' and value.active.path != str(active_v2):
            raise OSError('synthetic activation fault')
        return publish(owner, value, previous)

    with monkeypatch.context() as patch:
        patch.setattr(restore_activation, '_publish', fault)
        open_dialog(lambda: restore_choice(QMessageBox.StandardButton.Yes, 'Восстановление не выполнено', migrate=False))
    assert window._reopened_controller.active_database == active_v2
    assert active_v2.read_bytes() == v2_bytes
    open_dialog(lambda: restore_choice(QMessageBox.StandardButton.Yes, 'Восстановление завершено', migrate=False))
    app.processEvents()
    assert not window.isVisible()
    assert _load(workspace/'control').format == 2
    with CorrectionSession(workspace, ui_offset='+03:00') as restored_v2:
        assert restored_v2.active_database != active_v2
        assert restore_status(restored_v2.store) == status
    assert sha256(original.read_bytes()).hexdigest() == source_hash



def test_restore_refuses_changed_registration_before_preparing(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from types import SimpleNamespace
    from max_logistics_collector import backup_dialog

    choice = backup_dialog.BackupChoice('chosen', 'manifest', '2026-11-18T00:00:00Z', True)
    expected = {'generation': 1, 'active': {'path': 'original'}}
    inspected = []
    prepared = []

    class Restore:
        def inspect_backup(self, bid):
            inspected.append(bid)
            return SimpleNamespace(expected_descriptor={'generation': 2, 'active': {'path': 'other'}},
                                   manifest_sha256=choice.manifest_sha256, created_at=choice.created_at)

        def prepare_backup(self, *args, **kwargs):
            prepared.append(True)

    @contextmanager
    def open_restore(*args, **kwargs):
        yield Restore()

    monkeypatch.setattr(backup_dialog, 'restore_preparation', open_restore)
    assert backup_dialog.restore_selected(tmp_path, 'sid', tmp_path/'original', choice,
        expected, migrate=True, confirm_cancel=lambda: False) == 'unavailable'
    assert inspected == ['chosen'] and not prepared



def test_pending_restore_is_not_cancelled_without_separate_consent(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from types import SimpleNamespace
    from max_logistics_collector import backup_dialog

    expected = {'generation': 1}
    choice = backup_dialog.BackupChoice('chosen', 'manifest', '2026-11-18T00:00:00Z', True)

    class Restore:
        def inspect_backup(self, bid):
            return SimpleNamespace(expected_descriptor=expected, manifest_sha256='manifest',
                                   created_at=choice.created_at)

        def prepare_backup(self, *args, **kwargs):
            return SimpleNamespace(attempt_id='attempt', report_sha256='ready')

    @contextmanager
    def open_restore(*args, **kwargs):
        yield Restore()

    def activation(*args, **kwargs):
        raise OSError('synthetic fault after pending')

    cancelled = []
    monkeypatch.setattr(backup_dialog, 'restore_preparation', open_restore)
    monkeypatch.setattr(backup_dialog, 'activate_candidate', activation)
    monkeypatch.setattr(backup_dialog, 'activation_status', lambda *a, **k: SimpleNamespace(state='pending'))
    monkeypatch.setattr(backup_dialog, 'cancel_activation', lambda *a, **k: cancelled.append(True))
    assert backup_dialog.restore_selected(tmp_path, 'sid', tmp_path/'original', choice,
        expected, migrate=True, confirm_cancel=lambda: False) == 'pending'
    assert not cancelled

def test_comparison_copies_scrolled_rows_and_unknown_result(tmp_path):
    from dataclasses import replace
    from datetime import UTC, datetime
    from max_logistics_collector.backup_comparison import differences
    from max_logistics_collector.backup_dialog import BackupChoice, confirm_comparison
    from max_logistics_collector.refresh_sources import SyntheticSource
    from max_logistics_collector.storage import open_store
    from max_logistics_collector.synthetic_demo import chat_fixture

    now = datetime(2026, 11, 19, tzinfo=UTC)
    source = SyntheticSource(chat_fixture())
    with (open_store(tmp_path/'current.sqlite3', create=True, clock=lambda: now) as current,
          open_store(tmp_path/'copy.sqlite3', create=True, clock=lambda: now) as copied):
        def populate(store, changed, other_ids):
            run = store.start_run(source.scope, 'browser')
            for key, text in [('both', changed), *other_ids]:
                record = dict(id=key, created_at='2026-11-15T23:15:00-02:00',
                              text=text, author='Синтетический автор')
                observation = source.observation(record, now)
                if key.startswith('current-'):
                    reading = replace(observation.message_time, value='2026-11-15T23:15', zone=None)
                    observation = replace(observation, message_time=reading)
                store.observe(run, key, observation)
            store.finish_run(run, 'succeeded')

        populate(current, '1511GOJMOI1 текущая версия',
                 [(f'current-{i:02}', '1511GOJMOI2 Только сейчас') for i in range(70)])
        populate(copied, '1511GOJMOI1 версия копии', [('copy-only', '1511GOJMOI3 Только в копии')])
        unknown_zone = differences(current._connection, copied._connection)
        assert 'часть дат неизвестна' in unknown_zone.date_summary
        comparison = differences(current._connection, copied._connection, ui_offset='-02:00')
        assert comparison.counts == (70, 1, 1, 0, 0)
        assert comparison.date_summary.endswith('16.11.2026')
        assert '16.11.2026 04:15 | Автор' in comparison.details
        same = differences(current._connection, current._connection)
        assert same.details == same.report_details == 'Различий нет.'

    app = QApplication.instance() or QApplication([])
    errors = []
    choice = BackupChoice('synthetic-copy', 'digest', now.isoformat(), True, now.isoformat(), 'previous')
    for result in (comparison, None):
        def check():
            dialog = app.activeModalWidget()
            try:
                report = dialog.findChild(QPlainTextEdit, 'comparisonDetails')
                buttons = {button.text(): button for button in dialog.findChildren(QPushButton)}
                assert buttons['Отмена'].isDefault()
                if result is not None:
                    assert report.verticalScrollBar().maximum() > 0
                    assert report.verticalScrollBar().value() == 0
                buttons['Скопировать отчёт'].click()
                assert app.activeModalWidget() is dialog
                copied_report = app.clipboard().text()
                assert 'Выбранная копия: Предыдущая\n' in copied_report
                assert 'synthetic-copy' not in copied_report
                assert 'ID:' not in report.toPlainText()
                if result is not None:
                    assert 'После восстановления не будут отображаться (70)' in report.toPlainText()
                    assert 'Ручные решения только' not in report.toPlainText()
                    assert 'current-69' not in report.toPlainText()
                    for value in ('current-69', 'copy-only', 'текущая версия', 'версия копии',
                                  '16.11.2026', 'Синтетический автор', '1511GOJMOI3'):
                        assert value in copied_report
                else:
                    assert 'Сравнение не выполнено' in copied_report
            except BaseException as error:
                errors.append(error)
            finally:
                dialog.reject()

        QTimer.singleShot(20, check)
        assert not confirm_comparison(None, choice, now.isoformat(), result)
        assert not errors, errors

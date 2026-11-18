from hashlib import sha256
from uuid import uuid4

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QLabel, QListWidget, QMessageBox, QPushButton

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
    from max_logistics_collector.backup_dialog import inspect_backups
    _, pair = inspect_backups(store)
    source_backup_time = pair[1].moscow_time
    assert moscow_time(pair[1].data_at) == before_data_at
    source_hash = sha256(original.read_bytes()).hexdigest()

    def restore_choice(answer, result_title=None, *, approve_format=True):
        dialog = app.activeModalWidget()
        assert dialog.objectName() == 'backupCopies'
        choices = dialog.findChild(QListWidget, 'backupList')
        assert choices.count() == 2 and 'Москва' in choices.item(1).text()
        choices.setCurrentRow(1)
        date_label = choices.item(1).text().split('создана ',1)[1].split(' (Москва)')[0]

        @guarded
        def accept():
            box = app.activeModalWidget()
            assert isinstance(box, QMessageBox)
            assert date_label in box.text()
            assert all(label in box.text() for label in ('Последнее изменение текущих данных',
                                                         'Копия создана', 'Данные в копии обновлены'))
            buttons = {button.text(): button for button in box.buttons()}
            assert box.defaultButton() is buttons['Отмена']
            assert 'Сообщения только в текущей БД' in box.text()
            option = 'Восстановить' if answer == QMessageBox.StandardButton.Yes else 'Отмена'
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

                @guarded
                def format_consent():
                    migration = app.activeModalWidget()
                    assert migration.windowTitle() == 'Обновление формата регистрации'
                    if approve_format:
                        QTimer.singleShot(100, result)
                    option = QMessageBox.StandardButton.Yes if approve_format else QMessageBox.StandardButton.No
                    migration.button(option).click()

                from max_logistics_collector.managed import _load
                if _load(workspace/'control').format == 1:
                    QTimer.singleShot(100, format_consent)
                else:
                    QTimer.singleShot(100, result)
            buttons[option].click()

        QTimer.singleShot(10, accept)
        dialog.findChild(QPushButton, 'restoreSelectedBackup').click()
        if dialog.isVisible():
            dialog.reject()

    open_dialog(lambda: restore_choice(QMessageBox.StandardButton.No))
    assert controller.active_database == original and not controller.closed
    assert sha256(original.read_bytes()).hexdigest() == source_hash

    registration = workspace/'control/store.json'
    original_registration = registration.read_bytes()
    open_dialog(lambda: restore_choice(QMessageBox.StandardButton.Yes, approve_format=False))
    assert registration.read_bytes() == original_registration and not controller.closed

    publish = restore_activation._publish
    # Raise after an actual pending transition, only on the intended activation.
    def fault(owner, value, previous):
        if value.phase == 'active' and value.active.path != str(original):
            raise OSError('synthetic activation fault')
        return publish(owner, value, previous)

    with monkeypatch.context() as patch:
        patch.setattr(restore_activation, '_publish', fault)
        open_dialog(lambda: restore_choice(QMessageBox.StandardButton.Yes, 'Восстановление не выполнено'))
    assert window._reopened_controller.active_database == original
    assert sha256(original.read_bytes()).hexdigest() == source_hash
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

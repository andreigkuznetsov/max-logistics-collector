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
    source_hash = sha256(original.read_bytes()).hexdigest()

    def restore_choice(answer, result_title=None):
        dialog = app.activeModalWidget()
        assert dialog.objectName() == 'backupCopies'
        choices = dialog.findChild(QListWidget, 'backupList')
        assert choices.count() == 2 and 'Москва' in choices.item(1).text()
        choices.setCurrentRow(1)
        date_label = choices.item(1).text().split(' (Москва)')[0]

        @guarded
        def accept():
            box = app.activeModalWidget()
            assert isinstance(box, QMessageBox)
            assert date_label in box.text() and 'Изменения после' in box.text()
            if result_title:
                @guarded
                def result():
                    notice = app.activeModalWidget()
                    assert notice.windowTitle() == result_title
                    if result_title == 'Восстановление завершено':
                        assert 'Перезапустите приложение' in notice.text()
                    notice.accept()
                QTimer.singleShot(100, result)
            box.button(answer).click()

        QTimer.singleShot(10, accept)
        dialog.findChild(QPushButton, 'restoreSelectedBackup').click()
        if dialog.isVisible():
            dialog.reject()

    open_dialog(lambda: restore_choice(QMessageBox.StandardButton.No))
    assert controller.active_database == original and not controller.closed
    assert sha256(original.read_bytes()).hexdigest() == source_hash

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
        restarted = make_window(restored.projection(), restored)
        restarted.show()
        restarted.search.setText('Before backup')
        assert restarted.tables[0].rowCount() == 1
        restarted.search.setText('After backup')
        assert restarted.tables[0].rowCount() == 0
        restarted.close()
    assert sha256(original.read_bytes()).hexdigest() == source_hash

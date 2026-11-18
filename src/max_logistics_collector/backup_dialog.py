"""Published backup selection and explicit managed restoration in Qt."""

from dataclasses import asdict, dataclass
from pathlib import Path
from uuid import uuid4

from . import backup, backup_catalog as catalog
from .backup_display_state import last_data_change, moscow_time, restore_status
from .backup_comparison import differences
from .managed import _load as load_registration
from .restore_activation import activate_candidate, activation_status, cancel_activation
from .restore_candidate import restore_preparation


@dataclass(frozen=True)
class BackupChoice:
    backup_id: str
    manifest_sha256: str
    created_at: str
    verified: bool
    data_at: str | None = None
    slot: str = ''

    @property
    def moscow_time(self):
        return moscow_time(self.created_at)


def inspect_backups(store):
    owner, root, deadline = catalog._context(store, 30, read_only=True)
    if not root.exists() or not (root/'index.json').exists():
        return root, ()
    index = catalog._read(store, owner, root, deadline, metadata_only=True)
    choices = []
    for slot in ('latest', 'previous'):
        ref = index[slot]
        if ref is None:
            continue
        folder = root/ref['backup_id']
        manifest, _ = catalog._load(folder/'manifest.json')
        try:
            catalog._validate_attempt(store, owner, folder, deadline, ref)
        except Exception:
            verified = False
        else:
            verified = True
        data_at = None
        if verified:
            try:
                with backup._owned_connection(owner,folder/'database.sqlite3','ro',deadline) as copy:
                    data_at = last_data_change(copy)
            except Exception:
                data_at = None
        choices.append(BackupChoice(ref['backup_id'], ref['manifest_sha256'], manifest['created_at'],
                                    verified, data_at, slot))
    return root, tuple(choices)


def restore_selected(workspace, sid, previous, choice, expected, *, migrate, confirm_cancel):
    """Resolve the actual outcome, including a lost response during activation."""
    control = workspace/'control'
    operation = str(uuid4())
    candidate = None
    try:
        with restore_preparation(sid, profile_dir=control) as restore:
            fresh = restore.inspect_backup(choice.backup_id)
            if fresh.expected_descriptor != expected:
                return 'unavailable'
            if (fresh.manifest_sha256, fresh.created_at) != (choice.manifest_sha256, choice.created_at):
                return 'unchanged'
            candidate = restore.prepare_backup(fresh, str(uuid4()), confirm_data_loss=True)
        result = activate_candidate(sid, candidate.attempt_id, operation, candidate.report_sha256,
                                    confirm_restore=True, confirm_format_migration=migrate, profile_dir=control)
        if result.state == 'active':
            return 'restored'
    except Exception:
        pass
    if candidate is not None:
        try:
            if activation_status(sid, operation, profile_dir=control).state == 'pending':
                if not confirm_cancel():
                    return 'pending'
                cancel_activation(sid, operation, confirm_cancel=True, profile_dir=control)
        except Exception:
            pass
    try:
        registration = load_registration(control)
        if registration.storage_id == sid and registration.phase == 'active':
            active = Path(registration.active.path)
            if active == previous:
                return 'unchanged'
            if candidate is not None and active == candidate.path:
                return 'restored'
    except Exception:
        pass
    return 'unavailable'


def make_backup_dialog(parent, store, restore, *, ui_offset=None):
    from PySide6.QtCore import Qt, QUrl
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QListWidget, QPushButton, QVBoxLayout, QMessageBox

    expected = asdict(store._owner._descriptor)
    dialog = QDialog(parent)
    dialog.setObjectName('backupCopies')
    dialog.setWindowTitle('Резервные копии')
    dialog.resize(760, 365)
    layout = QVBoxLayout(dialog)
    status = QLabel(restore_status(store));status.setObjectName('backupRestoreStatus')
    layout.addWidget(status)
    current_at = last_data_change(store._connection)
    changed = QLabel('Последнее изменение данных: ' + moscow_time(current_at) + ' (Москва)')
    changed.setObjectName('backupCurrentDataTime')
    layout.addWidget(changed)
    label = QLabel()
    label.setObjectName('backupAvailability')
    label.setWordWrap(True)
    layout.addWidget(label)
    rows = QListWidget()
    rows.setObjectName('backupList')
    layout.addWidget(rows)

    try:
        folder, choices = inspect_backups(store)
    except Exception:
        folder, choices = None, ()
        label.setText('Не удалось прочитать или проверить каталог резервных копий.')
    else:
        count = sum(choice.verified for choice in choices)
        label.setText({0:'Проверенных резервных копий нет.',
                       1:'Доступна только одна проверенная резервная копия.',
                       2:'Доступны две проверенные резервные копии.'}[count])
        for choice in choices:
            slot = slot_name(choice)
            rows.addItem(slot + ': создана ' + choice.moscow_time + ' (Москва) - ' +
                         ('проверена' if choice.verified else 'проверка не пройдена') +
                         '\nДанные в копии обновлены: ' + moscow_time(choice.data_at) + ' (Москва)')

    actions = QHBoxLayout()
    layout.addLayout(actions)
    show = QPushButton('Открыть папку с копиями')
    show.setObjectName('openBackupFolder')
    show.setEnabled(folder is not None and folder.is_dir())
    if folder is not None:
        show.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))))
    actions.addWidget(show)
    choose = QPushButton('Восстановить из выбранной копии…')
    choose.setObjectName('restoreSelectedBackup')
    actions.addWidget(choose)
    close = QPushButton('Закрыть')
    close.clicked.connect(dialog.reject)
    actions.addWidget(close)

    def selected(index):
        choose.setEnabled(0 <= index < len(choices) and choices[index].verified)
    rows.currentRowChanged.connect(selected)
    if choices:
        rows.setCurrentRow(0)
    selected(rows.currentRow())

    def confirm():
        index = rows.currentRow()
        if index < 0 or not choices[index].verified:
            return
        choice = choices[index]
        comparison = None
        current_snapshot_at = current_at
        try:
            owner, _, deadline = catalog._context(store, 30, read_only=True)
            folder_for_choice = folder / choice.backup_id
            catalog._validate_attempt(store, owner, folder_for_choice, deadline,
                                      {'backup_id': choice.backup_id, 'manifest_sha256': choice.manifest_sha256})
            with (backup._owned_connection(owner, folder_for_choice/'database.sqlite3', 'ro', deadline) as copy,
                  backup._source_snapshot(store, deadline) as current):
                current_snapshot_at = last_data_change(current)
                comparison = differences(current, copy, ui_offset=ui_offset)
        except Exception:
            pass
        if not confirm_comparison(dialog, choice, current_snapshot_at, comparison):
            return
        migrate = expected['format'] == 1
        if migrate and QMessageBox.question(
                dialog, 'Обновление формата регистрации',
                'Для активации нужно обновить формат регистрации БД с v1 до v2. '
                'Прежняя версия программы не сможет открыть эту регистрацию. Продолжить?',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        def confirm_cancel():
            return QMessageBox.question(
                dialog, 'Незавершённое восстановление',
                'Активация не завершилась. Отменить переключение и сохранить текущую БД активной?',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes

        result = restore(choice, expected, migrate=migrate, confirm_cancel=confirm_cancel)
        if result == 'restored':
            QMessageBox.information(dialog, 'Восстановление завершено',
                                    'Перезапустите приложение, чтобы открыть восстановленную БД.')
            dialog.accept()
        elif result == 'unchanged':
            QMessageBox.warning(dialog, 'Восстановление не выполнено',
                                'Текущая БД сохранена. Заново откройте список и проверьте выбранную копию.')
            dialog.reject()
        elif result == 'pending':
            QMessageBox.warning(dialog, 'Восстановление ожидает решения',
                                'Прежний файл БД сохранён. Переключение не завершено. '
                                'Перед открытием приложения завершите или отмените операцию восстановления.')
            dialog.accept()
        else:
            QMessageBox.warning(dialog, 'Состояние восстановления требует проверки',
                                'Не удалось подтвердить активную БД. Приложение будет закрыто. '
                                'Уточните состояние восстановления перед следующей попыткой.')
            dialog.accept()
    choose.clicked.connect(confirm)
    return dialog


def slot_name(choice):
    return 'Последняя' if choice.slot == 'latest' else 'Предыдущая'


def confirm_comparison(parent, choice, current_at, comparison):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (
        QApplication, QDialog, QDialogButtonBox, QGroupBox, QLabel, QPlainTextEdit, QVBoxLayout,
    )

    box = QDialog(parent)
    box.setObjectName('confirmBackupRestore')
    box.setWindowTitle('Подтверждение восстановления')
    box.resize(810, 630)
    layout = QVBoxLayout(box)
    summary = (
        f'Выбранная копия: {slot_name(choice)}\n'
        f'Копия создана: {choice.moscow_time}\n'
        f'Последнее изменение текущих данных: {moscow_time(current_at)}\n'
        f'Данные в копии обновлены: {moscow_time(choice.data_at)}\n'
        'Время указано по Москве.'
    )
    if comparison is None:
        summary += '\n\nСравнение не выполнено. Точные различия и даты повторного сбора неизвестны.'
        details = report_details = 'Подробности сравнения недоступны.'
    else:
        missing, returned, changed, current_only, copy_only = comparison.counts
        summary += (
            f'\n\nСообщения только в текущей БД: {missing}, только в копии: {returned}, '
            f'с разной последней версией: {changed}.\n'
            f'Ручные решения только в текущей БД: {current_only}, только в копии: {copy_only}.\n'
            + comparison.date_summary
        )
        details = comparison.details
        report_details = comparison.report_details
    guidance = (
        'После восстановления откроются данные выбранной копии. Можно повторно собрать сообщения '
        'за указанные даты отправки и сверить результат со списком. Сообщения, которых больше нет '
        'в доступной истории MAX, могут не вернуться. Ручные решения, отсутствующие в копии, '
        'повторный сбор не восстановит.'
    )

    def label(value):
        widget = QLabel(value)
        widget.setTextFormat(Qt.TextFormat.PlainText)
        widget.setWordWrap(True)
        widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        return widget

    layout.addWidget(label(summary))
    group = QGroupBox('Подробности сравнения')
    body = QVBoxLayout(group)
    report = QPlainTextEdit()
    report.setObjectName('comparisonDetails')
    report.setReadOnly(True)
    report.setPlainText(details)
    body.addWidget(report)
    layout.addWidget(group, 1)
    layout.addWidget(label(guidance))
    feedback = label('')
    feedback.setObjectName('comparisonCopyFeedback')
    layout.addWidget(feedback)
    buttons = QDialogButtonBox()
    copy = buttons.addButton('Скопировать отчёт', QDialogButtonBox.ButtonRole.ActionRole)
    apply = buttons.addButton('Восстановить', QDialogButtonBox.ButtonRole.AcceptRole)
    cancel = buttons.addButton('Отмена', QDialogButtonBox.ButtonRole.RejectRole)
    copy.setAutoDefault(False)
    apply.setAutoDefault(False)
    cancel.setDefault(True)
    cancel.setFocus()

    def copy_report():
        QApplication.clipboard().setText(summary + '\n\nПодробности сравнения\n' + report_details + '\n\n' + guidance)
        feedback.setText('Отчёт скопирован.')

    copy.clicked.connect(copy_report)
    buttons.accepted.connect(box.accept)
    buttons.rejected.connect(box.reject)
    layout.addWidget(buttons)
    return box.exec() == QDialog.DialogCode.Accepted

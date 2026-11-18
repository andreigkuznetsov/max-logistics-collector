"""Manual author actions in the message details dialog."""


def make_author_dialog(parent, name, save):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QLineEdit, QVBoxLayout

    dialog = QDialog(parent)
    dialog.setObjectName('manualAuthorDialog')
    dialog.setWindowTitle('Изменить имя автора' if name else 'Указать автора')
    dialog.resize(440, dialog.sizeHint().height())
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel('Имя автора'))
    editor = QLineEdit(name or '')
    editor.setObjectName('manualAuthorName')
    layout.addWidget(editor)
    error = QLabel()
    error.setStyleSheet('color: #a82b26')
    error.setWordWrap(True)
    error.hide()
    layout.addWidget(error)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel)
    apply = buttons.button(QDialogButtonBox.StandardButton.Apply)
    apply.setObjectName('applyManualAuthor')
    apply.setText('Применить')
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('Отмена')
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons, alignment=Qt.AlignmentFlag.AlignRight)

    def validate():
        valid = bool(editor.text().strip())
        editor.setStyleSheet('' if valid else 'border: 1px solid #a82b26;')
        apply.setEnabled(valid)

    def confirm():
        if save(editor.text()):
            dialog.accept()
        else:
            error.setText('Не удалось сохранить имя. Откройте подробности заново.')
            error.show()

    editor.textChanged.connect(validate)
    apply.clicked.connect(confirm)
    editor.setFocus()
    validate()
    return dialog


def add_author_controls(dialog, row, layout, entry, controller, refreshed, conflict):
    from PySide6.QtWidgets import QLabel, QPushButton

    manual = entry.record.manual_author_name
    error = QLabel()
    error.setStyleSheet('color: #a82b26')
    error.hide()

    def save(name):
        try:
            refreshed(controller.set_manual_author(entry, name))
        except Exception:
            return False
        return True

    def edit_author():
        if make_author_dialog(dialog, manual, save).exec():
            dialog.accept()

    edit = QPushButton('Изменить имя' if manual else 'Указать автора')
    edit.setObjectName('editManualAuthor')
    edit.clicked.connect(edit_author)
    row.addWidget(edit)
    if manual:
        cancel = QPushButton('Использовать считанное имя' if conflict else 'Отменить указание')
        cancel.setObjectName('cancelManualAuthor')
        def cancel_author():
            if save(None):
                dialog.accept()
            else:
                error.setText('Не удалось отменить указание. Откройте подробности заново.')
                error.show()
        cancel.clicked.connect(cancel_author)
        row.addWidget(cancel)
    if conflict:
        keep = QPushButton('Оставить ручное имя')
        keep.clicked.connect(dialog.accept)
        row.addWidget(keep)
    layout.addWidget(error)

"""Controls shared by the details view on all three tabs."""


def add_author_controls(dialog, layout, entry, controller, refreshed, conflict):
    from PySide6.QtWidgets import QLabel, QLineEdit, QPushButton

    record = entry.record
    manual = record.manual_author_name
    if record.manual_author_history:
        history = QLabel()
        from PySide6.QtCore import Qt
        history.setTextFormat(Qt.TextFormat.PlainText)
        history.setWordWrap(True)
        history.setText('\n'.join(
            stamp + ' · ' + (name if name is not None else 'Ручное указание отменено')
            for _, name, stamp in record.manual_author_history
        ))
        layout.addWidget(history)

    error = QLabel()
    error.setStyleSheet('color: #a82b26')

    def save(name):
        try:
            refreshed(controller.set_manual_author(entry, name))
        except Exception:
            error.setText('Не удалось сохранить имя. Откройте подробности заново.')
            return
        dialog.accept()

    editor = QLineEdit(manual or '')
    editor.setObjectName('manualAuthorName')
    editor.setPlaceholderText('Имя автора')
    editor.hide()
    apply = QPushButton('Сохранить имя')
    apply.setObjectName('applyManualAuthor')
    apply.hide()

    def validate():
        valid = bool(editor.text().strip())
        editor.setStyleSheet('' if valid else 'border: 1px solid #a82b26;')
        apply.setEnabled(valid)

    editor.textChanged.connect(validate)
    apply.clicked.connect(lambda: save(editor.text()))
    edit = QPushButton('Изменить ручное имя' if manual else 'Указать автора')
    edit.setObjectName('editManualAuthor')

    def start():
        editor.show()
        apply.show()
        validate()
        editor.setFocus()

    edit.clicked.connect(start)
    layout.addWidget(edit)
    layout.addWidget(editor)
    layout.addWidget(apply)
    if manual:
        cancel = QPushButton('Использовать автоматически считанное' if conflict else 'Отменить ручное указание')
        cancel.setObjectName('cancelManualAuthor')
        cancel.clicked.connect(lambda: save(None))
        layout.addWidget(cancel)
    if conflict:
        keep = QPushButton('Оставить ручное имя')
        keep.clicked.connect(dialog.accept)
        layout.addWidget(keep)
    layout.addWidget(error)

"""Manual author actions in the message details dialog."""


def make_author_dialog(parent, name, save, *, suggestions=()):
    from PySide6.QtCore import Qt,QObject,QEvent
    from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QLineEdit, QVBoxLayout, QCompleter

    dialog = QDialog(parent)
    dialog.setObjectName('manualAuthorDialog')
    dialog.setWindowTitle('Изменить имя автора' if name else 'Указать автора')
    dialog.resize(440, dialog.sizeHint().height())
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel('Имя автора'))
    class AuthorEditor(QLineEdit):
        def keyPressEvent(self,event):
            # QCompleter handles popup selection before this handler. Any
            # remaining Enter belongs to the field, never the dialog's Apply.
            if event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter):
                self.choose_completion()
                event.accept();return
            super().keyPressEvent(event)
        def choose_completion(self):
            completer=self.completer()
            if completer is None or not completer.popup().isVisible():return False
            index=completer.popup().currentIndex()
            if not index.isValid():index=completer.completionModel().index(0,0)
            if index.isValid():self.setText(index.data())
            completer.popup().hide()
            return True
    editor = AuthorEditor(name or '')
    from .author_suggestions import unique_author_names
    class NamesCompleter(QCompleter):
        def splitPath(self,text):
            text=text.strip()
            return [text if sum(not c.isspace() for c in text)>=2 else chr(0)]
    completer=NamesCompleter(list(unique_author_names(suggestions)),editor)
    completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
    completer.setFilterMode(Qt.MatchFlag.MatchContains)
    completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
    editor.setCompleter(completer)
    editor.setPlaceholderText('Введите имя или выберите подсказку')
    editor.setObjectName('manualAuthorName')
    layout.addWidget(editor)
    error = QLabel()
    error.setStyleSheet('color: #a82b26')
    error.setWordWrap(True)
    error.hide()
    layout.addWidget(error)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel)
    apply = buttons.button(QDialogButtonBox.StandardButton.Apply)
    for button in buttons.buttons():button.setAutoDefault(False)
    apply.setObjectName('applyManualAuthor')
    apply.setText('Применить')
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('Отмена')
    class AuthorKeys(QObject):
        def eventFilter(self,watched,event):
            if event.type()==QEvent.Type.KeyPress:
                if event.key()==Qt.Key.Key_Escape:
                    completer.popup().hide();dialog.reject();event.accept();return True
                if watched in buttons.buttons() and event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter):
                    if not editor.choose_completion() and watched.isEnabled():watched.click()
                    event.accept();return True
            return super().eventFilter(watched,event)
    dialog._author_keys=AuthorKeys(dialog)
    for target in (editor,completer.popup(),*buttons.buttons()):target.installEventFilter(dialog._author_keys)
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
        if make_author_dialog(dialog, manual, save,suggestions=controller.author_suggestions()).exec():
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

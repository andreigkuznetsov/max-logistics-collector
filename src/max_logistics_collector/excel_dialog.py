"""Qt save/confirm workflow over an isolated snapshot, independent of UI filters."""
from pathlib import Path
from datetime import datetime

from .reveal_file import reveal_file


def suggested_name():
    return datetime.now().astimezone().strftime('%Y-%m-%d_%H-%M-%S_Статистика_некачественная_загрузка.xlsx')


def _open_saved_folder(path):
    from PySide6.QtCore import QThread,QEventLoop
    class Reveal(QThread):
        error=None
        def run(self):
            try:reveal_file(path)
            except Exception as exc:self.error=exc
    worker=Reveal();loop=QEventLoop();worker.finished.connect(loop.quit)
    worker.start();loop.exec();worker.wait()
    if worker.error is not None:raise worker.error


def saved_notice_text(path,period=None,note=None):
    lines=['Книга сохранена:',str(path),'','Данные по выгрузке:']
    if period:
        lines.extend(['Даты рейса: с '+period[0].strftime('%d.%m.%Y')+' по '+period[1].strftime('%d.%m.%Y')+' включительно',
            'Принятые нарушения и общая сводка - по датам рейса',
            'Нарушения на уточнении и исключенные нарушения - в полном объеме без привязки к датам рейса'])
    else:lines.extend(['Даты рейса: без ограничения','Все нарушения и общая сводка - в полном объеме'])
    if note:lines.extend(['',note])
    return '\n'.join(lines)


def make_saved_notice(window,path,note=None,*,period=None):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QTextOption,QShortcut,QKeySequence
    from PySide6.QtWidgets import QDialog,QVBoxLayout,QPlainTextEdit,QDialogButtonBox
    dialog=QDialog(window);dialog.setObjectName('excelSavedNotice');dialog.setWindowTitle('Excel сохранён')
    dialog.resize(700,380);dialog.setMinimumSize(440,320);dialog.reveal_requested=False
    layout=QVBoxLayout(dialog);layout.setContentsMargins(18,18,18,16)
    message=QPlainTextEdit();message.setObjectName('savedExcelText');message.setReadOnly(True);message.setTabChangesFocus(True)
    message.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
    message.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    message.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    message.setPlainText(saved_notice_text(path,period,note));layout.addWidget(message,1)
    buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
    ok=buttons.button(QDialogButtonBox.StandardButton.Ok);ok.setText('ОК');ok.setObjectName('savedExcelOk');ok.setDefault(True)
    reveal=buttons.addButton('Показать в папке',QDialogButtonBox.ButtonRole.ActionRole);reveal.setObjectName('revealSavedExcel')
    buttons.accepted.connect(dialog.accept)
    def select_file():dialog.reveal_requested=True;dialog.accept()
    reveal.clicked.connect(select_file);layout.addWidget(buttons)
    for key in ('Return','Enter'):
        shortcut=QShortcut(QKeySequence(key),dialog);shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut);shortcut.activated.connect(dialog.accept)
    return dialog


def _saved_notice(window,path,note=None,*,period=None):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMessageBox
    box=make_saved_notice(window,path,note,period=period);box.exec()
    reveal_requested=box.reveal_requested;box.deleteLater()
    if reveal_requested:
        try:_open_saved_folder(path)
        except Exception:
            warning=QMessageBox(window);warning.setObjectName('excelRevealError');warning.setWindowTitle('Не удалось открыть Проводник')
            warning.setIcon(QMessageBox.Icon.Warning);warning.setTextFormat(Qt.TextFormat.PlainText)
            warning.setText('Книга сохранена. Не удалось открыть Проводник и выделить файл.\nОткройте папку вручную. Путь к книге:\n'+str(path))
            warning.setStandardButtons(QMessageBox.StandardButton.Ok);warning.button(QMessageBox.StandardButton.Ok).setText('ОК');warning.exec()


def export_current(window,loader,*,ui_offset=None,directory=None):
    from PySide6.QtWidgets import QFileDialog,QDialog,QMessageBox
    from .offline_excel import prepare_export,write_export,target_state,ExportError
    window.export_button.setEnabled(False)
    try:
        from .export_parameters import make_parameters_dialog
        parameters=make_parameters_dialog(window)
        accepted=parameters.exec()==QDialog.DialogCode.Accepted
        # Immutable tuple from the accepted dialog, kept through save and notice.
        period=parameters.result_period;parameters.deleteLater()
        if not accepted:return
        dialog=QFileDialog(window,'Excel · '+('Период по дате рейса' if period else 'Весь сохранённый набор'),str(Path(directory or Path.cwd())/suggested_name()),'Книги Excel (*.xlsx)')
        dialog.setObjectName('saveExcelDialog');dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setFileMode(QFileDialog.FileMode.AnyFile);dialog.setDefaultSuffix('xlsx')
        for label,text in ((QFileDialog.DialogLabel.FileName,'Имя файла:'),(QFileDialog.DialogLabel.FileType,'Тип файла:'),(QFileDialog.DialogLabel.LookIn,'Папка:'),(QFileDialog.DialogLabel.Accept,'Сохранить'),(QFileDialog.DialogLabel.Reject,'Отмена')):dialog.setLabelText(label,text)
        dialog.setOption(QFileDialog.Option.DontUseNativeDialog,True)
        dialog.setOption(QFileDialog.Option.DontConfirmOverwrite,True)
        if dialog.exec()!=QDialog.DialogCode.Accepted:return
        path=Path(dialog.selectedFiles()[0])
        try:
            expected=target_state(path)
            if expected is not None and QMessageBox.question(window,'Перезаписать файл?',
                    'Файл «'+path.name+'» уже существует. Перезаписать его?',
                    QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
            snapshot=loader();book=prepare_export(snapshot,ui_offset=ui_offset,period=period)
            path=write_export(book,path,expected=expected)
        except ImportError:
            QMessageBox.warning(window,'Excel не сохранён','Не установлен компонент Excel. Установите приложение с поддержкой Excel и повторите выгрузку.');return
        except ExportError as exc:
            QMessageBox.warning(window,'Excel не сохранён',str(exc));return
        except Exception:
            QMessageBox.critical(window,'Excel не сохранён','Не удалось сохранить книгу. Проверьте путь, права доступа и не открыт ли файл в Excel. Существующий файл не изменён.');return
        note=None
        try:window.load_projection(book.projection,directory=snapshot.directory)
        except Exception:note='Список не удалось обновить. Перезапустите приложение.'
        _saved_notice(window,path,note,period=period)
    finally:window.export_button.setEnabled(True)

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


def _saved_notice(window,path,note=None,*,scope=None):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMessageBox
    text='Книга сохранена: '+str(path)+'\n'+(scope or 'Выгружен весь сохранённый набор, независимо от поиска и выбранной вкладки.')
    if note:text+='\n'+note
    box=QMessageBox(window);box.setObjectName('excelSavedNotice');box.setWindowTitle('Excel сохранён')
    box.setIcon(QMessageBox.Icon.Warning if note else QMessageBox.Icon.Information)
    box.setTextFormat(Qt.TextFormat.PlainText);box.setText(text);box.setStandardButtons(QMessageBox.StandardButton.Ok)
    ok=box.button(QMessageBox.StandardButton.Ok);ok.setText('ОК');box.setDefaultButton(ok);box.setEscapeButton(ok)
    reveal=box.addButton('Показать в папке',QMessageBox.ButtonRole.ActionRole);reveal.setObjectName('revealSavedExcel')
    box.exec()
    if box.clickedButton() is reveal:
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
        try:period=getattr(window,'report_period',lambda:None)()
        except ExportError as exc:
            QMessageBox.warning(window,'Некорректный период рейсов',str(exc));return
        scope=('Дата рейса: с '+period[0].strftime('%d.%m.%Y')+' по '+period[1].strftime('%d.%m.%Y')+' включительно. Принятые и сводка — за период; уточнения и исключения — весь набор.') if period else 'Весь сохранённый набор. Поиск и вкладка не ограничивают выгрузку.'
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
            write_export(book,path,expected=expected)
        except ImportError:
            QMessageBox.warning(window,'Excel не сохранён','Не установлен компонент Excel. Установите приложение с поддержкой Excel и повторите выгрузку.');return
        except ExportError as exc:
            QMessageBox.warning(window,'Excel не сохранён',str(exc));return
        except Exception:
            QMessageBox.critical(window,'Excel не сохранён','Не удалось сохранить книгу. Проверьте путь, права доступа и не открыт ли файл в Excel. Существующий файл не изменён.');return
        note=None
        try:window.load_projection(book.projection,directory=snapshot.directory)
        except Exception:note='Список не удалось обновить. Перезапустите приложение.'
        _saved_notice(window,path,note,scope=scope)
    finally:window.export_button.setEnabled(True)

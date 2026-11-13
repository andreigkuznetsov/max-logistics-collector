"""Qt save/confirm workflow over an isolated snapshot, independent of UI filters."""
from pathlib import Path


def export_current(window,loader,*,ui_offset=None,directory=None):
    from PySide6.QtWidgets import QFileDialog,QDialog,QMessageBox
    from .offline_excel import prepare_export,write_export,target_state,ExportError
    window.export_button.setEnabled(False)
    try:
        dialog=QFileDialog(window,'Выгрузить весь сохранённый набор',str(Path(directory or Path.cwd())/'Сохранённый набор.xlsx'),'Книги Excel (*.xlsx)')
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
            snapshot=loader();book=prepare_export(snapshot,ui_offset=ui_offset)
            write_export(book,path,expected=expected)
        except ImportError:
            QMessageBox.warning(window,'Excel не сохранён','Не установлен компонент Excel. Установите приложение с поддержкой Excel и повторите выгрузку.');return
        except ExportError as exc:
            QMessageBox.warning(window,'Excel не сохранён',str(exc));return
        except Exception:
            QMessageBox.critical(window,'Excel не сохранён','Не удалось сохранить книгу. Проверьте путь, права доступа и не открыт ли файл в Excel. Существующий файл не изменён.');return
        try:window.load_projection(book.projection,directory=snapshot.directory)
        except Exception:
            QMessageBox.warning(window,'Excel сохранён','Книга сохранена, но список не удалось обновить. Перезапустите приложение.');return
        QMessageBox.information(window,'Excel сохранён','Книга сохранена: '+str(path)+'\nВыгружен весь сохранённый набор, независимо от поиска и выбранной вкладки.')
    finally:window.export_button.setEnabled(True)

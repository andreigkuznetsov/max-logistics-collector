"""Explicit safe support export; no expanded sensitive export in this version."""

def export_support(parent, workspace, *, busy=False):
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    from .support_export import save
    if busy or getattr(parent, 'refresh_busy', False):
        QMessageBox.information(parent, 'Диагностика', 'Дождитесь завершения обновления.')
        return
    filename, _ = QFileDialog.getSaveFileName(parent, 'Сохранить техническую диагностику',
                                             'MAX-technical-diagnostics.zip', 'ZIP (*.zip)')
    if not filename:
        return
    try:
        save(workspace, filename)
    except Exception:
        QMessageBox.warning(parent, 'Диагностика не сохранена',
                            'Не удалось сохранить новый ZIP. Проверьте доступ и выберите новое имя файла. Существующие файлы не заменяются.')
        return
    QMessageBox.information(parent, 'Диагностика сохранена',
                            'ZIP сохранён. Переписка, БД, изображения и авторизация в него не включены.')

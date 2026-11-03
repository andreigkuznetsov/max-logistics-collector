"""Ошибки открытия хранилища без содержимого сообщений в диагностике."""


class StorageError(Exception):
    """Ошибка SQLite или файловой системы."""


class StorageBusyError(StorageError):
    """База заблокирована либо имеет журнал, требующий отдельного рассмотрения."""


class DatabaseNotFoundError(StorageError):
    """БД отсутствует, явное создание не разрешено."""


class UnsupportedSchemaError(StorageError):
    """Версия, структура или содержимое файла несовместимы с хранилищем."""


class ValidationError(StorageError):
    """Некорректные параметры открытия."""

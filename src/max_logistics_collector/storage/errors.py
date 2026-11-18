"""Ошибки открытия хранилища без содержимого сообщений в диагностике."""


class StorageError(Exception):
    """Ошибка SQLite или файловой системы."""


class ManualAuthorTimestampError(StorageError):
    """Safe diagnostic for an invalid manual author event timestamp."""

    def __init__(self):
        super().__init__('Некорректная дата и время события ручного указания автора.')


class StorageBusyError(StorageError):
    """База заблокирована либо имеет журнал, требующий отдельного рассмотрения."""


class DatabaseNotFoundError(StorageError):
    """БД отсутствует, явное создание не разрешено."""


class UnsupportedSchemaError(StorageError):
    """Версия, структура или содержимое файла несовместимы с хранилищем."""


class ValidationError(StorageError):
    """Некорректные входные данные хранилища."""


class RunNotFoundError(StorageError):
    """Запуск с указанным ключом не найден."""


class RunStateError(StorageError):
    """Недопустимый переход состояния или повторное завершение запуска."""


class ScopeMismatchError(StorageError):
    """Область наблюдения не совпадает с областью запуска."""


class IdempotencyConflictError(StorageError):
    """Ключ наблюдения уже использован с другим содержимым."""


class UnsupportedObservationError(StorageError):
    """Сценарий наблюдения ещё не поддерживается данным этапом."""


class StaleObservationError(StorageError):
    """Новое наблюдение старше последнего принятого для того же сообщения."""

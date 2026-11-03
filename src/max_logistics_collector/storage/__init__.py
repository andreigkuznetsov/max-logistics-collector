"""Явное открытие SQLite и жизненный цикл запусков; импорт не обращается к файлам."""

from .errors import (
    DatabaseNotFoundError,
    RunNotFoundError,
    RunStateError,
    StorageBusyError,
    StorageError,
    UnsupportedSchemaError,
    ValidationError,
)
from .sqlite import Store, open_store
from .models import Adapter, CoverageStatus, RequestedPeriod, RunRecord, RunScope, RunStatus

__all__ = [
    "Store", "open_store", "StorageError", "StorageBusyError",
    "DatabaseNotFoundError", "UnsupportedSchemaError", "ValidationError",
    "RunNotFoundError", "RunStateError", "RunScope", "RequestedPeriod", "RunRecord",
    "Adapter", "CoverageStatus", "RunStatus",
]

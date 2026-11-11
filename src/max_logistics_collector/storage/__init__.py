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
from .observations import (
    MessageKey, TextReading, AuthorReading, MessageTimeReading, AvailabilityReading,
    SourceEditEvidence, MessageObservation, ObservationResult,
)
from .errors import ScopeMismatchError, IdempotencyConflictError, UnsupportedObservationError
from .errors import StaleObservationError
from .records import MessageRecord, MessageVersionRecord, ObservationRecord

__all__ = [
    'ReplyReading', 'ReplyRecord', 'ReplyObservationRecord', 'ReplyVersionRecord',
    'MessageRecord', 'MessageVersionRecord', 'ObservationRecord',
    'StaleObservationError',
    'MessageKey', 'TextReading', 'AuthorReading', 'MessageTimeReading', 'AvailabilityReading',
    'SourceEditEvidence', 'MessageObservation', 'ObservationResult', 'ScopeMismatchError',
    'IdempotencyConflictError', 'UnsupportedObservationError',
    "Store", "open_store", "StorageError", "StorageBusyError",
    "DatabaseNotFoundError", "UnsupportedSchemaError", "ValidationError",
    "RunNotFoundError", "RunStateError", "RunScope", "RequestedPeriod", "RunRecord",
    "Adapter", "CoverageStatus", "RunStatus",
]

from .replies import ReplyReading,ReplyRecord,ReplyObservationRecord,ReplyVersionRecord

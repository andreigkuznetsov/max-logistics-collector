"""Модели только запусков; наблюдения сообщений пока не реализованы."""

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from .errors import ValidationError


class Adapter(StrEnum):
    BROWSER = "browser"
    BOT = "bot"


class RunStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    INTERRUPTED = "interrupted"


class CoverageStatus(StrEnum):
    UNKNOWN = "unknown"
    PARTIAL = "partial"
    COMPLETE = "complete"


def _utc(value: datetime | str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
        if not isinstance(parsed, datetime) or parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError
        return parsed.astimezone(UTC)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValidationError("Требуется корректная дата и время с часовым поясом.") from exc


def _utc_text(value: datetime) -> str:
    return value.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _nonempty(value: str, *, meaningful: bool = False) -> str:
    if (not isinstance(value, str) or not value or "\x00" in value
            or meaningful and not value.strip()):
        raise ValidationError("Требуется непустая строка без нулевого байта.")
    return value  # Строки и регистр идентификаторов не нормализуем.


@dataclass(frozen=True)
class RunScope:
    source_system: str
    identity_namespace: str
    chat_id: str

    def __post_init__(self):
        if self.source_system != "max" or self.identity_namespace != "max_link":
            raise ValidationError("Неподдерживаемый источник или пространство идентификаторов.")
        _nonempty(self.chat_id)


@dataclass(frozen=True)
class RequestedPeriod:
    requested_from: datetime | str
    requested_to: datetime | str

    def __post_init__(self):
        start, end = _utc(self.requested_from), _utc(self.requested_to)
        if start >= end:
            raise ValidationError("Начало периода должно быть раньше исключающей границы.")
        object.__setattr__(self, "requested_from", start)
        object.__setattr__(self, "requested_to", end)


@dataclass(frozen=True)
class RunRecord:
    id: int
    source_system: str
    identity_namespace: str
    chat_id: str
    adapter: Adapter
    started_at: datetime
    finished_at: datetime | None
    status: RunStatus
    requested_from: datetime | None
    requested_to: datetime | None
    coverage_status: CoverageStatus
    coverage_reason: str | None
    error_code: str | None

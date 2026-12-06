"""Валидированные наблюдения; никакого извлечения данных источника."""

from dataclasses import asdict, dataclass
from datetime import date, datetime
import json
import re

from .errors import ValidationError
from .models import RunScope, _nonempty, _utc


@dataclass(frozen=True)
class MessageKey(RunScope):
    source_message_id: str

    def __post_init__(self):
        super().__post_init__()
        _nonempty(self.source_message_id)


@dataclass(frozen=True)
class TextReading:
    state: str
    value: str | None = None

    def __post_init__(self):
        if self.state not in ('absent', 'partial', 'complete') or (
            self.state == 'absent' and self.value is not None
        ) or (self.state != 'absent' and not isinstance(self.value, str)):
            raise ValidationError('Некорректное чтение текста.')


@dataclass(frozen=True)
class AuthorReading:
    name: str
    origin: str

    def __post_init__(self):
        _nonempty(self.name)
        if self.origin not in ('message_header', 'profile', 'group_continuation', 'reply_panel'):
            raise ValidationError('Неизвестное происхождение имени.')


@dataclass(frozen=True)
class MessageTimeReading:
    raw: str
    value: str | None = None
    precision: str = 'unknown'
    zone: str | None = None
    same_context_confirmed: bool = False

    def __post_init__(self):
        _nonempty(self.raw)
        if type(self.same_context_confirmed) is not bool:
            raise ValidationError('Ожидается bool для контекста времени.')
        patterns = {'date': r'\d{4}-\d{2}-\d{2}',
                    'minute': r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}',
                    'second': r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}'}
        try:
            if self.precision == 'unknown':
                if self.value is not None or self.zone is not None:
                    raise ValueError
                return
            pattern = patterns[self.precision]
            if not isinstance(self.value, str) or not re.fullmatch(pattern, self.value, re.ASCII):
                raise ValueError
            if self.precision == 'date':
                date.fromisoformat(self.value)
                if self.zone is not None:
                    raise ValueError
            else:
                datetime.fromisoformat(self.value)
            if self.zone is not None:
                if not isinstance(self.zone, str) or not re.fullmatch(r'[+-](?:[01][0-9]|2[0-3]):[0-5][0-9]', self.zone):
                    raise ValueError
        except (ValueError, KeyError, TypeError) as exc:
            raise ValidationError('Некорректная временная группа сообщения.') from exc


@dataclass(frozen=True)
class AvailabilityReading:
    state: str
    reason_code: str | None = None
    evidence: str | None = None

    def __post_init__(self):
        if self.state not in ('present', 'unavailable', 'deleted_confirmed', 'not_in_selection'):
            raise ValidationError('Некорректная доступность.')
        for value in (self.reason_code, self.evidence):
            if value is not None:
                _nonempty(value, meaningful=True)
        if self.state == 'unavailable' and self.reason_code is None:
            raise ValidationError('Недоступность требует основания.')
        if self.state == 'deleted_confirmed' and self.evidence is None:
            raise ValidationError('Удаление требует свидетельства источника.')


@dataclass(frozen=True)
class SourceEditEvidence:
    event_key: str | None
    raw: str
    edited_time: MessageTimeReading | None = None

    def __post_init__(self):
        if self.event_key is not None:
            _nonempty(self.event_key)
        _nonempty(self.raw, meaningful=True)
        if self.edited_time is not None and not isinstance(self.edited_time, MessageTimeReading):
            raise ValidationError('Некорректное время редактирования.')


@dataclass(frozen=True)
class MessageObservation:
    key: MessageKey
    observed_at: datetime | str
    text: TextReading
    author: AuthorReading | None = None
    message_time: MessageTimeReading | None = None
    availability: AvailabilityReading = AvailabilityReading('present')
    source_edit: SourceEditEvidence | None = None
    forwarded_text: str | None = None

    def __post_init__(self):
        for value, model, optional in (
            (self.key, MessageKey, False), (self.text, TextReading, False),
            (self.author, AuthorReading, True), (self.message_time, MessageTimeReading, True),
            (self.availability, AvailabilityReading, False), (self.source_edit, SourceEditEvidence, True),
        ):
            if not (optional and value is None) and not isinstance(value, model):
                raise ValidationError('Некорректная модель наблюдения.')
        object.__setattr__(self, 'observed_at', _utc(self.observed_at))
        if self.availability.state != 'present' and (
            self.text.state != 'absent' or self.author is not None
            or self.message_time is not None or self.source_edit is not None
        ):
            raise ValidationError('Непрочитанное сообщение не может содержать прочитанные поля.')

        if self.forwarded_text is not None and (
            not isinstance(self.forwarded_text, str) or not self.forwarded_text.strip()
            or self.text != TextReading('complete', '') or self.availability != AvailabilityReading('present')
        ):
            raise ValidationError('Подпись пересылки требует подтверждённого пустого собственного текста.')

    def payload(self):
        result = {'contract_version': 1}
        for name in ('text', 'author', 'message_time', 'availability', 'source_edit'):
            value = getattr(self, name)
            result[name] = asdict(value) if value is not None else None
        if self.forwarded_text is not None:
            result['forwarded_text'] = self.forwarded_text
        return json.dumps(result, ensure_ascii=True, sort_keys=True, separators=(',', ':'))


@dataclass(frozen=True)
class ObservationResult:
    message_id: int
    observation_id: int
    result: str
    effective_revision: int
    conflicts: tuple[str, ...] = ()

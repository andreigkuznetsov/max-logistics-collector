"""Отсоединённые от SQLite снимки чтения; локальное время сообщения остаётся строкой."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class MessageVersionRecord:
    message_id: int
    revision: int
    created_by_observation_id: int
    recorded_at: datetime
    text: str | None
    author_name: str | None
    author_name_origin: str | None
    message_time_raw: str | None
    message_time_value: str | None
    message_time_precision: str
    message_time_zone: str | None
    availability: str
    last_content_change_detected_at: datetime | None
    last_source_edit_detected_at: datetime | None
    source_edited_at_value: str | None
    source_edited_at_precision: str
    source_edited_at_zone: str | None
    source_edited_at_raw: str | None
    source_edit_event_key: str | None
    source_edit_evidence_raw: str | None
    forwarded_text: str | None = None


@dataclass(frozen=True)
class MessageRecord:
    id: int
    source_system: str
    identity_namespace: str
    chat_id: str
    source_message_id: str
    first_seen_at: datetime
    last_seen_at: datetime
    last_present_at: datetime | None
    current_version: MessageVersionRecord
    manual_author_history: tuple[tuple[int, str | None, str], ...] = ()

    @property
    def manual_author_name(self):
        from ..author_suggestions import author_name_or_none
        return author_name_or_none(self.manual_author_history[-1][1]) if self.manual_author_history else None

    @property
    def effective_author_name(self):
        from ..author_suggestions import author_name_or_none
        return self.manual_author_name or author_name_or_none(self.current_version.author_name)


@dataclass(frozen=True)
class ObservationRecord:
    id: int
    run_id: int
    message_id: int
    source_system: str
    identity_namespace: str
    chat_id: str
    source_message_id: str
    observation_key: str
    observed_at: datetime
    recorded_at: datetime
    payload: dict[str, Any]
    result: str
    effective_revision: int
    conflicts: tuple[str, ...]


@dataclass(frozen=True)
class FlightSnapshot:
    """Messages, decisions and directory detached from one SQLite read transaction."""
    messages: tuple[MessageRecord, ...]
    terminal_codes: frozenset[str]
    decisions: dict
    directory: dict
    collection_runs: tuple = ()
    collection_backup: dict | None = None

"""Создание/проверка схемы до любых операций записи существующей БД."""

from functools import lru_cache
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
import sqlite3
from typing import Callable
import json

from .observations import MessageKey, MessageObservation, ObservationResult
from .records import MessageRecord, MessageVersionRecord, ObservationRecord
from .errors import ScopeMismatchError, IdempotencyConflictError
from .errors import StaleObservationError
from .merge import accepts_text, merge_snapshot

from .errors import (
    DatabaseNotFoundError, StorageBusyError, StorageError,
    UnsupportedSchemaError, ValidationError, RunNotFoundError, RunStateError,
)
from .schema import MANUAL_AUTHOR_DDL, DDL, SCHEMA_VERSION, AUTHOR_DDL, AUTHOR_SCHEMA_VERSION, CATALOG_DDL, CATALOG_SCHEMA_VERSION, REPLY_DDL, REPLY_SCHEMA_VERSION
from .schema import CASE_DDL, CASE_SCHEMA_VERSION, FLIGHT_DDL, FLIGHT_SCHEMA_VERSION, EXCLUSION_DDL, EXCLUSION_SCHEMA_VERSION, DIRECTORY_DDL, DIRECTORY_SCHEMA_VERSION, STRUCTURE_DDL, STRUCTURE_SCHEMA_VERSION
from .models import (
    Adapter, CoverageStatus, RequestedPeriod, RunRecord, RunScope, RunStatus,
    _nonempty, _utc, _utc_text,
)


def _now_utc() -> datetime:
    return datetime.now(UTC)


def _run_id(value: int) -> None:
    if type(value) is not int or not 0 < value <= 2**63 - 1:
        raise ValidationError("run_id должен быть положительным SQLite INTEGER.")


def _sql_error(exc: sqlite3.Error) -> StorageError:
    code = getattr(exc, "sqlite_errorcode", 0) & 0xFF
    if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        return StorageBusyError("SQLite-БД занята.")
    return StorageError("Ошибка операции запуска в SQLite-БД.")


def _schema(connection: sqlite3.Connection) -> list[tuple]:
    return connection.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_schema ORDER BY type, name"
    ).fetchall()


@lru_cache(maxsize=9)
def _expected_schema(version=SCHEMA_VERSION) -> list[tuple]:
    connection = sqlite3.connect(":memory:", autocommit=True)
    try:
        if connection.execute("SELECT json_valid('{}'), json_type('[]')").fetchone() != (1, "array"):
            raise StorageError("SQLite не поддерживает необходимые JSON-функции.")
        statements={SCHEMA_VERSION:DDL,AUTHOR_SCHEMA_VERSION:AUTHOR_DDL,
            CATALOG_SCHEMA_VERSION:AUTHOR_DDL+CATALOG_DDL,
            REPLY_SCHEMA_VERSION:AUTHOR_DDL+CATALOG_DDL+REPLY_DDL,
            CASE_SCHEMA_VERSION:AUTHOR_DDL+CATALOG_DDL+REPLY_DDL+CASE_DDL,
            FLIGHT_SCHEMA_VERSION:AUTHOR_DDL+CATALOG_DDL+REPLY_DDL+CASE_DDL+FLIGHT_DDL,
            EXCLUSION_SCHEMA_VERSION:AUTHOR_DDL+CATALOG_DDL+REPLY_DDL+CASE_DDL+EXCLUSION_DDL,
            DIRECTORY_SCHEMA_VERSION:AUTHOR_DDL+CATALOG_DDL+REPLY_DDL+CASE_DDL+EXCLUSION_DDL+DIRECTORY_DDL,
            STRUCTURE_SCHEMA_VERSION:AUTHOR_DDL+CATALOG_DDL+REPLY_DDL+CASE_DDL+EXCLUSION_DDL+DIRECTORY_DDL+STRUCTURE_DDL,
            11:AUTHOR_DDL+CATALOG_DDL+REPLY_DDL+CASE_DDL+EXCLUSION_DDL+DIRECTORY_DDL+STRUCTURE_DDL+MANUAL_AUTHOR_DDL}
        for statement in statements[version]:
            connection.execute(statement)
        return _schema(connection)
    finally:
        connection.close()


def _check_schema(connection: sqlite3.Connection, *, check_journal_mode: bool = True) -> bool:
    """True для пустой БД; чужую/более новую/изменённую схему не исправляем."""
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    actual = _schema(connection)
    if version == 0 and not actual:
        return True
    if version not in (SCHEMA_VERSION, AUTHOR_SCHEMA_VERSION, CATALOG_SCHEMA_VERSION, REPLY_SCHEMA_VERSION, CASE_SCHEMA_VERSION, FLIGHT_SCHEMA_VERSION, EXCLUSION_SCHEMA_VERSION, DIRECTORY_SCHEMA_VERSION, STRUCTURE_SCHEMA_VERSION,11) or actual != _expected_schema(version):
        raise UnsupportedSchemaError("Неподдерживаемая версия или структура SQLite-БД.")
    if check_journal_mode and connection.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
        raise UnsupportedSchemaError("Поддерживается только DELETE journal.")
    if connection.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
        raise UnsupportedSchemaError("Нарушена целостность SQLite-БД.")
    if connection.execute("PRAGMA foreign_key_check").fetchall():
        raise UnsupportedSchemaError("Нарушены внешние ключи SQLite-БД.")
    return False


def _check_sidecars(path: Path) -> None:
    if any(Path(str(path) + suffix).exists() for suffix in ("-journal", "-wal", "-shm")):
        raise StorageBusyError("Рядом с БД есть журнал/WAL; автоматическое восстановление запрещено.")


def _preflight(path: Path) -> bool:
    """Проверить приватный снимок без открытия исходного файла через SQLite.

    Требуется неподвижный исходный файл без журналов и активного писателя.
    Файловое чтение само по себе не даёт согласованный снимок изменяемой БД.
    """
    image = path.read_bytes()
    if image.startswith(b"SQLite format 3\x00") and image[18:20] != b"\x01\x01":
        # Read/write format versions: 1 — rollback journal, 2 — WAL.
        raise UnsupportedSchemaError("Поддерживается только rollback-формат SQLite, не WAL.")
    snapshot = sqlite3.connect(":memory:", autocommit=True)
    try:
        if image:
            if not hasattr(snapshot, "deserialize"):
                raise StorageError("Сборка sqlite3 не поддерживает проверку снимка в памяти.")
            snapshot.deserialize(image)
        # Память имеет journal_mode=memory; формат исходника проверен по заголовку.
        return _check_schema(snapshot, check_journal_mode=False)
    except sqlite3.DatabaseError as exc:
        raise UnsupportedSchemaError("Повреждённый или неподдерживаемый снимок SQLite-БД.") from exc
    finally:
        snapshot.close()


def _initialize(connection: sqlite3.Connection) -> None:
    for statement in DDL:
        connection.execute(statement)
    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


class Store:
    """Владеет соединением, запусками и атомарной историей наблюдений сообщений."""

    def __init__(self, connection: sqlite3.Connection, *, clock: Callable[[], datetime] = _now_utc):
        self._connection = connection
        self._clock = clock

    def _service_time(self) -> datetime:
        value = self._clock()
        if not isinstance(value, datetime):
            raise ValidationError("Часы хранилища должны возвращать aware datetime.")
        return _utc(value)

    def _enable_reply_authors(self):
        """Internal migration; managed public entry point requires a verified backup."""
        with self._read():
            _check_schema(self._connection)
        connection = self._connection
        connection.execute('PRAGMA foreign_keys=OFF')
        try:
            with self._write():
                _check_schema(connection)
                if connection.execute('PRAGMA user_version').fetchone()[0] >= AUTHOR_SCHEMA_VERSION:
                    return
                if connection.execute("SELECT 1 FROM runs WHERE status='running' LIMIT 1").fetchone():
                    raise RunStateError('Schema extension requires no active runs')
                connection.execute('CREATE TEMP TABLE reply_version_copy AS SELECT * FROM message_versions')
                connection.execute('DROP TABLE message_versions')
                statement = next(sql for sql in AUTHOR_DDL if 'CREATE TABLE message_versions (' in sql)
                connection.execute(statement)
                connection.execute('INSERT INTO message_versions SELECT * FROM reply_version_copy')
                for left, right in [('message_versions','reply_version_copy'),('reply_version_copy','message_versions')]:
                    if connection.execute(f'SELECT * FROM {left} EXCEPT SELECT * FROM {right}').fetchone():
                        raise StorageError('Migration changed saved versions')
                connection.execute('DROP TABLE reply_version_copy')
                connection.execute(f'PRAGMA user_version={AUTHOR_SCHEMA_VERSION}')
                _check_schema(connection)
        finally:
            connection.execute('PRAGMA foreign_keys=ON')

    def _enable_terminal_catalog(self):
        """Internal v2→v3 migration; managed entry requires verified backup."""
        with self._write():
            _check_schema(self._connection)
            version = self._connection.execute('PRAGMA user_version').fetchone()[0]
            if version >= CATALOG_SCHEMA_VERSION:return
            if version != AUTHOR_SCHEMA_VERSION:
                raise UnsupportedSchemaError('Explicit v1 to v2 migration is required first')
            if self._connection.execute("SELECT 1 FROM runs WHERE status='running' LIMIT 1").fetchone():
                raise RunStateError('Catalog migration requires no active runs')
            for statement in CATALOG_DDL:self._connection.execute(statement)
            self._connection.execute(f'PRAGMA user_version={CATALOG_SCHEMA_VERSION}')
            _check_schema(self._connection)

    def list_terminals(self):
        from .catalog import current
        with self._read():return current(self)

    def list_terminal_history(self, code=None):
        from .catalog import history
        with self._read():return history(self, code)

    def list_terminal_imports(self):
        from .catalog import imports
        with self._read():return imports(self)

    def preview_terminal_import(self, source, rows, errors=()):
        from .catalog import preview
        return preview(self, source, rows, errors)

    def apply_terminal_import(self, plan, *, confirmation):
        from .catalog import apply
        return apply(self, plan, confirmation)

    def _enable_reply_relations(self):
        with self._write():
            _check_schema(self._connection)
            version=self._connection.execute('PRAGMA user_version').fetchone()[0]
            if version>=REPLY_SCHEMA_VERSION:return
            if version!=CATALOG_SCHEMA_VERSION:raise UnsupportedSchemaError('Explicit catalog v3 prerequisite required')
            if self._connection.execute("SELECT 1 FROM runs WHERE status='running' LIMIT 1").fetchone():raise RunStateError('Reply migration requires no active runs')
            for statement in REPLY_DDL:self._connection.execute(statement)
            self._connection.execute(f'PRAGMA user_version={REPLY_SCHEMA_VERSION}')
            _check_schema(self._connection)

    def observe_reply(self,run_id,observation_key,reading):
        from .replies import observe
        return observe(self,run_id,observation_key,reading)

    def get_reply_relation(self,key):
        from .replies import record
        with self._read():return record(self,key)

    def list_reply_observations(self,key):
        from .replies import observations
        with self._read():return observations(self,key)

    def list_reply_versions(self,key):
        from .replies import versions
        with self._read():return versions(self,key)

    def _enable_cases(self):
        with self._write():
            _check_schema(self._connection)
            version=self._connection.execute('PRAGMA user_version').fetchone()[0]
            if version in (CASE_SCHEMA_VERSION,FLIGHT_SCHEMA_VERSION,EXCLUSION_SCHEMA_VERSION,DIRECTORY_SCHEMA_VERSION,STRUCTURE_SCHEMA_VERSION,11):return
            if version!=REPLY_SCHEMA_VERSION:raise UnsupportedSchemaError('Требуется явное расширение до v4.')
            if self._connection.execute("SELECT 1 FROM runs WHERE status='running' LIMIT 1").fetchone():
                raise RunStateError('Перед расширением схемы завершите активный запуск.')
            for statement in CASE_DDL:self._connection.execute(statement)
            self._connection.execute(f'PRAGMA user_version={CASE_SCHEMA_VERSION}')
            _check_schema(self._connection)

    def _enable_flight_decisions(self):
        with self._write():
            _check_schema(self._connection)
            version = self._connection.execute('PRAGMA user_version').fetchone()[0]
            if version in (FLIGHT_SCHEMA_VERSION, EXCLUSION_SCHEMA_VERSION, DIRECTORY_SCHEMA_VERSION, STRUCTURE_SCHEMA_VERSION,11):
                return
            if version != CASE_SCHEMA_VERSION:
                raise UnsupportedSchemaError('Для исправлений требуется подготовленная копия v5.')
            if self._connection.execute("SELECT 1 FROM runs WHERE status='running' LIMIT 1").fetchone():
                raise RunStateError('Перед расширением завершите активный запуск.')
            for statement in FLIGHT_DDL:
                self._connection.execute(statement)
            self._connection.execute(f'PRAGMA user_version={FLIGHT_SCHEMA_VERSION}')
            _check_schema(self._connection)

    def _enable_flight_exclusions(self):
        with self._write():
            _check_schema(self._connection)
            version = self._connection.execute('PRAGMA user_version').fetchone()[0]
            if version in (EXCLUSION_SCHEMA_VERSION,DIRECTORY_SCHEMA_VERSION,STRUCTURE_SCHEMA_VERSION,11):
                return
            if version != FLIGHT_SCHEMA_VERSION:
                raise UnsupportedSchemaError('Для исключений требуется подготовленная копия v7.')
            if self._connection.execute("SELECT 1 FROM runs WHERE status='running' LIMIT 1").fetchone():
                raise RunStateError('Перед расширением завершите активный запуск.')
            from .flight_decisions import validate
            validate(self)
            self._connection.execute('ALTER TABLE flight_decisions RENAME TO flight_decisions_v7')
            self._connection.execute('ALTER TABLE flight_decision_state RENAME TO flight_decision_state_v7')
            for statement in EXCLUSION_DDL:
                self._connection.execute(statement)
            for table in ('flight_decisions', 'flight_decision_state'):
                self._connection.execute(f'INSERT INTO {table} SELECT * FROM {table}_v7')
                for left, right in ((table, table+'_v7'), (table+'_v7', table)):
                    if self._connection.execute(f'SELECT * FROM {left} EXCEPT SELECT * FROM {right}').fetchone():
                        raise StorageError('Миграция изменила прежние решения.')
            self._connection.execute('DROP TABLE flight_decision_state_v7')
            self._connection.execute('DROP TABLE flight_decisions_v7')
            self._connection.execute(f'PRAGMA user_version={EXCLUSION_SCHEMA_VERSION}')
            _check_schema(self._connection)
            validate(self)

    def exclude_flight(self, key, *, reason, operation_key, source_revision,
                       expected_decision, ui_offset=None, actor='local-user'):
        from .flight_decisions import exclude
        return exclude(self, key, reason=reason, operation_key=operation_key,
                       source_revision=source_revision, expected_decision=expected_decision,
                       ui_offset=ui_offset, actor=actor)

    def undo_flight_exclusion(self, key, *, reason, operation_key, source_revision,
                             expected_decision, actor='local-user'):
        from .flight_decisions import undo
        return undo(self, key, reason=reason, operation_key=operation_key,
                    source_revision=source_revision, expected_decision=expected_decision,
                    actor=actor, target_kind='exclude')

    def _enable_terminal_directory(self):
        with self._write():
            _check_schema(self._connection)
            version=self._connection.execute('PRAGMA user_version').fetchone()[0]
            if version in (DIRECTORY_SCHEMA_VERSION,STRUCTURE_SCHEMA_VERSION,11):return
            if version!=EXCLUSION_SCHEMA_VERSION:
                raise UnsupportedSchemaError('Для справочника требуется отдельная подготовленная копия v8.')
            if self._connection.execute("SELECT 1 FROM runs WHERE status='running'").fetchone():
                raise RunStateError('Сначала завершите активный запуск.')
            for statement in DIRECTORY_DDL:self._connection.execute(statement)
            self._connection.execute('PRAGMA user_version=9')
            _check_schema(self._connection)
            from .directory import validate
            validate(self)
            from .flight_decisions import validate as validate_flights
            validate_flights(self)

    def _enable_catalog_structure(self):
        with self._write():
            _check_schema(self._connection)
            version=self._connection.execute('PRAGMA user_version').fetchone()[0]
            if version in (10,11):return
            if version!=9:raise UnsupportedSchemaError('Для структуры нужна подготовленная отдельная копия v9.')
            if self._connection.execute("SELECT 1 FROM runs WHERE status='running'").fetchone():raise RunStateError('Сначала завершите активный запуск.')
            for statement in STRUCTURE_DDL:self._connection.execute(statement)
            self._connection.execute('PRAGMA user_version=10')
            from .structure import initialize
            initialize(self)
            _check_schema(self._connection)

    def _enable_manual_authors(self):
        with self._write():
            _check_schema(self._connection)
            version = self._connection.execute('PRAGMA user_version').fetchone()[0]
            if version == 11:
                return
            if version != 10:
                raise UnsupportedSchemaError('Для ручных авторов нужна копия v10.')
            if self._connection.execute("SELECT 1 FROM runs WHERE status='running'").fetchone():
                raise RunStateError('Сначала завершите активный запуск.')
            for statement in MANUAL_AUTHOR_DDL:
                self._connection.execute(statement)
            self._connection.execute('PRAGMA user_version=11')
            _check_schema(self._connection)

    def author_names(self):
        """Read names from this store's recorded versions and manual history only."""
        with self._read():
            values=[row[0] for row in self._connection.execute(
                'SELECT DISTINCT author_name FROM message_versions WHERE author_name IS NOT NULL')]
            if self._connection.execute('PRAGMA user_version').fetchone()[0]==11:
                values.extend(row[0] for row in self._connection.execute(
                    'SELECT DISTINCT name FROM manual_author_events WHERE name IS NOT NULL'))
            return tuple(values)

    def set_manual_author(self, key, name, *, expected_event):
        if name is not None:
            name = name.strip()
            if not name or '\0' in name:
                raise ValidationError('Укажите имя автора.')
        with self._write():
            if self._connection.execute('PRAGMA user_version').fetchone()[0] != 11:
                raise UnsupportedSchemaError('Ручное указание автора требует копии v11.')
            if self._connection.execute("SELECT 1 FROM runs WHERE status='running'").fetchone():
                raise RunStateError('Сначала завершите активный запуск.')
            row = self._connection.execute(
                'SELECT id FROM messages WHERE source_system=? AND identity_namespace=? AND chat_id=? AND source_message_id=?',
                (key.source_system, key.identity_namespace, key.chat_id, key.source_message_id)).fetchone()
            if row is None:
                raise ValidationError('Сообщение не найдено.')
            previous = self._connection.execute(
                'SELECT id,name FROM manual_author_events WHERE message_id=? ORDER BY id DESC LIMIT 1', row).fetchone()
            if (previous[0] if previous else None) != expected_event:
                raise ValidationError('Ручное имя изменилось. Откройте подробности заново.')
            if (previous[1] if previous else None) != name:
                self._connection.execute(
                    'INSERT INTO manual_author_events(message_id,name,recorded_at) VALUES(?,?,?)',
                    (row[0], name, _utc_text(_now_utc())))

    def preview_catalog_baseline(self,bundle):
        from .structure import baseline_plan
        with self._read():return baseline_plan(self,bundle)

    def apply_catalog_baseline(self,plan,*,confirmation):
        from .structure import apply_baseline
        return apply_baseline(self,plan,confirmation)

    def change_terminal_membership(self,**values):
        from .structure import change_membership
        return change_membership(self,**values)

    def manage_directory(self,**values):
        from .directory_editor import manage
        return manage(self,**values)

    def terminal_directory_snapshot(self):
        from .directory import snapshot,validate
        with self._read():
            validate(self)
            return snapshot(self)

    def known_terminal_codes(self):
        from .directory import known_codes
        with self._read():return known_codes(self)

    def add_directory_terminal(self, **values):
        if self._connection.execute('PRAGMA user_version').fetchone()[0] in (10,11):
            from .structure import add_terminal
            return add_terminal(self,**values)
        from .directory import add
        return add(self,**values)

    def flight_decision_snapshot(self):
        from .flight_decisions import snapshot
        with self._read():
            return snapshot(self)

    def correct_flight(self, key, number, *, reason, operation_key, source_revision,
                       expected_decision, ui_offset=None, actor='local-user'):
        from .flight_decisions import apply
        return apply(self, key, number, reason=reason, operation_key=operation_key,
                     source_revision=source_revision, expected_decision=expected_decision,
                     ui_offset=ui_offset, actor=actor)

    def undo_flight_correction(self, key, *, reason, operation_key, source_revision,
                               expected_decision, actor='local-user'):
        from .flight_decisions import undo
        return undo(self, key, reason=reason, operation_key=operation_key,
                    source_revision=source_revision, expected_decision=expected_decision, actor=actor)

    def saved_flight_snapshot(self):
        """One consistent, read-only state for both the offline UI and export."""
        from .records import FlightSnapshot
        from .directory import known_codes,snapshot as directory_snapshot,validate
        from .flight_decisions import snapshot as decision_snapshot
        with self._read():
            messages=[]
            history = {}
            if self._connection.execute('PRAGMA user_version').fetchone()[0] == 11:
                for event_id, mid, name, timestamp in self._connection.execute(
                        'SELECT id,message_id,name,recorded_at FROM manual_author_events ORDER BY id'):
                    history.setdefault(mid, []).append((event_id, name, timestamp))
            cursor=self._connection.execute('SELECT * FROM messages ORDER BY id')
            for row in cursor.fetchall():
                values=self._record_values(cursor,row,('first_seen_at','last_seen_at','last_present_at'))
                versions=self._version_records(self._connection.execute(
                    'SELECT * FROM message_versions WHERE message_id=? ORDER BY revision DESC LIMIT 1',(values['id'],)))
                if not versions:raise StorageError('У сообщения отсутствует текущая версия.')
                messages.append(MessageRecord(**values,current_version=versions[0],
                                              manual_author_history=tuple(history.get(values['id'], ()))))
            validate(self)
            runs=tuple(self._fetch_run(row[0]) for row in self._connection.execute('SELECT id FROM runs ORDER BY id'))
            return FlightSnapshot(tuple(messages),known_codes(self),decision_snapshot(self),directory_snapshot(self),runs)

    def list_message_keys(self):
        with self._read():
            return [MessageKey(*r) for r in self._connection.execute(
                'SELECT source_system,identity_namespace,chat_id,source_message_id FROM messages ORDER BY id')]

    def case_snapshot(self):
        from .cases import snapshot
        with self._read():return snapshot(self)

    def link_case_messages(self,keys,*,reason,operation_key,actor='local-user',expected_revision=None):
        from .cases import link
        return link(self,keys,reason=reason,operation_key=operation_key,actor=actor,expected_revision=expected_revision)

    def merge_cases(self,case_ids,*,reason,operation_key,actor='local-user',expected_revision=None):
        from .cases import merge
        return merge(self,case_ids,reason=reason,operation_key=operation_key,actor=actor,expected_revision=expected_revision)

    def undo_case_decision(self,decision_id,*,reason,operation_key,actor='local-user',expected_revision=None):
        from .cases import undo
        return undo(self,decision_id,reason=reason,operation_key=operation_key,actor=actor,expected_revision=expected_revision)

    @contextmanager
    def _write(self):
        try:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                yield
                self._connection.execute("COMMIT")
            except BaseException:
                if self._connection.in_transaction:
                    self._connection.execute("ROLLBACK")
                raise
        except sqlite3.Error as exc:
            raise _sql_error(exc) from exc

    def start_run(self, scope: RunScope, adapter: str | Adapter,
                  requested_period: RequestedPeriod | None = None, *, context_reason=None) -> int:
        """Создать running/unknown с неизменяемой областью и UTC-временем часов."""
        if not isinstance(scope, RunScope) or (
                requested_period is not None and not isinstance(requested_period, RequestedPeriod)):
            raise ValidationError("Ожидаются RunScope и необязательный RequestedPeriod.")
        try:
            adapter = Adapter(adapter)
        except (ValueError, TypeError) as exc:
            raise ValidationError("Неизвестный адаптер запуска.") from exc
        if context_reason is not None:
            _nonempty(context_reason, meaningful=True)
        with self._write():
            started = self._service_time()
            cursor = self._connection.execute(
                "INSERT INTO runs(source_system,identity_namespace,chat_id,adapter,started_at,"
                "requested_from,requested_to,status,coverage_status,coverage_reason) VALUES(?,?,?,?,?,?,?,'running','unknown',?)",
                (scope.source_system, scope.identity_namespace, scope.chat_id, str(adapter),
                 _utc_text(started),
                 _utc_text(requested_period.requested_from) if requested_period else None,
                 _utc_text(requested_period.requested_to) if requested_period else None,context_reason),
            )
            result = cursor.lastrowid
        return result

    @contextmanager
    def _read(self):
        """Один согласованный снимок на вызов, без резервирования записи."""
        try:
            self._connection.execute('BEGIN')
            try:
                yield
                self._connection.execute('COMMIT')
            except BaseException:
                if self._connection.in_transaction:
                    self._connection.execute('ROLLBACK')
                raise
        except sqlite3.Error as exc:
            raise _sql_error(exc) from exc
        except (ValueError, TypeError, ValidationError) as exc:
            raise StorageError('Некорректное сохранённое представление данных.') from exc

    @staticmethod
    def _message_key(key):
        if not isinstance(key, MessageKey):
            raise ValidationError('Ожидается MessageKey.')
        return (key.source_system, key.identity_namespace, key.chat_id, key.source_message_id)

    @staticmethod
    def _record_values(cursor, row, time_fields):
        values = dict(zip((column[0] for column in cursor.description), row))
        for name in time_fields:
            if values[name] is not None:
                values[name] = _utc(values[name])
        return values

    def _version_records(self, cursor):
        records = []
        for row in cursor.fetchall():
            values = self._record_values(cursor, row, (
                'recorded_at', 'last_content_change_detected_at', 'last_source_edit_detected_at',
            ))
            if values['text'] == '':
                values['forwarded_text'] = self._forwarded_text(values['message_id'], values['revision'])
            records.append(MessageVersionRecord(**values))
        return records

    def _forwarded_text(self, message_id, revision):
        # Keep the first confirmed caption across rereads and author enrichment.
        # A different own-text revision ends the range where this evidence applies.
        row = self._connection.execute(
            "SELECT json_extract(o.payload_json, '$.forwarded_text') FROM observations o "
            "WHERE o.message_id=?1 AND o.effective_revision<=?2 "
            "AND o.effective_revision>COALESCE(("
            "SELECT MAX(v.revision) FROM message_versions v "
            "WHERE v.message_id=?1 AND v.revision<?2 AND v.text IS NOT ''"
            "),0) "
            "AND json_type(o.payload_json, '$.forwarded_text')='text' ORDER BY o.id LIMIT 1",
            (message_id, revision),
        ).fetchone()
        return row[0] if row else None

    def get_message(self, key: MessageKey) -> MessageRecord | None:
        """Полный ключ, текущая версия и метки сообщения в одном снимке чтения."""
        identity = self._message_key(key)
        with self._read():
            cursor = self._connection.execute(
                'SELECT * FROM messages WHERE source_system=? AND identity_namespace=? '
                'AND chat_id=? AND source_message_id=?', identity)
            row = cursor.fetchone()
            if row is None:
                return None
            values = self._record_values(cursor, row, ('first_seen_at', 'last_seen_at', 'last_present_at'))
            versions = self._version_records(self._connection.execute(
                'SELECT * FROM message_versions WHERE message_id=? ORDER BY revision DESC LIMIT 1',
                (values['id'],)))
            if not versions:
                raise StorageError('У сообщения отсутствует текущая версия.')
            return MessageRecord(**values, current_version=versions[0])

    def list_versions(self, key: MessageKey) -> list[MessageVersionRecord]:
        """Все версии по возрастанию revision, без пагинации."""
        identity = self._message_key(key)
        with self._read():
            cursor = self._connection.execute(
                'SELECT v.* FROM message_versions v JOIN messages m ON m.id=v.message_id '
                'WHERE m.source_system=? AND m.identity_namespace=? AND m.chat_id=? '
                'AND m.source_message_id=? ORDER BY v.revision ASC', identity)
            return self._version_records(cursor)

    def list_run_observations(self, run_id: int) -> list[ObservationRecord]:
        """Все наблюдения выбранного запуска по id, с исходной effective_revision."""
        _run_id(run_id)
        with self._read():
            self._fetch_run(run_id)  # Отличаем неизвестный запуск от существующего пустого.
            cursor = self._connection.execute(
                'SELECT o.*,m.source_message_id FROM observations o JOIN messages m ON m.id=o.message_id '
                'WHERE o.run_id=? ORDER BY o.id ASC', (run_id,))
            result = []
            for row in cursor.fetchall():
                values = self._record_values(cursor, row, ('observed_at', 'recorded_at'))
                values['payload'] = json.loads(values.pop('payload_json'))
                values['conflicts'] = tuple(json.loads(values.pop('conflicts_json')))
                result.append(ObservationRecord(**values))
            return result

    def _fetch_run(self, run_id: int) -> RunRecord:
        row = self._connection.execute(
            "SELECT id,source_system,identity_namespace,chat_id,adapter,started_at,finished_at,"
            "status,requested_from,requested_to,coverage_status,coverage_reason,error_code "
            "FROM runs WHERE id=?", (run_id,),
        ).fetchone()
        if row is None:
            raise RunNotFoundError("Запуск не найден.")
        try:
            return RunRecord(
                *row[:4], Adapter(row[4]), _utc(row[5]), _utc(row[6]) if row[6] is not None else None,
                RunStatus(row[7]), _utc(row[8]) if row[8] is not None else None,
                _utc(row[9]) if row[9] is not None else None, CoverageStatus(row[10]), row[11], row[12],
            )
        except (ValueError, ValidationError) as exc:
            raise StorageError("Некорректное представление запуска в БД.") from exc

    def get_run(self, run_id: int) -> RunRecord:
        """Прочитать неизменяемый снимок запуска, ничего не обновляя."""
        _run_id(run_id)
        try:
            return self._fetch_run(run_id)
        except sqlite3.Error as exc:
            raise _sql_error(exc) from exc

    def observe(self, run_id: int, observation_key: str,
                observation: MessageObservation) -> ObservationResult:
        """Атомарное наблюдение: inserted/updated/no_change либо точный retry."""
        _run_id(run_id)
        _nonempty(observation_key)
        if not isinstance(observation, MessageObservation):
            raise ValidationError('Ожидается MessageObservation.')
        key = observation.key
        scope = (key.source_system, key.identity_namespace, key.chat_id)
        observed = _utc_text(observation.observed_at)
        payload = observation.payload()
        with self._write():
            if (observation.author is not None and observation.author.origin == 'reply_panel'
                    and self._connection.execute('PRAGMA user_version').fetchone()[0] < AUTHOR_SCHEMA_VERSION):
                raise ValidationError('reply_panel requires explicit verified-backup schema extension')
            previous = self._connection.execute(
                'SELECT o.message_id,o.id,o.result,o.effective_revision,o.conflicts_json,'
                'o.source_system,o.identity_namespace,o.chat_id,m.source_message_id,'
                'o.observed_at,o.payload_json FROM observations o JOIN messages m ON m.id=o.message_id '
                'WHERE o.run_id=? AND o.observation_key=?', (run_id, observation_key),
            ).fetchone()
            if previous is not None:
                if (previous[5:9] != (*scope, key.source_message_id)
                        or previous[9] != observed or json.loads(previous[10]) != json.loads(payload)):
                    raise IdempotencyConflictError('Другой вход с прежним ключом наблюдения.')
                return ObservationResult(*previous[:4], tuple(json.loads(previous[4])))
            run = self._fetch_run(run_id)
            if scope != (run.source_system, run.identity_namespace, run.chat_id):
                raise ScopeMismatchError('Наблюдение не принадлежит области запуска.')
            if run.status != RunStatus.RUNNING:
                raise RunStateError('Новое наблюдение требует running-запуска.')
            message = self._connection.execute(
                'SELECT id,last_seen_at,last_present_at FROM messages WHERE source_system=? AND identity_namespace=? '
                'AND chat_id=? AND source_message_id=?', (*scope, key.source_message_id),
            ).fetchone()
            if message is not None:
                return self._observe_existing(run_id, observation_key, observation, payload, message)
            if observation.availability.state != 'present':
                raise ValidationError('Новое сообщение требует present.')
            recorded = _utc_text(self._service_time())
            message_id = self._connection.execute(
                'INSERT INTO messages(source_system,identity_namespace,chat_id,source_message_id,'
                'first_seen_at,last_seen_at,last_present_at) VALUES(?,?,?,?,?,?,?)',
                (*scope, key.source_message_id, observed, observed, observed),
            ).lastrowid
            edit = observation.source_edit
            conflicts = ('source_edit_unkeyed',) if edit is not None and edit.event_key is None else ()
            observation_id = self._connection.execute(
                'INSERT INTO observations(run_id,message_id,source_system,identity_namespace,chat_id,'
                'observation_key,observed_at,recorded_at,payload_json,result,effective_revision,conflicts_json) '
                "VALUES(?,?,?,?,?,?,?,?,?,'inserted',1,?)",
                (run_id, message_id, *scope, observation_key, observed, recorded, payload, json.dumps(conflicts)),
            ).lastrowid
            time = observation.message_time
            identified_edit = edit is not None and edit.event_key is not None
            edited_time = edit.edited_time if identified_edit else None
            self._connection.execute(
                'INSERT INTO message_versions(message_id,revision,created_by_observation_id,recorded_at,'
                'text,author_name,author_name_origin,message_time_raw,message_time_value,message_time_precision,'
                'message_time_zone,availability,last_source_edit_detected_at,source_edit_event_key,'
                'source_edit_evidence_raw,source_edited_at_raw,source_edited_at_value,'
                'source_edited_at_precision,source_edited_at_zone) VALUES(?,1,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (message_id, observation_id, recorded,
                 observation.text.value if accepts_text(observation) else None,
                 observation.author.name if observation.author else None,
                 observation.author.origin if observation.author else None,
                 time.raw if time else None, time.value if time else None,
                 time.precision if time else 'unknown', time.zone if time else None,
                 'present', observed if identified_edit else None,
                 edit.event_key if identified_edit else None, edit.raw if identified_edit else None,
                 edited_time.raw if edited_time else None, edited_time.value if edited_time else None,
                 edited_time.precision if edited_time else 'unknown', edited_time.zone if edited_time else None),
            )
            result = ObservationResult(message_id, observation_id, 'inserted', 1, conflicts)
        return result

    def _observe_existing(self, run_id, observation_key, observation, payload, message):
        """Вызывается только внутри защищённой транзакции observe."""
        message_id, last_seen, last_present = message
        observed = _utc_text(observation.observed_at)
        if observation.observed_at < _utc(last_seen):
            raise StaleObservationError('Наблюдение старше последнего принятого для сообщения.')
        cursor = self._connection.execute(
            'SELECT * FROM message_versions WHERE message_id=? ORDER BY revision DESC LIMIT 1', (message_id,))
        row = cursor.fetchone()
        if row is None:
            raise StorageError('У сообщения отсутствует принятая версия.')
        version = dict(zip((column[0] for column in cursor.description), row))
        revision = version.pop('revision')
        for name in ('message_id', 'created_by_observation_id', 'recorded_at'):
            version.pop(name)
        previous_event = None
        edit = observation.source_edit
        if edit is not None and edit.event_key is not None:
            # Ищем по всей истории сообщения, включая разные run_id.
            for (historical_payload,) in self._connection.execute(
                    'SELECT payload_json FROM observations WHERE message_id=? ORDER BY id', (message_id,)):
                candidate = json.loads(historical_payload)['source_edit']
                if candidate is not None and candidate['event_key'] == edit.event_key:
                    previous_event = candidate
                    break
        merged, conflicts = merge_snapshot(version, observation, previous_event)
        changed = merged != version
        effective_revision = revision + int(changed)
        outcome = 'updated' if changed else 'no_change'
        recorded = _utc_text(self._service_time())
        scope = observation.key
        observation_id = self._connection.execute(
            'INSERT INTO observations(run_id,message_id,source_system,identity_namespace,chat_id,'
            'observation_key,observed_at,recorded_at,payload_json,result,effective_revision,conflicts_json) '
            'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
            (run_id, message_id, scope.source_system, scope.identity_namespace, scope.chat_id,
             observation_key, observed, recorded, payload, outcome, effective_revision, json.dumps(conflicts)),
        ).lastrowid
        if changed:
            values = dict(message_id=message_id, revision=effective_revision,
                          created_by_observation_id=observation_id, recorded_at=recorded, **merged)
            columns = ','.join(values)
            placeholders = ','.join('?' for _ in values)
            self._connection.execute(f'INSERT INTO message_versions({columns}) VALUES({placeholders})',
                                     tuple(values.values()))
        self._connection.execute(
            'UPDATE messages SET last_seen_at=?,last_present_at=? WHERE id=?',
            (observed, observed if observation.availability.state == 'present' else last_present, message_id))
        return ObservationResult(message_id, observation_id, outcome, effective_revision, conflicts)

    def finish_run(self, run_id: int, status: str | RunStatus,
                   coverage_status: str | CoverageStatus = CoverageStatus.UNKNOWN,
                   coverage_reason: str | None = None, error_code: str | None = None) -> RunRecord:
        """Завершить только running → succeeded/failed. Повтор — ошибка, не retry."""
        try:
            status = RunStatus(status)
        except (ValueError, TypeError) as exc:
            raise ValidationError("Неизвестный статус запуска.") from exc
        if status not in (RunStatus.SUCCEEDED, RunStatus.FAILED):
            raise RunStateError("finish_run допускает только succeeded или failed.")
        return self._finish(run_id, status, coverage_status, coverage_reason, error_code)

    def mark_interrupted(self, run_id: int,
                         coverage_status: str | CoverageStatus = CoverageStatus.UNKNOWN,
                         coverage_reason: str | None = None) -> RunRecord:
        """Явно прервать выбранный running; возраст не доказывает прерывание."""
        return self._finish(run_id, RunStatus.INTERRUPTED, coverage_status, coverage_reason, None)

    def _finish(self, run_id, status, coverage_status, coverage_reason, error_code) -> RunRecord:
        _run_id(run_id)
        try:
            coverage = CoverageStatus(coverage_status)
        except (ValueError, TypeError) as exc:
            raise ValidationError("Неизвестная оценка полноты.") from exc
        if coverage_reason is not None:
            _nonempty(coverage_reason, meaningful=True)
        if error_code is not None:
            _nonempty(error_code, meaningful=True)
        with self._write():
            current = self._fetch_run(run_id)
            if current.status != RunStatus.RUNNING:
                raise RunStateError("Завершённый запуск нельзя завершить повторно.")
            if coverage != CoverageStatus.UNKNOWN and current.requested_from is None:
                raise ValidationError("Для запуска без периода полнота должна быть unknown.")
            if coverage != CoverageStatus.UNKNOWN and coverage_reason is None:
                raise ValidationError("Для partial/complete требуется основание.")
            if coverage == CoverageStatus.COMPLETE and status != RunStatus.SUCCEEDED:
                raise ValidationError("complete допустим только при succeeded.")
            if (status == RunStatus.FAILED) != (error_code is not None):
                raise ValidationError("error_code требуется только для failed.")
            finished = self._service_time()
            if finished < current.started_at:
                raise ValidationError("Часы завершения раньше начала запуска.")
            self._connection.execute(
                "UPDATE runs SET status=?,finished_at=?,coverage_status=?,coverage_reason=?,error_code=? "
                "WHERE id=?", (str(status), _utc_text(finished), str(coverage),
                               coverage_reason, error_code, run_id),
            )
            result = self._fetch_run(run_id)
        return result

    def close(self) -> None:
        """Закрыть соединение; незавершённая SQL-транзакция откатывается."""
        self._connection.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()


def open_store(path: str | Path, create: bool = False, *,
               clock: Callable[[], datetime] | None = None) -> Store:
    """Открыть локальную БД; create разрешает создание файла/схемы, не перезапись."""
    if (not isinstance(path, (str, Path)) or not str(path)
            or "\x00" in str(path) or type(create) is not bool):
        raise ValidationError("Ожидаются путь к файлу и логический параметр create.")
    if clock is not None and not callable(clock):
        raise ValidationError("clock должен быть функцией без аргументов.")
    target = Path(path).absolute()
    if str(target).startswith(("\\\\", "//")) or target.name == ":memory:":
        raise ValidationError("Требуется файл на локальном диске.")
    connection = None
    try:
        _expected_schema()  # Проверка доступности STRICT/JSON в памяти, до создания файла.
        _check_sidecars(target)
        existed = target.exists()
        if existed:
            empty = _preflight(target)
            if empty and not create:
                raise UnsupportedSchemaError("Пустой файл не содержит схему хранилища.")
        elif not create:
            raise DatabaseNotFoundError("SQLite-БД отсутствует; создание не разрешено.")

        # Режим rw не создаёт пропавший между проверками существующий файл.
        # Новое имя резервируется через x, чтобы не открыть чужой файл в гонке создания.
        if not existed:
            with target.open("xb"):
                pass
        _check_sidecars(target)
        connection = sqlite3.connect(
            target.as_uri() + "?mode=rw", uri=True, autocommit=True, timeout=5.0,
        )
        connection.execute("PRAGMA foreign_keys = ON")
        if connection.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
            raise StorageError("SQLite не включила внешние ключи.")
        connection.execute("BEGIN IMMEDIATE")
        try:
            empty = _check_schema(connection)  # Повторная проверка под write-lock.
            if empty:
                if not create:
                    raise UnsupportedSchemaError("БД не содержит схему хранилища.")
                _initialize(connection)
            connection.execute("COMMIT")
        except BaseException:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        # journal_mode никогда не переключается у неподдерживаемой БД.
        if connection.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
            raise UnsupportedSchemaError("Поддерживается только DELETE journal.")
        connection.execute("PRAGMA synchronous = FULL")
        return Store(connection, clock=clock if clock is not None else _now_utc)
    except sqlite3.Error as exc:
        if connection is not None:
            connection.close()
        code = getattr(exc, "sqlite_errorcode", 0) & 0xFF
        if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise StorageBusyError("SQLite-БД занята.") from exc
        if code in (sqlite3.SQLITE_NOTADB, sqlite3.SQLITE_CORRUPT):
            raise UnsupportedSchemaError("Повреждённый или посторонний файл SQLite.") from exc
        raise StorageError("Ошибка открытия или инициализации SQLite-БД.") from exc
    except OSError as exc:
        if connection is not None:
            connection.close()
        raise StorageError("Недоступен путь SQLite-БД.") from exc
    except BaseException:
        if connection is not None:
            connection.close()
        raise

"""Жизненный цикл только запусков: временные БД, никакого MAX/сообщений."""

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta
import sqlite3

import pytest

from max_logistics_collector.storage import (
    Adapter, CoverageStatus, RequestedPeriod, RunNotFoundError, RunScope, RunStateError,
    RunStatus, StorageBusyError, StorageError, ValidationError, open_store,
)


T = datetime(2030, 1, 2, 12, 0, tzinfo=UTC)
SCOPE = RunScope("max", "max_link", "SyntheticChat")
PERIOD = RequestedPeriod("2029-12-01T00:00:00+03:00", "2029-12-02T00:00:00+03:00")


class Clock:
    def __init__(self):
        self.value = T

    def __call__(self):
        return self.value


@pytest.fixture
def store(tmp_path):
    clock = Clock()
    with open_store(tmp_path / "runs.sqlite3", create=True, clock=clock) as opened:
        yield opened, clock


def rows(store):
    return store._connection.execute("SELECT * FROM runs ORDER BY id").fetchall()


def test_start_read_reopen_and_immutable_scope(tmp_path):
    path = tmp_path / "runs.sqlite3"
    with open_store(path, create=True, clock=lambda: T) as opened:
        run_id = opened.start_run(SCOPE, Adapter.BROWSER, PERIOD)
        record = opened.get_run(run_id)
        assert record.status == RunStatus.RUNNING
        assert record.coverage_status == CoverageStatus.UNKNOWN
        assert record.finished_at is None
        assert record.started_at == T
        assert record.requested_from == datetime(2029, 11, 30, 21, tzinfo=UTC)
        assert record.requested_to == datetime(2029, 12, 1, 21, tzinfo=UTC)
        assert record.chat_id == "SyntheticChat"
        assert record.adapter == Adapter.BROWSER
        with pytest.raises(FrozenInstanceError):
            record.chat_id = "changed"
        with pytest.raises(FrozenInstanceError):
            SCOPE.chat_id = "changed"
    with open_store(path) as reopened:
        assert reopened.get_run(run_id) == record
        assert reopened._connection.execute("SELECT started_at FROM runs").fetchone() == (
            "2030-01-02T12:00:00.000000Z",
        )


@pytest.mark.parametrize("source,namespace,chat", [
    ("other", "max_link", "chat"), ("max", "bot_guessed", "chat"),
    ("MAX", "max_link", "chat"), ("max", "max_link", ""),
    ("max", "max_link", None), ("max", "max_link", "bad\x00id"),
])
def test_invalid_scope(source, namespace, chat):
    with pytest.raises(ValidationError):
        RunScope(source, namespace, chat)


@pytest.mark.parametrize("start,end", [
    ("2030-02-30T00:00:00Z", "2030-03-01T00:00:00Z"),
    ("2030-01-01T25:00:00Z", "2030-01-02T00:00:00Z"),
    ("2030-01-01T00:00:00", "2030-01-02T00:00:00Z"),
    (T.replace(tzinfo=None), T + timedelta(days=1)),
    ("2030-01-01", "2030-01-02"),
    (T, T), (T, T - timedelta(seconds=1)),
    ("2030-01-02T15:00:00+03:00", "2030-01-02T12:00:00Z"),
    ("2030-01-02T15:00:00+03:00", "2030-01-02T11:59:59Z"),
    (None, T), (T, None),
])
def test_invalid_period(start, end):
    with pytest.raises(ValidationError):
        RequestedPeriod(start, end)


def test_period_compared_as_instants_not_local_strings():
    period = RequestedPeriod("2030-01-02T15:00:00+03:00", "2030-01-02T14:00:00+01:00")
    assert period.requested_from == T
    assert period.requested_to == T + timedelta(hours=1)


@pytest.mark.parametrize("operation", ["get_run", "finish_run", "mark_interrupted"])
def test_unknown_run_id(store, operation):
    opened, _ = store
    with pytest.raises(RunNotFoundError):
        if operation == "finish_run":
            opened.finish_run(123, "succeeded")
        else:
            getattr(opened, operation)(123)
    assert rows(opened) == []


@pytest.mark.parametrize("bad_id", [0, -1, True, "1", 2**63])
def test_invalid_run_id(store, bad_id):
    with pytest.raises(ValidationError):
        store[0].get_run(bad_id)


@pytest.mark.parametrize("status", ["succeeded", "failed", "interrupted"])
@pytest.mark.parametrize("coverage", ["unknown", "partial", "complete"])
@pytest.mark.parametrize("with_period", [False, True])
def test_status_coverage_period_matrix(store, status, coverage, with_period):
    opened, clock = store
    run_id = opened.start_run(SCOPE, "bot", PERIOD if with_period else None)
    before = rows(opened)
    clock.value = T + timedelta(seconds=1)
    allowed = (coverage == "unknown" or with_period and
               (coverage == "partial" or status == "succeeded"))

    def finish():
        if status == "interrupted":
            return opened.mark_interrupted(run_id, coverage, "synthetic basis")
        return opened.finish_run(run_id, status, coverage, "synthetic basis",
                                 "synthetic_error" if status == "failed" else None)

    if not allowed:
        with pytest.raises(ValidationError):
            finish()
        assert rows(opened) == before
    else:
        record = finish()
        assert record.status == status
        assert record.coverage_status == coverage
        assert record.started_at == T
        assert record.finished_at == clock.value
        assert record.chat_id == SCOPE.chat_id and record.adapter == "bot"
        assert record.source_system == SCOPE.source_system
        assert record.identity_namespace == SCOPE.identity_namespace
        assert record.requested_from == (PERIOD.requested_from if with_period else None)


@pytest.mark.parametrize("terminal", ["succeeded", "failed", "interrupted"])
@pytest.mark.parametrize("attempt", ["running", "succeeded", "failed", "interrupted"])
def test_terminal_runs_cannot_be_rewritten(store, terminal, attempt):
    opened, _ = store
    run_id = opened.start_run(SCOPE, "browser", PERIOD)
    if terminal == "interrupted":
        opened.mark_interrupted(run_id)
    else:
        opened.finish_run(run_id, terminal, error_code="synthetic" if terminal == "failed" else None)
    before = rows(opened)
    with pytest.raises(RunStateError):
        if attempt == "interrupted":
            opened.mark_interrupted(run_id)
        else:
            opened.finish_run(run_id, attempt, error_code="synthetic" if attempt == "failed" else None)
    assert rows(opened) == before


@pytest.mark.parametrize("status", ["running", "interrupted"])
def test_finish_rejects_non_finish_targets(store, status):
    opened, _ = store
    run_id = opened.start_run(SCOPE, "browser")
    before = rows(opened)
    with pytest.raises(RunStateError):
        opened.finish_run(run_id, status)
    assert rows(opened) == before


@pytest.mark.parametrize("coverage", ["partial", "complete"])
@pytest.mark.parametrize("reason", [None, "", " \t\n", 123])
def test_coverage_requires_meaningful_reason(store, coverage, reason):
    opened, _ = store
    run_id = opened.start_run(SCOPE, "browser", PERIOD)
    before = rows(opened)
    with pytest.raises(ValidationError):
        opened.finish_run(run_id, "succeeded", coverage, reason)
    assert rows(opened) == before


@pytest.mark.parametrize("status,coverage,error", [
    ("failed", "unknown", None), ("failed", "unknown", ""),
    ("failed", "unknown", "  "), ("succeeded", "unknown", "unexpected"),
    ("wrong", "unknown", None), ("succeeded", "wrong", None),
])
def test_invalid_completion_fields_atomic(store, status, coverage, error):
    opened, _ = store
    run_id = opened.start_run(SCOPE, "browser", PERIOD)
    before = rows(opened)
    with pytest.raises(ValidationError):
        opened.finish_run(run_id, status, coverage, error_code=error)
    assert rows(opened) == before


def test_success_default_unknown_and_loss_of_response(tmp_path):
    path = tmp_path / "lost-response.sqlite3"
    with open_store(path, create=True, clock=lambda: T) as opened:
        run_id = opened.start_run(SCOPE, "browser", PERIOD)
        opened.finish_run(run_id, "succeeded")  # Ответ вызывающая сторона не получила.
    with open_store(path) as reopened:
        result = reopened.get_run(run_id)
        assert result.status == "succeeded"
        assert result.coverage_status == "unknown"
        assert result.finished_at == T
        with pytest.raises(RunStateError):
            reopened.finish_run(run_id, "succeeded")
        assert reopened.get_run(run_id) == result


def test_interrupted_is_explicit_selected_and_not_age_based(tmp_path):
    path = tmp_path / "explicit.sqlite3"
    with open_store(path, create=True, clock=lambda: T) as opened:
        first = opened.start_run(SCOPE, "browser")
        second = opened.start_run(RunScope("max", "max_link", "OtherChat"), "bot")
    called = []

    def future_clock():
        called.append(True)
        return T + timedelta(days=365)

    with open_store(path, clock=future_clock) as reopened:
        assert called == []  # Открытие и чтение не используют часы для восстановления.
        assert reopened.get_run(first).status == reopened.get_run(second).status == "running"
        reopened.mark_interrupted(first)
        assert reopened.get_run(first).status == "interrupted"
        assert reopened.get_run(second).status == "running"
        assert called == [True]


def test_clocks_utc_and_backwards_rejected(store):
    opened, clock = store
    clock.value = datetime.fromisoformat("2030-01-02T15:00:00+03:00")
    run_id = opened.start_run(SCOPE, "browser")
    assert opened.get_run(run_id).started_at == T
    before = rows(opened)
    clock.value = T - timedelta(microseconds=1)
    with pytest.raises(ValidationError):
        opened.finish_run(run_id, "succeeded")
    assert rows(opened) == before
    clock.value = T.replace(tzinfo=None)
    with pytest.raises(ValidationError):
        opened.start_run(SCOPE, "browser")
    assert rows(opened) == before


def test_invalid_start_and_clock_leave_no_rows(store, tmp_path):
    opened, clock = store
    for scope, adapter, period in (({}, "browser", None), (SCOPE, "guessed", None),
                                   (SCOPE, "browser", "not-a-period")):
        with pytest.raises(ValidationError):
            opened.start_run(scope, adapter, period)
    clock.value = "not-a-clock-datetime"
    with pytest.raises(ValidationError):
        opened.start_run(SCOPE, "browser")
    assert rows(opened) == []
    with pytest.raises(ValidationError):
        open_store(tmp_path / "should-not-exist.db", create=True, clock=123)
    assert not (tmp_path / "should-not-exist.db").exists()


@pytest.mark.parametrize("operation", ["insert", "update"])
def test_sql_error_after_write_rolls_back(store, operation):
    opened, _ = store
    run_id = opened.start_run(SCOPE, "browser")
    before = rows(opened)
    event = "INSERT" if operation == "insert" else "UPDATE"
    opened._connection.execute(
        f"CREATE TRIGGER synthetic_failure AFTER {event} ON runs "
        "BEGIN SELECT RAISE(FAIL,'synthetic'); END"
    )
    with pytest.raises(StorageError):
        if operation == "insert":
            opened.start_run(SCOPE, "browser")
        else:
            opened.finish_run(run_id, "succeeded")
    assert rows(opened) == before
    assert not opened._connection.in_transaction
    opened._connection.execute("DROP TRIGGER synthetic_failure")
    opened.finish_run(run_id, "succeeded")  # Соединение пригодно после отката.


def test_locked_writer_has_no_partial_change(store, tmp_path):
    opened, _ = store
    run_id = opened.start_run(SCOPE, "browser")
    before = rows(opened)
    blocker = sqlite3.connect(tmp_path / "runs.sqlite3", autocommit=True)
    try:
        blocker.execute("BEGIN IMMEDIATE")
        with pytest.raises(StorageBusyError):
            opened.finish_run(run_id, "succeeded")
    finally:
        blocker.execute("ROLLBACK")
        blocker.close()
    assert rows(opened) == before
    assert not opened._connection.in_transaction
    opened.finish_run(run_id, "succeeded")


@pytest.mark.parametrize("column", ["started_at", "finished_at"])
def test_invalid_stored_time_is_not_null_or_repaired(store, column):
    opened, _ = store
    run_id = opened.start_run(SCOPE, "browser")
    if column == "finished_at":
        opened.finish_run(run_id, "succeeded")
    # Синтетическая запись через SQL обходит будущую/текущую валидацию API.
    opened._connection.execute(f"UPDATE runs SET {column}='' WHERE id=?", (run_id,))
    before = rows(opened)
    with pytest.raises(StorageError):
        opened.get_run(run_id)
    assert rows(opened) == before

"""Контракт схемы: файловые БД и искусственные строки, без MAX."""

from pathlib import Path
import sqlite3

import pytest

from max_logistics_collector.storage import (
    DatabaseNotFoundError, StorageBusyError, StorageError,
    UnsupportedSchemaError, ValidationError, open_store,
)
import max_logistics_collector.storage.sqlite as storage_module

T = "2030-01-02T12:34:00.000000Z"


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "test.sqlite3"
    with open_store(path, create=True):
        pass
    con = sqlite3.connect(path, autocommit=True)
    con.execute("PRAGMA foreign_keys=ON")
    try:
        yield path, con
    finally:
        con.close()


def run(con, id=1, chat="chat", **fields):
    values = dict(id=id, source_system="max", identity_namespace="max_link",
                  chat_id=chat, adapter="browser", started_at=T)
    values.update(fields)
    insert(con, "runs", values)


def message(con, id=1, chat="chat", key="msg", **fields):
    values = dict(id=id, source_system="max", identity_namespace="max_link",
                  chat_id=chat, source_message_id=key, first_seen_at=T, last_seen_at=T)
    values.update(fields)
    insert(con, "messages", values)


def observation(con, id=1, run_id=1, message_id=1, chat="chat", **fields):
    values = dict(id=id, run_id=run_id, message_id=message_id,
                  source_system="max", identity_namespace="max_link", chat_id=chat,
                  observation_key=f"op-{id}", observed_at=T, recorded_at=T,
                  payload_json="{}", result="inserted", effective_revision=1)
    values.update(fields)
    insert(con, "observations", values)


def version(con, message_id=1, revision=1, creator=1, **fields):
    values = dict(message_id=message_id, revision=revision,
                  created_by_observation_id=creator, recorded_at=T)
    values.update(fields)
    insert(con, "message_versions", values)


def insert(con, table, fields):
    # Только имена таблиц/полей из самого теста; значения всегда параметры.
    con.execute(f"INSERT INTO {table} ({','.join(fields)}) "
                f"VALUES ({','.join('?' for _ in fields)})", tuple(fields.values()))


def pair(con):
    run(con)
    message(con)
    con.execute("BEGIN IMMEDIATE")
    observation(con)
    version(con)
    con.execute("COMMIT")


def test_create_close_reopen_and_settings(tmp_path):
    path = tmp_path / "space # percent %.sqlite3"
    store = open_store(str(path), create=True)
    con = store._connection
    assert con.autocommit is True
    assert con.execute("PRAGMA user_version").fetchone() == (1,)
    assert con.execute("PRAGMA foreign_keys").fetchone() == (1,)
    assert con.execute("PRAGMA journal_mode").fetchone() == ("delete",)
    assert con.execute("PRAGMA synchronous").fetchone() == (2,)
    assert con.execute("PRAGMA busy_timeout").fetchone() == (5000,)
    store.close()
    store.close()
    with pytest.raises(sqlite3.ProgrammingError):
        con.execute("SELECT 1")
    with open_store(path) as reopened:
        assert reopened._connection.execute("PRAGMA user_version").fetchone() == (1,)


def test_missing_does_not_create(tmp_path):
    path = tmp_path / "missing.sqlite3"
    with pytest.raises(DatabaseNotFoundError):
        open_store(path)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("kind", ["foreign", "newer", "corrupt", "empty", "changed"])
@pytest.mark.parametrize("create", [False, True])
def test_reject_without_modification(tmp_path, kind, create):
    path = tmp_path / "input.sqlite3"
    if kind == "corrupt":
        path.write_bytes(b"not a SQLite file\x00" * 40)
    elif kind == "empty":
        path.touch()
        if create:  # Явная инициализация существующего пустого файла разрешена.
            with open_store(path, create=True):
                pass
            return
    else:
        if kind in ("newer", "changed"):
            open_store(path, create=True).close()
        con = sqlite3.connect(path)
        if kind == "newer":
            con.execute("PRAGMA user_version=999")
        else:
            con.execute("CREATE TABLE unrelated (value TEXT)")
            con.execute("INSERT INTO unrelated VALUES ('synthetic')")
        con.commit()
        con.close()
    before = path.read_bytes()
    names = set(tmp_path.iterdir())
    with pytest.raises(UnsupportedSchemaError):
        open_store(path, create=create)
    assert path.read_bytes() == before
    assert set(tmp_path.iterdir()) == names
    # Windows не позволит заменить файл с оставшимся открытым дескриптором.
    path.rename(tmp_path / "released.sqlite3")


def test_rollback_initialization_and_retry(tmp_path, monkeypatch):
    path = tmp_path / "retry.sqlite3"
    original = storage_module._initialize

    def fail(con):
        original(con)  # В том числе user_version уже изменён в транзакции.
        con.execute("CREATE TABLE invalid syntax")

    with monkeypatch.context() as patch:
        patch.setattr(storage_module, "_initialize", fail)
        with pytest.raises(StorageError):
            open_store(path, create=True)
    con = sqlite3.connect(path)
    assert con.execute("SELECT name FROM sqlite_schema").fetchall() == []
    assert con.execute("PRAGMA user_version").fetchone() == (0,)
    con.close()
    with open_store(path, create=True):
        pass


def test_schema_tables_indexes_and_strict(db):
    _, con = db
    tables = {r[1]: r[5] for r in con.execute("PRAGMA table_list") if r[1] != "sqlite_schema"}
    assert {"messages", "runs", "observations", "message_versions"} <= tables.keys()
    assert all(tables[t] == 1 for t in ("messages", "runs", "observations", "message_versions"))
    indexes = {r[1] for r in con.execute("PRAGMA index_list(observations)")}
    assert {"observations_message_order", "observations_message_time"} <= indexes
    assert [r[2] for r in con.execute("PRAGMA index_info(observations_message_time)")] == [
        "message_id", "observed_at"
    ]


def test_identifiers_unique_case_sensitive_and_chat_scoped(db):
    _, con = db
    message(con, key="AbC")
    message(con, id=2, key="abc")
    message(con, id=3, chat="other", key="AbC")
    with pytest.raises(sqlite3.IntegrityError):
        message(con, id=4, key="AbC")
    with pytest.raises(sqlite3.IntegrityError):
        message(con, id=5, key="AbC", identity_namespace="unverified_bot")


@pytest.mark.parametrize("fields", [
    {"chat_id": ""}, {"source_system": "other"}, {"adapter": "unknown"},
    {"started_at": None}, {"status": "invalid"}, {"coverage_status": "invalid"},
    {"status": "running", "finished_at": T}, {"status": "succeeded"},
    {"requested_from": T}, {"requested_from": T, "requested_to": T},
    {"coverage_status": "partial"}, {"status": "failed", "finished_at": T},
    {"error_code": "unexpected"}, {"id": "not-an-integer"}, {"chat_id": b"blob"},
])
def test_run_constraints(db, fields):
    with pytest.raises(sqlite3.IntegrityError):
        run(db[1], **fields)


@pytest.mark.parametrize("status", ["running", "succeeded", "failed", "interrupted"])
@pytest.mark.parametrize("coverage", ["unknown", "partial", "complete"])
def test_status_coverage_matrix(db, status, coverage):
    fields = dict(status=status, coverage_status=coverage)
    if status != "running":
        fields["finished_at"] = T
    if status == "failed":
        fields["error_code"] = "synthetic_error"
    if coverage != "unknown":
        fields["coverage_reason"] = "synthetic evidence"
    if coverage == "complete":
        fields.update(requested_from="2030-01-01T00:00:00.000000Z", requested_to=T)
    allowed = (status == "succeeded" or coverage == "unknown"
               or status in ("failed", "interrupted") and coverage == "partial")
    if allowed:
        run(db[1], **fields)
    else:
        with pytest.raises(sqlite3.IntegrityError):
            run(db[1], **fields)


def test_deferred_sequence_and_unresolved_commit(db):
    _, con = db
    run(con)
    message(con)
    con.execute("BEGIN")
    observation(con)
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("COMMIT")
    assert con.in_transaction
    con.execute("ROLLBACK")
    assert con.execute("SELECT count(*) FROM observations").fetchone() == (0,)
    con.execute("BEGIN")
    observation(con)
    version(con)
    con.execute("COMMIT")
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize("mismatch", ["run_chat", "message_chat", "creator_message", "effective_message"])
def test_composite_foreign_keys(db, mismatch):
    _, con = db
    pair(con)
    run(con, id=2, chat="other")
    message(con, id=2, chat="other")
    con.execute("BEGIN")
    try:
        with pytest.raises(sqlite3.IntegrityError):
            if mismatch == "run_chat":
                observation(con, id=2, run_id=2)
            elif mismatch == "message_chat":
                observation(con, id=2, message_id=2)
            elif mismatch == "creator_message":
                version(con, message_id=2, creator=1)
            else:
                # Область верна, но у сообщения 2 нет своей revision 1.
                observation(con, id=2, run_id=2, message_id=2, chat="other")
                con.execute("COMMIT")
    finally:
        if con.in_transaction:
            con.execute("ROLLBACK")


@pytest.mark.parametrize("fields", [
    {"revision": 0}, {"text": b"blob"}, {"recorded_at": None},
    {"availability": "missing"}, {"author_name": "synthetic"},
    {"author_name_origin": "profile"},
    {"author_name": "synthetic", "author_name_origin": "guessed"},
    {"message_time_precision": "millisecond"},
    {"message_time_value": "2030-01-02"},
    {"message_time_precision": "minute", "message_time_value": "2030-01-02T12:34"},
    {"message_time_precision": "date", "message_time_value": "2030-01-02",
     "message_time_raw": "synthetic", "message_time_zone": "+03:00"},
    {"source_edited_at_value": "2030-01-02"},
    {"source_edit_event_key": "event"},
    {"last_source_edit_detected_at": T},
])
def test_version_constraints(db, fields):
    _, con = db
    run(con)
    message(con)
    con.execute("BEGIN")
    observation(con)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            version(con, **fields)
    finally:
        con.execute("ROLLBACK")


@pytest.mark.parametrize("fields", [
    {"observation_key": ""}, {"payload_json": "bad-json"},
    {"conflicts_json": "{}"}, {"result": "deleted"},
    {"effective_revision": 0}, {"run_id": None},
])
def test_observation_constraints(db, fields):
    _, con = db
    pair(con)
    with pytest.raises(sqlite3.IntegrityError):
        observation(con, id=2, **fields)


def test_observation_key_unique_but_not_global(db):
    _, con = db
    pair(con)
    with pytest.raises(sqlite3.IntegrityError):
        observation(con, id=2, observation_key="op-1")
    run(con, id=2)
    observation(con, id=2, run_id=2, observation_key="op-1", result="no_change")
    observation(con, id=3, observation_key="OP-1", result="no_change")


def test_close_rolls_back_and_open_does_not_recover_runs(db):
    path, con = db
    run(con)
    store = open_store(path)
    store._connection.execute("BEGIN")
    store._connection.execute("UPDATE runs SET chat_id='uncommitted'")
    store.close()
    assert con.execute("SELECT chat_id,status FROM runs").fetchone() == ("chat", "running")
    with open_store(path):
        pass
    assert con.execute("SELECT status FROM runs").fetchone() == ("running",)


def test_sidecar_rejection_is_read_only(db):
    path, _ = db
    before = path.read_bytes()
    journal = Path(str(path) + "-journal")
    journal.write_bytes(b"synthetic unfinished journal")
    with pytest.raises(StorageBusyError):
        open_store(path)
    assert path.read_bytes() == before
    assert journal.read_bytes() == b"synthetic unfinished journal"


def test_invalid_parent_and_arguments(tmp_path):
    with pytest.raises(StorageError):
        open_store(tmp_path / "absent" / "test.db", create=True)
    assert not (tmp_path / "absent").exists()
    with pytest.raises(ValidationError):
        open_store("")
    with pytest.raises(ValidationError):
        open_store(":memory:")
    with pytest.raises(ValidationError):
        open_store("bad\x00path")


@pytest.mark.parametrize("fields", [
    {"source_message_id": ""}, {"chat_id": None},
    {"first_seen_at": "2031-01-01T00:00:00.000000Z"},
    {"last_present_at": "2031-01-01T00:00:00.000000Z"},
    {"first_seen_at": None},
])
def test_message_constraints(db, fields):
    with pytest.raises(sqlite3.IntegrityError):
        message(db[1], **fields)


def test_unique_revision_creator_and_restrict_delete(db):
    _, con = db
    pair(con)
    con.execute("BEGIN")
    observation(con, id=2, result="no_change")
    with pytest.raises(sqlite3.IntegrityError):
        version(con, creator=2)  # Та же revision другого создающего наблюдения.
    with pytest.raises(sqlite3.IntegrityError):
        version(con, revision=2)  # Один creator не может создать две версии.
    con.execute("ROLLBACK")
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("DELETE FROM messages WHERE id=1")
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("DELETE FROM runs WHERE id=1")


def test_full_snapshot_fields_roundtrip(db):
    _, con = db
    run(con)
    message(con)
    text = "  синтетика\n\nрейс\u00a0'42' 🚚  "
    con.execute("BEGIN")
    observation(con)
    version(con, text=text, author_name="Синтетический участник", author_name_origin="profile",
            message_time_raw="02.01.2030 12:34", message_time_value="2030-01-02T12:34",
            message_time_precision="minute", message_time_zone="+03:00", availability="present",
            source_edit_event_key="synthetic-event", source_edit_evidence_raw="synthetic evidence",
            last_source_edit_detected_at=T, last_content_change_detected_at=T,
            source_edited_at_raw="02.01.2030", source_edited_at_value="2030-01-02",
            source_edited_at_precision="date")
    con.execute("COMMIT")
    assert con.execute("SELECT text,availability FROM message_versions").fetchone() == (text, "present")


def test_context_exception_releases_connection_and_rollback(db):
    path, con = db
    with pytest.raises(RuntimeError):
        with open_store(path) as store:
            store._connection.execute("BEGIN")
            store._connection.execute("INSERT INTO messages "
                "(source_system,identity_namespace,chat_id,source_message_id,first_seen_at,last_seen_at) "
                "VALUES ('max','max_link','chat','synthetic',?,?)", (T, T))
            raise RuntimeError("synthetic failure")
    assert con.execute("SELECT count(*) FROM messages").fetchone() == (0,)
    with pytest.raises(sqlite3.ProgrammingError):
        store._connection.execute("SELECT 1")


def test_busy_releases_failed_open_connection(db):
    path, con = db
    con.execute("BEGIN IMMEDIATE")
    try:
        with pytest.raises(StorageBusyError):
            open_store(path)
    finally:
        con.execute("ROLLBACK")
    # Ошибка открывания не оставила write-lock.
    with open_store(path):
        pass


def test_no_missing_index_repair(db):
    path, con = db
    con.execute("DROP INDEX observations_message_order")
    before = path.read_bytes()
    with pytest.raises(UnsupportedSchemaError):
        open_store(path, create=True)
    assert path.read_bytes() == before


def test_wal_file_not_converted(tmp_path):
    path = tmp_path / "wal.sqlite3"
    open_store(path, create=True).close()
    con = sqlite3.connect(path, autocommit=True)
    con.execute("PRAGMA journal_mode=WAL")
    con.close()
    before = path.read_bytes()
    with pytest.raises(UnsupportedSchemaError):
        open_store(path)
    assert path.read_bytes() == before


def test_cli_cannot_open_sqlite(tmp_path):
    import os
    import subprocess
    import sys

    # Запрет на уровне audit-hook, а не только поиск созданного файла.
    (tmp_path / "sitecustomize.py").write_text(
        "import sys\n"
        "def guard(event, args):\n"
        "    if event == 'sqlite3.connect':\n"
        "        raise RuntimeError('SQLite forbidden in CLI')\n"
        "sys.addaudithook(guard)\n", encoding="utf-8",
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(tmp_path)
    probe = subprocess.run([sys.executable, "-c", "import sqlite3; sqlite3.connect(':memory:')"],
                           env=env, cwd=tmp_path, capture_output=True, timeout=30)
    assert probe.returncode != 0 and b"SQLite forbidden in CLI" in probe.stderr
    for args in ([], ["--help"], ["-h"], ["--version"], ["--unknown"]):
        result = subprocess.run([sys.executable, "-m", "max_logistics_collector", *args],
                                env=env, cwd=tmp_path, capture_output=True, timeout=30)
        assert result.returncode == (2 if args == ["--unknown"] else 0), result.stderr

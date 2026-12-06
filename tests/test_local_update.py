"""Local ZIP preflight, transactional replacement, and report privacy."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import runpy
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[1]
update = runpy.run_path(str(ROOT / "tools/local_update.py"))
APP = "app/runtime/src/max_logistics_collector/example.py"
RUN = update["RUNTIME_MANIFEST"]


def hash_bytes(value):
    return sha256(value).hexdigest()


def program(root, variant):
    files = {APP: variant, RUN: json.dumps({"build": "2026.11.29.1",
                                           "variant": variant.decode()}).encode()}
    for name, value in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value)
    (root / update["LAUNCHER"]).write_bytes(b"@echo off\n")
    return files


def package(variants, *, corrupted=False):
    target = {APP: b"target", RUN: b'{"build": "2026.12.01.1"}'}
    manifest = {"format": 1, "database_migrations": False,
                "target": {"build": "2026.12.01.1", "runtime_manifest_sha256": hash_bytes(target[RUN])},
                "sources": [{"build": "2026.11.29.1", "label": label,
                             "runtime_manifest_sha256": hash_bytes(files[RUN]),
                             "before": {name: hash_bytes(value) for name, value in files.items()}}
                            for label, files in variants],
                "files": [{"path": name, "sha256": hash_bytes(value), "bytes": len(value)}
                          for name, value in target.items()]}
    handle = BytesIO()
    with ZipFile(handle, "w") as archive:
        archive.writestr("update-manifest.json", json.dumps(manifest))
        for name, value in target.items():
            archive.writestr("program/" + name, b"broken" if corrupted and name == APP else value)
    return handle.getvalue(), target


@pytest.mark.parametrize("variant", [b"original", b"timeout"])
def test_cumulative_package_replaces_program_only(tmp_path, monkeypatch, variant):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    sources = [(item.decode(), program(tmp_path / item.decode(), item)) for item in (b"original", b"timeout")]
    location = tmp_path / variant.decode()
    db = location / "messages.sqlite3"
    db.write_bytes(b"private database")
    payload, target = package(sources)
    zip_path = tmp_path / "update.zip"
    zip_path.write_bytes(payload)
    order = []
    assert update["run"](location, zip_path, confirm=lambda _: order.append("confirm") or "y",
                         wait=lambda _: order.append("close"), probe=lambda _: db.read_bytes(),
                         running=lambda _: False) == 0
    assert order == ["confirm", "close"]
    assert {name: (location / name).read_bytes() for name in target} == target
    assert db.read_bytes() == b"private database"


def test_corrupt_payload_never_asks_or_changes_program(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    location = tmp_path / "collector"
    original = program(location, b"original")
    payload, _ = package([("original", original)], corrupted=True)
    zip_path = tmp_path / "update.zip"
    zip_path.write_bytes(payload)

    def unexpected(*_):
        pytest.fail("corrupt ZIP reached confirmation, process wait or storage probe")

    with pytest.raises(update["UpdateError"], match="Повреждён"):
        update["run"](location, zip_path, confirm=unexpected, wait=unexpected, probe=unexpected)
    assert {name: (location / name).read_bytes() for name in original} == original
    log = json.loads((tmp_path / update["LOG_FOLDER"] / update["LOG_FILE"]).read_bytes())
    assert log["records"][-1]["stage"] == "package" and log["records"][-1]["result"] == "failed"


@pytest.mark.parametrize("log_fault", [None, "malformed", "unavailable"])
def test_interruption_recovers_with_zip_absent(tmp_path, monkeypatch, log_fault):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    location = tmp_path / "collector"
    original = program(location, b"original")
    payload, target = package([("original", original)])
    database = location / "messages.sqlite3"
    database.write_bytes(b"recent decisions")
    transaction = location / ".mlc-update"
    transaction.mkdir()

    def interrupted(source, destination, expected):
        update["replace_checked"](source, destination, expected)
        raise KeyboardInterrupt

    with ZipFile(BytesIO(payload)) as bundle, pytest.raises(KeyboardInterrupt):
        manifest = update["read_manifest"](bundle)
        update["apply"](location, transaction, bundle, manifest, update["source_for"](location, manifest),
                        probe=lambda: database.read_bytes(), progress=lambda *_: None, replace_file=interrupted)
    assert (location / APP).read_bytes() == target[APP]
    assert (location / RUN).read_bytes() == original[RUN]
    directory = tmp_path / update["LOG_FOLDER"]
    if log_fault == "malformed":
        directory.mkdir()
        (directory / update["LOG_FILE"]).write_bytes(b"invalid JSON")
    elif log_fault == "unavailable":
        directory.write_bytes(b"not a directory")
    assert update["run"](location, tmp_path / "missing.zip", wait=lambda _: None, running=lambda _: False) == 0
    assert all((location / name).read_bytes() == data for name, data in original.items())
    assert database.read_bytes() == b"recent decisions"
    assert json.loads((transaction / "active.json").read_bytes())["state"] == "rolled_back"
    if log_fault == "malformed":
        assert (directory / update["LOG_FILE"]).read_bytes() == b"invalid JSON"
    elif log_fault == "unavailable":
        assert directory.read_bytes() == b"not a directory"
    else:
        recovery = json.loads((directory / update["LOG_FILE"]).read_bytes())["records"][-1]
        assert (recovery["stage"], recovery["failed_stage"], recovery["result"]) == ("recovery", "replace", "rolled_back")


def test_interrupted_rollback_blocks_launcher_until_recovery(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    location = tmp_path / "collector"
    original = program(location, b"original")
    payload, target = package([("original", original)])
    transaction = location / ".mlc-update"
    transaction.mkdir()
    journal = transaction / "active.json"

    def stop_launch():
        raise KeyboardInterrupt

    with ZipFile(BytesIO(payload)) as bundle, pytest.raises(KeyboardInterrupt):
        manifest = update["read_manifest"](bundle)
        source = update["source_for"](location, manifest)
        update["apply"](location, transaction, bundle, manifest, source,
                        probe=lambda: {}, progress=lambda *_: None, launch=stop_launch)
    pending = json.loads(journal.read_bytes())
    assert pending["state"] == "ready_to_open"

    def stop_rollback(source, destination, expected):
        update["replace_checked"](source, destination, expected)
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        update["replay"](location, transaction, journal, pending, replace_file=stop_rollback)
    assert (location / RUN).read_bytes() == original[RUN]
    assert (location / APP).read_bytes() == target[APP]
    assert json.loads(journal.read_bytes())["state"] == "pending"

    assert update["run"](location, tmp_path / "missing.zip", wait=lambda _: None,
                         running=lambda _: False) == 0
    assert all((location / path).read_bytes() == data for path, data in original.items())
    assert json.loads(journal.read_bytes())["state"] == "rolled_back"


@pytest.mark.parametrize("caption_written,legacy_marker,keep_target", [
    (False, False, False), (True, False, True), (True, True, True),
])
def test_recovery_keeps_compatible_program_for_current_history(
        tmp_path, monkeypatch, caption_written, legacy_marker, keep_target):
    from datetime import datetime, timezone
    from max_logistics_collector.storage import MessageKey, MessageObservation, RunScope, TextReading, open_store
    from max_logistics_collector.storage.health import validate_history

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    location = tmp_path / "collector"
    original = program(location, b"original")
    payload, target = package([("original", original)])
    zip_path = tmp_path / "update.zip"
    zip_path.write_bytes(payload)
    db = tmp_path / "current.sqlite3"
    key = MessageKey("max", "max_link", "synthetic", "forward")
    with open_store(db, create=True):
        pass
    journal = location / ".mlc-update/active.json"
    updater_args = dict(wait=lambda _: None, running=lambda _: False)

    def current_snapshot(_):
        with open_store(db) as store:
            validate_history(store._connection)
        return {"database": str(db), "database_sha256": update["digest"](db)}

    def interrupt(_kit, _build):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        update["run"](location, zip_path, confirm=lambda _: "yes", probe=current_snapshot,
                      launch=interrupt, **updater_args)
    pending = json.loads(journal.read_bytes())
    assert pending["state"] == "ready_to_open"
    assert pending["history_before_launch"] == update["history_fingerprint"](current_snapshot(location))
    if legacy_marker:
        del pending["history_before_launch"]
        journal.write_text(json.dumps(pending), encoding="utf-8")

    if caption_written:
        # Run the generated launcher's guard, then exercise its synthetic source
        # through the target Store without opening a browser or a Qt window.
        monkeypatch.syspath_prepend(str(ROOT / "tools"))
        build = runpy.run_path(str(ROOT / "tools/build_local_update.py"))
        launch_source = ('BUILD = ("0.2.0", "2026.11.29.1", "old")\n'
                         'def main():\n    opened.append(RUNTIME_MAIN())\n')
        stamped = build["stamp_private_launcher"](launch_source, "2026.12.01.1", "target")

        def write_caption():
            assert (location / APP).read_bytes() == target[APP]
            with open_store(db) as store:
                run = store.start_run(RunScope("max", "max_link", "synthetic"), "browser")
                store.observe(run, "synthetic-forward", MessageObservation(
                    key, datetime.now(timezone.utc), TextReading("complete", ""),
                    forwarded_text="0412MOIROV1"))
                store.finish_run(run, "succeeded")
                return store.get_message(key).id

        namespace = dict(ROOT=location, json=json, RUNTIME_MAIN=write_caption, opened=[])
        exec(stamped, namespace)
        namespace["main"]()
        assert len(namespace["opened"]) == 1

    saved_image = db.read_bytes()
    launched = []

    def reopen(kit, build):
        assert kit == location and build == "2026.12.01.1"
        assert json.loads(journal.read_bytes())["state"] == "committed"
        assert all((kit / name).read_bytes() == data for name, data in target.items())
        with open_store(db) as store:
            validate_history(store._connection)
            row = store.get_message(key)
            assert row.id == namespace["opened"][0]
            assert row.current_version.text == ""
            assert row.current_version.forwarded_text == "0412MOIROV1"
        launched.append(build)

    assert update["run"](location, tmp_path / "missing.zip", probe=current_snapshot,
                         launch=reopen, **updater_args) == 0
    assert db.read_bytes() == saved_image
    if keep_target:
        assert launched == ["2026.12.01.1"]
        assert json.loads(journal.read_bytes())["state"] == "committed"
    else:
        assert not launched
        assert all((location / name).read_bytes() == data for name, data in original.items())
        assert json.loads(journal.read_bytes())["state"] == "rolled_back"


def test_failed_reopen_restores_program_and_leaves_new_database_content(tmp_path):
    location = tmp_path / "collector"
    original = program(location, b"original")
    payload, _ = package([("original", original)])
    database = location / "messages.sqlite3"
    database.write_bytes(b"before")
    transaction = location / ".mlc-update"
    transaction.mkdir()
    previous = iter((b"before", b"later"))

    def probe():
        if (result := next(previous)) == b"later":
            database.write_bytes(result)
        return result

    events = []
    with ZipFile(BytesIO(payload)) as bundle, pytest.raises(update["UpdateError"], match="Изменилось"):
        manifest = update["read_manifest"](bundle)
        update["apply"](location, transaction, bundle, manifest, update["source_for"](location, manifest),
                        probe=probe, progress=lambda *event: events.append(event))
    assert events[-1] == ("verify", "rolled_back")
    assert all((location / name).read_bytes() == data for name, data in original.items())
    assert database.read_bytes() == b"later"


@pytest.mark.parametrize("name", ["app/runtime/../db.sqlite3", "app/runtime/CON", "app/runtime/a:stream",
                                 "app/runtime/../profile/config", "current.json"])
def test_only_safe_program_paths(name):
    with pytest.raises(update["UpdateError"]):
        update["safe_relative"](name)


def test_support_exports_saved_statuses_without_rechecking(tmp_path, monkeypatch):
    import sqlite3
    from max_logistics_collector import backup, support_export
    from max_logistics_collector.message_refresh import RefreshResult
    import time

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    root = tmp_path / update["LOG_FOLDER"]
    root.mkdir()
    log = root / update["LOG_FILE"]
    log.write_text(json.dumps({"format": 1, "records": [
        {"stage": "recovery", "result": "rolled_back", "failed_stage": "replace",
         "before_build": "2026.11.29.1", "after_build": "2026.12.01.1", "private": "must-not-leave"}]}))
    raw = sqlite3.OperationalError("must-not-leave")
    raw.sqlite_errorcode = sqlite3.SQLITE_INTERRUPT
    raw.backup_diagnostic = backup.failure_details(raw, stage="validate_reopened", started=time.monotonic()-30)
    wrap = backup.BackupTimeoutError("expired")
    wrap.__context__ = raw
    update_log = backup.failure_details(wrap)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    support_export.append(workspace, RefreshResult("error", None, stop_stage="backup",
                                                   backup_diagnostic=update_log))

    def forbidden(*_args, **_kwargs):
        pytest.fail("export started another backup or opened SQLite")

    monkeypatch.setattr(backup, "_backup_to", forbidden)
    monkeypatch.setattr(sqlite3, "connect", forbidden)
    with ZipFile(BytesIO(support_export.export_bytes(workspace))) as archive:
        updates = json.loads(archive.read("update-log.json"))["records"]
        assert updates == [{"before_build": "2026.11.29.1", "after_build": "2026.12.01.1",
                            "stage": "recovery", "result": "rolled_back", "failed_stage": "replace"}]
        details = json.loads(archive.read("operations.jsonl"))["backup_diagnostic"]
        assert details["stage"] == "validate_reopened" and details["elapsed_s"] >= 30
        assert details["sqlite_errorcode"] == 9 and details["winerror"] is None
        assert b"must-not-leave" not in b"".join(archive.read(name) for name in archive.namelist())


def test_main_window_failure_rolls_back_before_success(tmp_path):
    location = tmp_path / "collector"
    original = program(location, b"original")
    payload, target = package([("original", original)])
    transaction = location / ".mlc-update"
    transaction.mkdir()
    collector_open = False

    def fail_to_open():
        nonlocal collector_open
        record = json.loads((transaction / "active.json").read_bytes())
        assert record["state"] == "ready_to_open" and record["stage"] == "launch"
        collector_open = True
        raise RuntimeError("simulated window startup failure")

    def wait_for_close():
        nonlocal collector_open
        assert collector_open
        assert all((location / name).read_bytes() == data for name, data in target.items())
        collector_open = False

    events = []
    with ZipFile(BytesIO(payload)) as bundle, pytest.raises(RuntimeError, match="simulated window"):
        manifest = update["read_manifest"](bundle)
        update["apply"](location, transaction, bundle, manifest, update["source_for"](location, manifest),
                        probe=lambda: {"database": "same"}, progress=lambda *event: events.append(event),
                        launch=fail_to_open, still_closed=lambda: not collector_open,
                        wait_after_launch_failure=wait_for_close)
    assert not collector_open
    assert events[-1] == ("launch", "rolled_back")
    assert not any(event == ("complete", "succeeded") for event in events)
    assert all((location / name).read_bytes() == data for name, data in original.items())
    assert json.loads((transaction / "active.json").read_bytes())["state"] == "rolled_back"


def test_launcher_is_exclusively_closed_during_replacement(tmp_path):
    location = tmp_path / "collector"
    program(location, b"stock")
    launcher = location / update["LAUNCHER"]
    raw = launcher.read_bytes()
    with update["block_launcher"](location):
        with pytest.raises(PermissionError):
            launcher.read_bytes()
    assert launcher.read_bytes() == raw


def test_success_log_error_after_commit_keeps_opened_target(tmp_path):
    location = tmp_path / "collector"
    original = program(location, b"original")
    payload, target = package([("original", original)])
    transaction = location / ".mlc-update"
    transaction.mkdir()

    def lost_log(stage, result):
        if result == "succeeded":
            assert json.loads((transaction / "active.json").read_bytes())["state"] == "committed"
            raise OSError("synthetic log I/O failure")

    with ZipFile(BytesIO(payload)) as bundle:
        manifest = update["read_manifest"](bundle)
        update["apply"](location, transaction, bundle, manifest, update["source_for"](location, manifest),
                        probe=lambda: {"database": "same"}, progress=lost_log, launch=lambda: None)
    assert all((location / name).read_bytes() == data for name, data in target.items())


def test_changed_python_is_staged_only_when_needed(tmp_path):
    location = tmp_path / "collector"
    original = program(location, b"original")
    path = "app/python/python.exe"
    executable = location / path
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"old-python")
    payload, _ = package([("original", original)])
    zip_path = tmp_path / "update.zip"
    zip_path.write_bytes(payload)
    assert update["prepare_runner"](location, zip_path) == 0
    state = location / ".mlc-update"
    assert not state.exists()
    ready = tmp_path / "with-python.zip"
    with ZipFile(BytesIO(payload)) as archive, ZipFile(ready, "w") as revised:
        manifest = json.loads(archive.read("update-manifest.json"))
        manifest["sources"][0]["before"][path] = hash_bytes(b"old-python")
        manifest["files"].append({"path": path, "sha256": hash_bytes(b"new-python"), "bytes": 10})
        revised.writestr("update-manifest.json", json.dumps(manifest))
        for member in archive.namelist():
            if member != "update-manifest.json":
                revised.writestr(member, archive.read(member))
        revised.writestr("program/" + path, b"new-python")
    assert update["prepare_runner"](location, ready) == 0
    assert (state / "update-python/python.exe").read_bytes() == b"old-python"
    assert executable.read_bytes() == b"old-python"

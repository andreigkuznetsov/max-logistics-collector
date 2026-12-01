"""Offline transactional updater for the isolated Windows collector kit."""
from contextlib import contextmanager
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
from uuid import uuid4
from zipfile import ZipFile

LOG_FOLDER = "MAX-Logistics-Collector-Updater"
LOG_FILE = "update-log.json"
CLIENT = "MAX-Logistics-Collector-Client-W11-020"
LAUNCHER = "Запустить MAX 0.2.0 — Windows 11.cmd"
RUNTIME_MANIFEST = "app/runtime-manifest.json"
MARGIN = 16 * 1024**2
MAX_MANIFEST = 4 * 1024**2
HASH = re.compile(r"[0-9a-f]{64}\Z")
BUILD = re.compile(r"[0-9]{4}\.[0-9]{2}\.[0-9]{2}\.[0-9]{1,5}\Z")
PREFIXES = ("app/runtime/", "app/python/", "app/browsers/")


class UpdateError(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise UpdateError(message)


def json_load(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "Повторяющийся ключ манифеста.")
        result[key] = value
    return result


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def safe_relative(value):
    require(isinstance(value, str), "Некорректный путь в пакете.")
    path = PurePosixPath(value)
    parts = path.parts
    require(not path.is_absolute() and path.as_posix() == value and parts and all(
        re.fullmatch(r"[A-Za-z0-9_.-]+", p) and p not in (".", "..") and not p.endswith(".")
        and p.split(".")[0].casefold() not in {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
        for p in parts), "Небезопасный путь в пакете.")
    require(value in (RUNTIME_MANIFEST, "start-w11.py") or value == "app/launch-portable.py" or value.startswith(PREFIXES),
            "Пакет содержит файл вне программы.")
    return value


def safe_path(root, name):
    path = root / name
    require(all(not part.is_symlink() and not part.is_junction()
                for part in (path, *path.parents) if part == root or part.is_relative_to(root)),
            "Перенаправленный путь программы или журнала.")
    return path


def write_json(path, value):
    temporary = path.with_name(path.name + "." + uuid4().hex)
    with temporary.open("xb") as stream:
        stream.write((json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode())
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def copy_checked(source, destination, expected):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as inp, destination.open("xb") as out:
        shutil.copyfileobj(inp, out)
        out.flush()
        os.fsync(out.fileno())
    require(digest(destination) == expected, "Хеш подготовленного файла не совпал.")


def replace_checked(source, destination, expected):
    temporary = destination.with_name(destination.name + ".update-" + uuid4().hex)
    copy_checked(source, temporary, expected)
    os.replace(temporary, destination)


def check_hash(value):
    require(isinstance(value, str) and HASH.fullmatch(value), "Некорректная контрольная сумма.")


def read_manifest(bundle):
    info = bundle.getinfo("update-manifest.json")
    require(info.file_size <= MAX_MANIFEST, "Слишком большой манифест ZIP.")
    manifest = json.loads(bundle.read(info), object_pairs_hook=unique)
    require(manifest["format"] == 1 and manifest["database_migrations"] is False, "Неподдерживаемый формат пакета.")
    target, sources, files = manifest["target"], manifest["sources"], manifest["files"]
    entries = {safe_relative(item["path"]): item for item in files}
    require(files and len(entries) == len(files) == len({name.casefold() for name in entries})
            and RUNTIME_MANIFEST in entries, "Неоднозначный состав файлов.")
    names = bundle.namelist()
    require(len(names) == len(entries) + 1 and set(names) == {"update-manifest.json", *("program/" + n for n in entries)},
            "Состав ZIP отличается от манифеста.")
    keys = set()
    for source in [target, *sources]:
        require(BUILD.fullmatch(source["build"]), "Неизвестный формат номера сборки.")
        check_hash(source["runtime_manifest_sha256"])
    for source in sources:
        key = source["runtime_manifest_sha256"]
        require(key not in keys and set(source["before"]) == set(entries)
                and source["before"][RUNTIME_MANIFEST] == key, "Неоднозначная исходная сборка.")
        keys.add(key)
        for value in source["before"].values():
            check_hash(value)
    require(keys and target["runtime_manifest_sha256"] not in keys, "У пакета нет отличимой цели.")
    for name, item in entries.items():
        check_hash(item["sha256"])
        require(type(item["bytes"]) is int and item["bytes"] >= 0
                and bundle.getinfo("program/" + name).file_size == item["bytes"], "Неверный размер файла.")
    require(entries[RUNTIME_MANIFEST]["sha256"] == target["runtime_manifest_sha256"], "Хеш целевого манифеста не совпал.")
    return manifest


def verify_payload(bundle, manifest):
    for item in manifest["files"]:
        with bundle.open("program/" + item["path"]) as data:
            require(file_digest(data, "sha256").hexdigest() == item["sha256"], "Повреждён файл в ZIP.")
    with bundle.open("program/" + RUNTIME_MANIFEST) as stream:
        data = stream.read(MAX_MANIFEST + 1)
    require(len(data) <= MAX_MANIFEST and json.loads(data, object_pairs_hook=unique)["build"]
            == manifest["target"]["build"], "Целевая сборка не совпадает с программным манифестом.")


def source_for(kit, manifest):
    runtime = safe_path(kit, RUNTIME_MANIFEST)
    identity = digest(runtime)
    source = next((row for row in manifest["sources"] if row["runtime_manifest_sha256"] == identity), None)
    require(source is not None and json_load(runtime)["build"] == source["build"],
            "Установленная сборка не входит в список исходных.")
    for name, expected in source["before"].items():
        require(digest(safe_path(kit, name)) == expected, "Исходный файл программы изменён: " + name)
    return source


def disk_budget(kit, source, files):
    old = sum(safe_path(kit, name).stat().st_size for name in source["before"])
    new = sum(item["bytes"] for item in files)
    peak = old + 2 * new + MARGIN
    free = shutil.disk_usage(kit).free
    require(free >= peak, f"Недостаточно места. Доступно {free} байт, требуется {peak} байт.")
    return free, peak


def stage_files(kit, root, bundle, source, files):
    for item in files:
        name = item["path"]
        copy_checked(safe_path(kit, name), root / "old" / name, source["before"][name])
        staged = safe_path(root, "new/" + name)
        staged.parent.mkdir(parents=True, exist_ok=True)
        with bundle.open("program/" + name) as inp, staged.open("xb") as out:
            shutil.copyfileobj(inp, out)
            out.flush()
            os.fsync(out.fileno())
        require(digest(staged) == item["sha256"], "Контрольная сумма подготовленного файла не совпала.")


def replay(kit, state_root, journal, pending, replace_file=replace_checked):
    require(re.fullmatch("[0-9a-f]{32}", pending["id"]), "Неверная запись восстановления.")
    root = safe_path(state_root, pending["id"])
    for item in reversed(pending["files"]):
        name = safe_relative(item["path"])
        old, new = item["before"], item["after"]
        check_hash(old)
        check_hash(new)
        live = safe_path(kit, name)
        actual = digest(live)
        if actual != old:
            require(actual == new, "Неизвестное состояние программного файла: " + name)
            saved = safe_path(root, "old/" + name)
            require(digest(saved) == old, "Повреждён исходный файл для отката: " + name)
            replace_file(saved, live, old)
    write_json(journal, dict(pending, state="rolled_back"))


def apply(kit, state_root, bundle, manifest, source, *, probe, progress, replace_file=replace_checked,
          still_closed=lambda: True):
    journal = state_root / "active.json"
    transaction = uuid4().hex
    root = state_root / transaction
    root.mkdir()
    progress("stage", "running")
    files = manifest["files"]
    stage_files(kit, root, bundle, source, files)
    before = probe()
    # Manifest last. The ordinary launcher refuses an incoherent runtime.
    ordered = sorted(files, key=lambda item: item["path"] == RUNTIME_MANIFEST)
    pending = {"id": transaction, "state": "pending", "before_build": source["build"],
               "after_build": manifest["target"]["build"], "stage": "replace",
               "files": [{"path": item["path"], "before": source["before"][item["path"]],
                          "after": item["sha256"]} for item in ordered]}
    for item in pending["files"]:
        require(digest(safe_path(kit, item["path"])) == item["before"],
                "Файлы программы изменились во время подготовки.")
    require(still_closed(), "Коллектор снова открыт. Закройте его и повторите обновление.")
    write_json(journal, pending)
    step = "replace"
    try:
        progress(step, "running")
        for item in pending["files"]:
            name = item["path"]
            replace_file(safe_path(root, "new/" + name), safe_path(kit, name), item["after"])
        step = "verify"
        pending["stage"] = step
        write_json(journal, pending)
        progress(step, "running")
        require(probe() == before, "Изменилось открываемое хранилище, вкладки или ручные решения.")
        require(all(digest(safe_path(kit, item["path"])) == item["after"] for item in pending["files"]),
                "Файлы установленной программы не прошли сверку.")
        write_json(journal, dict(pending, state="committed"))
    except Exception:
        try:
            replay(kit, state_root, journal, pending)
        except Exception:
            progress(step, "rollback_failed")
            raise
        progress(step, "rolled_back")
        raise
    progress("complete", "succeeded")


@contextmanager
def update_lock(state_root):
    import msvcrt
    # Windows releases the byte lock if the process is terminated.
    with safe_path(state_root, "update.lock").open("a+b") as stream:
        stream.seek(0)
        if not stream.read(1):
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as error:
            raise UpdateError("Для этой папки уже выполняется обновление.") from error
        try:
            yield
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def log_event(path, event):
    row = {"format": 1, "records": []}
    if path.is_file():
        row = json_load(path)
    records = row["records"]
    if records and records[-1].get("operation") == event["operation"]:
        records[-1] = event
    else:
        records.append(event)
    write_json(path, {"format": 1, "records": records[-16:]})


def installed_running(kit):
    root = (kit / "app/python").resolve()
    ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    query = ("Get-CimInstance Win32_Process -ErrorAction Stop | "
             "Where-Object {$_.Name -in 'python.exe','pythonw.exe'} | "
             "Select-Object ProcessId,ExecutablePath | ConvertTo-Json -Compress")
    result = subprocess.run([str(ps), "-NoProfile", "-NonInteractive", "-Command",
                             "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + query],
                            check=True, capture_output=True, encoding="utf-8", timeout=30)
    values = json.loads(result.stdout or "[]")
    if isinstance(values, dict):
        values = [values]
    return any(row["ProcessId"] != os.getpid() and row["ExecutablePath"]
               and Path(row["ExecutablePath"]).resolve().is_relative_to(root) for row in values)


def wait_closed(kit):
    import time
    print("Закройте коллектор. После закрытия обновление продолжится.", flush=True)
    while installed_running(kit):
        time.sleep(1)


def probe_state(kit):
    # This branch uses the verified application projector and local SQLite only.
    import runpy
    delivery = runpy.run_path(str(kit / "customer_delivery.py"))
    delivery["pin"](kit)
    from max_logistics_collector.flight_corrections import CorrectionSession, project_snapshot

    client = Path(os.environ["LOCALAPPDATA"]) / CLIENT
    pointer = client / "current.json"
    workspace = delivery["load_current"](client)
    with CorrectionSession(workspace, ui_offset="+03:00") as session:
        state = session.store.saved_flight_snapshot()
        view = project_snapshot(state, ui_offset="+03:00")
        active = session.active_database
        reserve = workspace / "control" / "backups" / session.store.storage_identity()["storage_id"]
        index = reserve / "index.json"
        slots = []
        for slot in ("latest", "previous"):
            reference = json_load(index)[slot]
            name = reference["backup_id"]
            from uuid import UUID
            require(str(UUID(name)) == name, "Неверный идентификатор резерва.")
            slots.extend(digest(safe_path(reserve, f"{name}/{file}"))
                         for file in ("database.sqlite3", "manifest.json", "validation.json"))
        browser = workspace.parent / "browser"
        require(Path(json_load(pointer)["browser"]) == browser, "Не совпал путь профиля.")
        files = (pointer, active, workspace / "control/store.json", workspace / "refresh-source.json",
                 browser / "config.json", browser / "dom-contract.json", index)
        decisions = json.dumps(state.decisions, ensure_ascii=True, sort_keys=True, default=str).encode()
        return {"database": str(active), "schema": session.schema_version,
                "files": [digest(path) for path in files], "reserves": slots,
                "profile": [str(browser / "browser-profile"), (browser / "browser-profile").stat().st_mtime_ns],
                "tabs": [sorted(row.record.id for row in part)
                         for part in (view.accepted, view.clarification, view.excluded)],
                "not_included": view.not_included, "decisions": sha256(decisions).hexdigest()}


def subprocess_probe(kit):
    python = kit / "app/python/python.exe"
    result = subprocess.run([str(python), "-I", "-B", str(Path(__file__).resolve()), "--probe", str(kit)],
                            check=True, stdout=subprocess.PIPE, timeout=300)
    return json.loads(result.stdout)


def run(kit, package, *, confirm=input, wait=wait_closed, probe=subprocess_probe, running=installed_running):
    state = safe_path(kit, ".mlc-update")
    state.mkdir(exist_ok=True)
    pointer = safe_path(state, "active.json")
    local = Path(os.environ["LOCALAPPDATA"])
    require(local.is_absolute(), "Не определена локальная папка пользователя.")
    log_dir = safe_path(local, LOG_FOLDER)
    log_dir.mkdir(exist_ok=True)
    log = safe_path(log_dir, LOG_FILE)
    event = {"operation": uuid4().hex, "before_build": None, "after_build": None, "stage": "package", "result": "running"}
    print(f"Журнал обновления: {log}", flush=True)

    def progress(stage, result):
        event.update(stage=stage, result=result)
        log_event(log, event)

    with update_lock(state):
        try:
            if pointer.is_file() and (pending := json_load(pointer))["state"] == "pending":
                event.update(before_build=pending["before_build"], after_build=pending["after_build"],
                             failed_stage=pending.get("stage", "replace"))
                print("Обнаружена прерванная установка. Будут восстановлены файлы программы.", flush=True)
                wait(kit)
                progress("recovery", "running")
                try:
                    replay(kit, state, pointer, pending)
                except Exception:
                    progress("recovery", "rollback_failed")
                    raise
                progress("recovery", "rolled_back")
                print("Файлы программы восстановлены. Для новой установки запустите обновлятор снова.", flush=True)
                return 0
            event["before_build"] = json_load(safe_path(kit, RUNTIME_MANIFEST))["build"]
            progress("package", "running")
            with ZipFile(package) as bundle:
                manifest = read_manifest(bundle)
                event["after_build"] = manifest["target"]["build"]
                source = source_for(kit, manifest)
                print(f"Текущая сборка: {source['build']} ({source['label']})\nЦелевая сборка: {event['after_build']}", flush=True)
                verify_payload(bundle, manifest)
                progress("space", "running")
                free, peak = disk_budget(kit, source, manifest["files"])
                print(f"Целостность ZIP подтверждена. Свободно {free:,} байт, требуется {peak:,} байт.", flush=True)
                if confirm("Установить обновление? [д/Н]: ").strip().casefold() not in {"д", "да", "y", "yes"}:
                    progress("confirmation", "cancelled")
                    return 2
                progress("close", "running")
                wait(kit)
                apply(kit, state, bundle, manifest, source, probe=lambda: probe(kit), progress=progress,
                      still_closed=lambda: not running(kit))
            print("Сверка пройдена. Открывается прежнее хранилище.", flush=True)
            return 0
        except Exception:
            if event["result"] not in ("rolled_back", "rollback_failed"):
                progress(event["stage"], "failed")
            raise


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--probe":
        print(json.dumps(probe_state(Path(sys.argv[2])), ensure_ascii=True), flush=True)
        return 0
    location = Path(__file__).resolve().parent
    kit = location.parent
    if not (kit / LAUNCHER).is_file() or not (kit / "customer_delivery.py").is_file():
        raise UpdateError("Распакуйте папку обновления рядом со штатным запускателем коллектора.")
    status = run(kit, location / "update.zip")
    pointer = kit / ".mlc-update/active.json"
    if status == 0 and pointer.is_file() and json_load(pointer)["state"] == "committed":
        cmd = Path(os.environ["SystemRoot"]) / "System32/cmd.exe"
        subprocess.run([str(cmd), "/d", "/c", "call", str(kit / LAUNCHER)], check=True, cwd=kit)
    return status


if __name__ == "__main__":
    try:
        result = main()
    except (Exception, KeyboardInterrupt) as error:
        print(f"Обновление остановлено. {type(error).__name__}: {error}", flush=True)
        result = 1
    raise SystemExit(result)

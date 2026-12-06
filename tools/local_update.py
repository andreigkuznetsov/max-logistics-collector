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
    # The launcher accepts ready_to_open only while the target is complete.
    write_json(journal, dict(pending, state="pending"))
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


def history_fingerprint(snapshot):
    data = json.dumps(snapshot, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return sha256(data.encode("ascii")).hexdigest()


def can_roll_back_opened_target(kit, pending, probe):
    require(all(digest(safe_path(kit, safe_relative(item["path"]))) == item["after"]
                for item in pending["files"]), "Не подтверждены файлы целевой сборки.")
    current = history_fingerprint(probe())
    # A legacy journal cannot prove that the old runtime still supports this history.
    return current == pending.get("history_before_launch")


def apply(kit, state_root, bundle, manifest, source, *, probe, progress, replace_file=replace_checked,
          still_closed=lambda: True, launch=None, wait_after_launch_failure=lambda: None):
    journal = state_root / "active.json"
    transaction = uuid4().hex
    root = state_root / transaction
    root.mkdir()
    progress("stage", "running")
    files = manifest["files"]
    stage_files(kit, root, bundle, source, files)
    before = probe()
    # Manifest last. The ordinary launcher refuses an incoherent runtime.
    ordered = sorted(files, key=lambda item: -1 if item["path"] == "start-w11.py" else item["path"] == RUNTIME_MANIFEST)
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
    launch_attempted = False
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
        if launch is not None:
            step = "launch"
            pending["stage"] = step
            pending["history_before_launch"] = history_fingerprint(before)
            write_json(journal, dict(pending, state="ready_to_open"))
            progress(step, "running")
            launch_attempted = True
            launch()
        write_json(journal, dict(pending, state="committed"))
    except Exception:
        if launch_attempted:
            wait_after_launch_failure()
            require(still_closed(), "Коллектор всё ещё открыт. Закройте его для отката.")
            require(can_roll_back_opened_target(kit, pending, probe),
                    "История изменилась. Повторно запустите обновлятор для завершения установки.")
            require(still_closed(), "Коллектор снова открыт.")
        try:
            replay(kit, state_root, journal, pending)
        except Exception:
            progress(step, "rollback_failed")
            raise
        progress(step, "rolled_back")
        raise
    try:
        progress("complete", "succeeded")
    except OSError:
        print("Обновление установлено. Последнюю запись журнала сохранить не удалось.", flush=True)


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


@contextmanager
def block_launcher(kit):
    from ctypes import WinDLL, WinError, c_void_p, get_last_error, wintypes
    kernel = WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, c_void_p,
                                  wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateFileW(str(safe_path(kit, LAUNCHER)), 0x80000000, 0, None, 3, 0x80, None)
    if handle == c_void_p(-1).value:
        raise UpdateError("Не удалось заблокировать штатный запускатель.") from WinError(get_last_error())
    try:
        yield
    finally:
        kernel.CloseHandle(handle)


def open_collector(kit, build):
    import ctypes
    from ctypes import wintypes as w
    import time
    user = ctypes.WinDLL("user32")
    callback_type = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    user.EnumWindows.argtypes = [callback_type, w.LPARAM]
    user.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
    user.IsWindowVisible.argtypes = [w.HWND]
    user.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
    process = subprocess.Popen([str(kit / "app/python/pythonw.exe"), "-I", "-B", str(kit / "start-w11.py")], cwd=kit)
    end = time.monotonic() + 180
    try:
        while process.poll() is None and time.monotonic() < end:
            found = False

            @callback_type
            def visit(window, _):
                nonlocal found
                pid = w.DWORD()
                user.GetWindowThreadProcessId(window, ctypes.byref(pid))
                if pid.value == process.pid and user.IsWindowVisible(window):
                    name = ctypes.create_unicode_buffer(512)
                    user.GetWindowTextW(window, name, len(name))
                    found |= name.value.startswith("MAX · Сохранённые сообщения с рейсом") and build in name.value
                return True

            user.EnumWindows(visit, 0)
            if found:
                return
            time.sleep(0.25)
        raise UpdateError("Коллектор не открыл главное окно обновлённой сборки.")
    except (Exception, KeyboardInterrupt):
        # Only the process we started, before it presented the normal window.
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)
        raise


def probe_state(kit):
    # Use the application's projection over a frozen, genuinely read-only connection.
    from contextlib import closing
    import runpy
    import sqlite3
    from uuid import UUID

    delivery = runpy.run_path(str(kit / "customer_delivery.py"))
    manifest, _ = delivery["pin"](kit)
    from max_logistics_collector.access import open_frozen_reader
    from max_logistics_collector.app_identity import load_identity
    from max_logistics_collector.desktop_workspace import registered_database
    from max_logistics_collector.flight_corrections import project_snapshot
    from max_logistics_collector.managed import _load
    from max_logistics_collector.storage.health import validate_history
    from max_logistics_collector.storage.sqlite import Store, _check_schema, _check_sidecars

    identity = load_identity()
    require((identity.version, identity.build, identity.source_commit) ==
            (manifest["version"], manifest["build"], manifest["runtime_sha"]), "Не совпала идентичность сборки.")
    client = Path(os.environ["LOCALAPPDATA"]) / CLIENT
    pointer = client / "current.json"
    workspace = delivery["load_current"](client)
    control = workspace / "control"
    registration = _load(control)
    active = registered_database(workspace, json_load(workspace / "workspace.json")["storage_id"], registration)
    with open_frozen_reader(active) as frozen:
        _check_sidecars(active)
        with closing(sqlite3.connect(active.as_uri() + "?mode=ro&immutable=1", uri=True, autocommit=True)) as connection:
            require(not _check_schema(connection), "Неподдерживаемая схема.")
            validate_history(connection)
            state = Store(connection).saved_flight_snapshot()
            schema = connection.execute("PRAGMA user_version").fetchone()[0]
        view = project_snapshot(state, ui_offset="+03:00")
        payload_hash = file_digest(frozen, "sha256").hexdigest()
    reserve = control / "backups" / registration.storage_id
    index = safe_path(reserve, "index.json")
    slots = []
    if index.is_file():
        catalog = json_load(index)
        for slot in ("latest", "previous"):
            reference = catalog[slot]
            if reference is None:
                slots.append(None)
                continue
            name = reference["backup_id"]
            require(str(UUID(name)) == name, "Неверный идентификатор резерва.")
            slots.extend(digest(safe_path(reserve, f"{name}/{file}"))
                         for file in ("database.sqlite3", "manifest.json", "validation.json"))
    browser = workspace.parent / "browser"
    declared = json_load(pointer).get("browser")
    require(declared is None or Path(declared) == browser, "Не совпал путь профиля.")
    profile = safe_path(browser, "browser-profile")
    files = (pointer, control / "store.json", workspace / "refresh-source.json",
             safe_path(browser, "config.json"), safe_path(browser, "dom-contract.json"), index)
    decisions = json.dumps(state.decisions, ensure_ascii=True, sort_keys=True, default=str).encode()
    return {"database": str(active), "schema": schema, "database_sha256": payload_hash,
            "files": [digest(path) if path.is_file() else None for path in files], "reserves": slots,
            "profile": [str(profile), profile.stat().st_mtime_ns if profile.is_dir() else None],
            "tabs": [sorted(row.record.id for row in part)
                     for part in (view.accepted, view.clarification, view.excluded)],
            "not_included": view.not_included, "decisions": sha256(decisions).hexdigest()}


def subprocess_probe(kit):
    python = kit / "app/python/python.exe"
    result = subprocess.run([str(python), "-I", "-B", str(Path(__file__).resolve()), "--probe", str(kit)],
                            check=True, stdout=subprocess.PIPE, timeout=300)
    return json.loads(result.stdout)


def run(kit, package, *, confirm=input, wait=wait_closed, probe=subprocess_probe,
        running=installed_running, launch=None):
    state = safe_path(kit, ".mlc-update")
    state.mkdir(exist_ok=True)
    pointer = safe_path(state, "active.json")
    event = {"operation": uuid4().hex, "before_build": None, "after_build": None, "stage": "package", "result": "running"}

    def journal_location():
        local = Path(os.environ.get("LOCALAPPDATA", ""))
        require(local.is_absolute(), "Не определена локальная папка пользователя.")
        directory = safe_path(local, LOG_FOLDER)
        directory.mkdir(exist_ok=True)
        return directory, safe_path(directory, LOG_FILE)

    def recovery_progress(result):
        event.update(stage="recovery", result=result)
        try:
            directory, log = journal_location()
            with update_lock(directory):
                log_event(log, event)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, UpdateError):
            print("Не удалось записать диагностический журнал восстановления.", flush=True)

    with update_lock(state):
        if pointer.is_file() and (pending := json_load(pointer))["state"] in ("pending", "ready_to_open"):
            event.update(before_build=pending["before_build"], after_build=pending["after_build"],
                         failed_stage=pending.get("stage", "replace"))
            print("Обнаружена прерванная установка. Проверяется возможность отката.", flush=True)
            wait(kit)
            recovery_progress("running")
            keep_target = False
            rolling_back = False
            try:
                with block_launcher(kit):
                    require(not running(kit), "Коллектор снова открыт.")
                    if pending["state"] == "ready_to_open":
                        keep_target = not can_roll_back_opened_target(kit, pending, lambda: probe(kit))
                        require(not running(kit), "Коллектор снова открыт.")
                    if keep_target:
                        write_json(pointer, dict(pending, state="committed"))
                    else:
                        rolling_back = True
                        replay(kit, state, pointer, pending)
            except Exception:
                recovery_progress("rollback_failed" if rolling_back else "failed")
                raise
            if keep_target:
                try:
                    if launch is not None:
                        launch(kit, pending["after_build"])
                except Exception:
                    recovery_progress("failed")
                    raise
                recovery_progress("succeeded")
                print("Целевая сборка проверена на текущей истории. Установка завершена.", flush=True)
            else:
                recovery_progress("rolled_back")
                print("Файлы программы восстановлены. Для новой установки запустите обновлятор снова.", flush=True)
            return 0

        log_dir, log = journal_location()
        print(f"Журнал обновления: {log}", flush=True)

        def progress(stage, result):
            event.update(stage=stage, result=result)
            log_event(log, event)

        with update_lock(log_dir):
            return install(kit, package, state, event, progress, confirm, wait, probe, running, launch)


def install(kit, package, state, event, progress, confirm, wait, probe, running, launch):
    try:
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
            with block_launcher(kit):
                apply(kit, state, bundle, manifest, source, probe=lambda: probe(kit), progress=progress,
                      still_closed=lambda: not running(kit),
                      launch=(lambda: launch(kit, manifest["target"]["build"])) if launch else None,
                      wait_after_launch_failure=lambda: wait(kit))
        print("Сверка пройдена. Открыто прежнее хранилище.", flush=True)
        return 0
    except Exception:
        if event["result"] not in ("rolled_back", "rollback_failed"):
            progress(event["stage"], "failed")
        raise


def prepare_runner(kit, package):
    """Retain an independent interpreter only before an in-place Python replacement."""
    from zipfile import BadZipFile
    try:
        with ZipFile(package) as bundle:
            manifest = read_manifest(bundle)
    except (OSError, BadZipFile, ValueError, KeyError, TypeError, UpdateError):
        return 0  # The normal entry records the refusal, or recovers a pending update.
    if not any(row["path"].startswith("app/python/") for row in manifest["files"]):
        return 0
    state = safe_path(kit, ".mlc-update")
    state.mkdir(exist_ok=True)
    saved = safe_path(state, "update-python")
    with update_lock(state):
        if saved.exists():
            require(safe_path(saved, "python.exe").is_file(), "Не подтверждён отдельный Python для восстановления.")
            return 0
        source = source_for(kit, manifest)
        with ZipFile(package) as bundle:
            verify_payload(bundle, manifest)
        free, peak = disk_budget(kit, source, manifest["files"])
        python = safe_path(kit, "app/python")
        files = [p for p in python.rglob("*") if p.is_file()]
        require(free >= peak + sum(p.stat().st_size for p in files),
                "Недостаточно места для отдельной копии Python обновлятора.")
        temporary = state / ("runner-" + uuid4().hex)
        shutil.copytree(python, temporary)
        require(digest(temporary / "python.exe") == digest(python / "python.exe"),
                "Не подтверждена отдельная копия Python обновлятора.")
        os.rename(temporary, saved)
    return 0


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--probe":
        print(json.dumps(probe_state(Path(sys.argv[2])), ensure_ascii=True), flush=True)
        return 0
    location = Path(__file__).resolve().parent
    kit = location.parent
    if not (kit / LAUNCHER).is_file() or not (kit / "customer_delivery.py").is_file():
        raise UpdateError("Распакуйте папку обновления рядом со штатным запускателем коллектора.")
    if sys.argv[1:] == ["--prepare-runner"]:
        return prepare_runner(kit, location / "update.zip")
    return run(kit, location / "update.zip", launch=open_collector)


if __name__ == "__main__":
    try:
        result = main()
    except (Exception, KeyboardInterrupt) as error:
        print(f"Обновление остановлено. {type(error).__name__}: {error}", flush=True)
        result = 1
    raise SystemExit(result)

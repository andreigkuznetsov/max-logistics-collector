"""Assemble the short, flat Windows customer ZIP from pinned inputs."""

from argparse import ArgumentParser
from hashlib import file_digest, sha256
from io import BytesIO
import html
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

MANIFEST = "DELIVERY-MANIFEST.json"
SEED_ROOT = "MAX-Logistics-Collector/"
DEPENDENCIES = ("app/python/", "app/browsers/")
LAUNCHERS = {
    "customer_delivery.py": "customer_delivery.py",
    "Открыть приложение.vbs": "customer-open.vbs",
    "Открыть приложение без VBS.cmd": "customer-open.cmd",
    "Подключить историю.vbs": "customer-import.vbs",
    "Подключить историю без VBS.cmd": "customer-import.cmd",
    "Настроить чат MAX.vbs": "customer-configure.vbs",
    "Настроить чат MAX без VBS.cmd": "customer-configure.cmd",
}
INSTRUCTIONS = ("FIRST-RUN-RU", "UPDATE-RU", "SUPPORT-RU", "USER-GUIDE-RU")


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args])


def html_page(text):
    title, *lines = text.splitlines()
    return (
        '<!doctype html><html lang="ru"><meta charset="utf-8"><title>'
        + html.escape(title)
        + '</title><style>body{max-width:850px;margin:30px auto;padding:0 20px;'
        'font:18px/1.55 system-ui}pre{white-space:pre-wrap;overflow-wrap:anywhere;'
        'font:inherit}</style><h1>'
        + html.escape(title)
        + "</h1><pre>"
        + html.escape("\n".join(lines))
        + "</pre>\n"
    ).encode()


def write_member(archive, name, source):
    info = ZipInfo(name)
    info.create_system = 0
    info.external_attr = 0x20
    info.compress_type = ZIP_DEFLATED
    checksum = sha256()
    length = 0
    with source, archive.open(info, "w") as target:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            target.write(block)
            checksum.update(block)
            length += len(block)
    return {"bytes": length, "sha256": checksum.hexdigest()}


def check_name(name):
    path = PurePosixPath(name)
    reserved = {"con", "prn", "aux", "nul"} | {
        prefix + str(number) for prefix in ("com", "lpt") for number in range(1, 10)
    }
    forbidden = {"__pycache__", "browser-profile", "user-data", "private", "cookies",
                 "local storage", "session storage", "login data", "web data",
                 "refresh-source.json", "workspace.json", "dom-contract.json", "current.json", "config.json"}
    if (
        len(name) > 180
        or any(not part or part.rstrip(" .") != part or part.split(".")[0].casefold() in reserved
               for part in name.split("/"))
        or any(char in name for char in '\\:<>"|?*\0')
        or path.suffix.casefold() in {".sqlite", ".sqlite3", ".db", ".pyc", ".jsonl"}
        or forbidden.intersection(part.casefold() for part in path.parts)
    ):
        raise ValueError(f"Недопустимый путь в поставке: {name}")


def assemble(repo, artifact, delivery_revision, seed, seed_sha, output):
    if digest(seed) != seed_sha.lower():
        raise ValueError("Не совпала SHA-256 исходного ZIP с зависимостями.")
    runtime = json.loads((artifact / "artifact-manifest.json").read_bytes())
    build, source = runtime["build"], runtime["runtime_sha"]
    if not re.fullmatch(r"\d{4}\.\d{2}\.\d{2}\.[1-9]\d*", build):
        raise ValueError("Нет выданного номера сборки.")
    delivery = git(repo, "rev-parse", "--verify", delivery_revision + "^{commit}").decode().strip()

    if delivery != source:
        raise ValueError("Runtime и клиентский запускатель должны происходить из одного проверенного commit.")

    def blob(revision, name):
        return git(repo, "show", f"{revision}:{name}")

    payload = {
        "app/runtime-manifest.json": json_bytes({**runtime, "delivery_pr_head": delivery,
                                                "max_refresh_enabled": True}),
        "app/runtime/launch-demo.py": blob(source, "tools/launch_offline_demo.py"),
        "app/launch-portable.py": blob(source, "tools/launch_portable.py"),
    }
    for name, expected in runtime["files"].items():
        data = (artifact / "src" / name).read_bytes()
        if sha256(data).hexdigest() != expected:
            raise ValueError(f"Не совпадает файл runtime: {name}")
        if name.endswith("/application-build.json"):
            stamp = json.loads(data)
            if (stamp["source_commit"], stamp["build"], stamp["version"]) != (source, build, runtime["version"]):
                raise ValueError("Штамп runtime расходится с манифестом.")
        elif data != blob(source, "src/" + name):
            raise ValueError(f"Файл runtime отличается от Git: {name}")
        payload["app/runtime/src/" + name] = data
    expected_source = set(git(repo, "ls-tree", "-r", "--name-only", source, "--",
                              "src/max_logistics_collector").decode().splitlines())
    expected_runtime = {"app/runtime/" + name for name in expected_source}
    expected_runtime.add("app/runtime/src/max_logistics_collector/data/application-build.json")
    if {name for name in payload if name.startswith("app/runtime/src/")} != expected_runtime:
        raise ValueError("Состав runtime отличается от точного дерева исходников.")

    for name, tool in LAUNCHERS.items():
        payload[name] = blob(delivery, "tools/" + tool)
    filename = f"MLC-{build}.zip"
    checksum = f"SHA256-MLC-{build}.txt"
    for stem in INSTRUCTIONS:
        path = f"docs/customer/short/{stem}.txt"
        text = blob(delivery, path).decode("utf-8-sig").replace("@BUILD@", build)
        text = text.replace("@ZIP@", filename).replace("@SHA256@", checksum)
        payload[stem + ".txt"] = text.encode()
        payload[stem + ".html"] = html_page(text)

    if output.exists():
        raise FileExistsError("Выберите новую папку поставки.")
    with ZipFile(seed) as previous:
        prefix = "" if MANIFEST in previous.namelist() else SEED_ROOT
        manifest = json.loads(previous.read(prefix + MANIFEST))
        dependencies = {n: item for n, item in manifest["files"].items() if n.startswith(DEPENDENCIES)
                        and not n.startswith(("app/python/Lib/site-packages/max_logistics_collector/",
                                              "app/python/Lib/site-packages/max_logistics_collector-"))}
        if not all(any(n.startswith(p) for n in dependencies) for p in DEPENDENCIES):
            raise ValueError("В исходном ZIP неполный комплект зависимостей.")
        names = sorted(payload.keys() | dependencies.keys())
        for name in names:
            check_name(name)
        if len({name.casefold() for name in names}) != len(names):
            raise ValueError("Конфликт имён для Windows.")
        output.mkdir(parents=True, exist_ok=False)
        archive = output / filename
        partial = output / (filename + ".part")
        files = {}
        with ZipFile(partial, "x") as delivery_zip:
            for name in names:
                stream = previous.open(prefix + name) if name in dependencies else BytesIO(payload[name])
                item = write_member(delivery_zip, name, stream)
                if name in dependencies and dependencies[name] != item:
                    raise ValueError(f"Не совпадает файл зависимости: {name}")
                files[name] = item
            write_member(delivery_zip, MANIFEST, BytesIO(json_bytes({
                "format": 1, "version": runtime["version"], "build": build,
                "runtime_sha": source, "delivery_sha": delivery,
                "dependency_zip_sha256": seed_sha.lower(), "private_data_included": False, "files": files,
            })))
        with ZipFile(partial) as result:
            if result.testzip() is not None:
                raise ValueError("Созданный ZIP не прошёл проверку CRC.")
        partial.rename(archive)
    (output / checksum).write_text(f"{digest(archive)} *{filename}\n", encoding="ascii")
    return archive


def main():
    parser = ArgumentParser(description=__doc__)
    for option in ("repo", "artifact", "seed", "output"):
        parser.add_argument("--" + option, required=True, type=Path)
    parser.add_argument("--seed-sha256", required=True)
    parser.add_argument("--delivery-revision", required=True)
    args = parser.parse_args()
    print(assemble(args.repo, args.artifact, args.delivery_revision,
                   args.seed, args.seed_sha256, args.output))


if __name__ == "__main__":
    main()

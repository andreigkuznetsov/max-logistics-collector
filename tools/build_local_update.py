"""Build one local ZIP for several exact installed program inventories."""
import argparse
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

import local_update as update



def stamp_private_launcher(text, build, source_commit):
    """Give the private kit a durable guard when program files are inconsistent."""
    import re

    header = f'BUILD = ("0.2.0", "{build}", "{source_commit}")'
    text, count = re.subn(r"^BUILD = \(.+\)$", header, text, flags=re.M)
    update.require(count == 1, "Не найдено место установки идентичности запуска.")
    anchor = "def main():\n"
    gate = '''def main():
    marker = ROOT / ".mlc-update" / "active.json"
    if marker.exists():
        try:
            state = json.loads(marker.read_bytes())["state"]
        except (OSError, KeyError, TypeError, ValueError):
            state = "pending"
        if state not in {"committed", "rolled_back", "ready_to_open"}:
            notify("Обновление прервано. Запустите установщик повторно для восстановления программы.", 0x30)
            return 1
'''
    update.require(text.count(anchor) == 1, "Не найдена точка защиты запускателя.")
    return text.replace(anchor, gate, 1)


def program_files(root):
    result = {update.RUNTIME_MANIFEST, "start-w11.py"}
    for prefix in update.PREFIXES:
        subtree = root / prefix
        result.update(p.relative_to(root).as_posix() for p in subtree.rglob("*")
                      if p.is_file() and p.suffix not in (".pyo", ".pyc") and "__pycache__" not in p.parts)
    if (root / "app/launch-portable.py").is_file():
        result.add("app/launch-portable.py")
    return result


def build(target, sources, destination):
    target = target.resolve(strict=True)
    sources = [(label, root.resolve(strict=True)) for label, root in sources]
    startup = (target / "start-w11.py").read_text(encoding="utf-8")
    update.require('if state not in {"committed", "rolled_back", "ready_to_open"}:' in startup
                   and 'ROOT / ".mlc-update" / "active.json"' in startup, "В целевом запускателе нет защиты незавершённого обновления.")
    target_names = program_files(target)
    for _, source in sources:
        update.require(program_files(source) == target_names, "Формат 1 поддерживает замену существующих файлов.")
    delta = []
    before = [{} for _ in sources]
    roots = [root for _, root in sources]
    sha = update.digest
    for name in sorted(target_names):
        all_paths = [(root / name).resolve(strict=True) for root in [target, *roots]]
        if len(set(all_paths)) == 1:
            continue
        hashes = {path: sha(path) for path in dict.fromkeys(all_paths)}
        target_hash = hashes[all_paths[0]]
        if all(hashes[p] == target_hash for p in all_paths[1:]):
            continue
        update.safe_relative(name)
        delta.append({"path": name, "sha256": target_hash, "bytes": all_paths[0].stat().st_size})
        for mapping, path in zip(before, all_paths[1:]):
            mapping[name] = hashes[path]
    manifest = {"format": 1, "database_migrations": False,
                "target": {"build": update.json_load(target / update.RUNTIME_MANIFEST)["build"],
                           "runtime_manifest_sha256": sha(target / update.RUNTIME_MANIFEST)},
                "sources": [{"build": update.json_load(root / update.RUNTIME_MANIFEST)["build"],
                             "label": label, "runtime_manifest_sha256": sha(root / update.RUNTIME_MANIFEST),
                             "before": hashes} for (label, root), hashes in zip(sources, before)],
                "files": delta}
    with ZipFile(destination, "x", compression=ZIP_DEFLATED) as bundle:
        bundle.writestr("update-manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        for row in delta:
            bundle.write(target / row["path"], "program/" + row["path"])
    with ZipFile(destination) as bundle:
        verified = update.read_manifest(bundle)
        update.verify_payload(bundle, verified)
        for root in roots:
            # On the build stand runtime junctions are materialized only at delivery.
            if not any(name.startswith(("app/python/", "app/browsers/")) for name in (row["path"] for row in delta)):
                update.source_for(root, verified)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True, type=Path)
    parser.add_argument("--source", required=True, nargs=2, action="append", metavar=("LABEL", "PATH"))
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.target, [(label, Path(path)) for label, path in args.source], args.output),
                     ensure_ascii=True))

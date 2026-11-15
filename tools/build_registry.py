"""One explicit, persistent build-number authority shared by all release builders."""
import argparse
from datetime import datetime,timezone,date
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
from uuid import uuid4,UUID

PROJECT='max-logistics-collector'
ENVIRONMENT='MAX_LOGISTICS_BUILD_REGISTRY'
CONFIG='maxlogistics.buildRegistry'


def utc_now():return datetime.now(timezone.utc)
def timestamp(value):return value.astimezone(timezone.utc).isoformat(timespec='microseconds').replace('+00:00','Z')


def _legacy(path):
    raw=Path(path).read_bytes();value=json.loads(raw)
    build=value['build'];match=re.fullmatch(r'([0-9]{4})\.([0-9]{2})\.([0-9]{2})\.([1-9][0-9]*)',build)
    if match is None:raise ValueError('Исторический артефакт не содержит календарный номер')
    day=date(*map(int,match.groups()[:3])).isoformat();sequence=int(match[4])
    commit=value.get('source_commit',value.get('runtime_sha'));version=value['version']
    if not isinstance(commit,str) or not re.fullmatch('[0-9a-f]{40}',commit) or not isinstance(version,str) or not version.strip():
        raise ValueError('Нет достоверных метаданных исторического артефакта')
    return dict(digest=sha256(raw).hexdigest(),day=day,sequence=sequence,commit=commit,version=version)


def initialize_registry(path,*,legacy_artifacts=()):
    """Explicit one-time setup. No existing authority or artifact is overwritten."""
    legacy=[_legacy(p) for p in legacy_artifacts]
    path=Path(path).absolute();path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('xb'):pass
    connection=sqlite3.connect(path,isolation_level=None,timeout=30)
    try:
        connection.execute('PRAGMA foreign_keys=ON')
        connection.execute('BEGIN IMMEDIATE')
        connection.execute('CREATE TABLE registry (singleton INTEGER PRIMARY KEY CHECK(singleton=1),project TEXT NOT NULL,registry_id TEXT NOT NULL) STRICT')
        connection.execute("CREATE TABLE allocations (build_date TEXT NOT NULL,sequence INTEGER NOT NULL CHECK(sequence>0),allocation_id TEXT NOT NULL UNIQUE,assigned_at TEXT NOT NULL,kind TEXT NOT NULL CHECK(kind IN ('issued','reserved')),source_commit TEXT,version TEXT,PRIMARY KEY(build_date,sequence),CHECK((kind='issued')=(source_commit IS NOT NULL AND version IS NOT NULL))) STRICT")
        connection.execute('CREATE TABLE legacy_artifacts (digest TEXT PRIMARY KEY,build_date TEXT NOT NULL,sequence INTEGER NOT NULL,source_commit TEXT NOT NULL,version TEXT NOT NULL,FOREIGN KEY(build_date,sequence) REFERENCES allocations(build_date,sequence)) STRICT')
        connection.execute('INSERT INTO registry VALUES(1,?,?)',(PROJECT,str(uuid4())))
        connection.execute('PRAGMA user_version=1')
        stamp=timestamp(utc_now())
        for row in legacy:
            connection.execute("INSERT OR IGNORE INTO allocations VALUES(?,?,?,?, 'reserved',NULL,NULL)",
                (row['day'],row['sequence'],str(uuid4()),stamp))
            connection.execute('INSERT OR IGNORE INTO legacy_artifacts VALUES(?,?,?,?,?)',
                (row['digest'],row['day'],row['sequence'],row['commit'],row['version']))
        connection.execute('COMMIT')
    except BaseException:
        if connection.in_transaction:connection.execute('ROLLBACK')
        raise
    finally:connection.close()
    return registry_info(path)


def _open(path,*,timeout=30):
    path=Path(path).resolve(strict=True)
    connection=sqlite3.connect(path.as_uri()+'?mode=rw',uri=True,isolation_level=None,timeout=timeout)
    try:
        row=connection.execute('SELECT project,registry_id FROM registry WHERE singleton=1').fetchone()
        if connection.execute('PRAGMA user_version').fetchone()[0]!=1 or row is None or row[0]!=PROJECT or str(UUID(row[1]))!=row[1]:
            raise ValueError('Неподтверждённый реестр сборок')
        connection.execute('PRAGMA foreign_keys=ON')
        return connection,row[1]
    except BaseException:
        connection.close();raise


def resolve_registry(repo,explicit=None):
    if explicit is not None:
        path=Path(explicit)
        if not path.is_absolute():raise ValueError('Путь общего реестра должен быть абсолютным')
        return path.resolve(strict=True)
    configured=os.environ.get(ENVIRONMENT)
    if not configured:
        result=subprocess.run(['git','config','--local','--get',CONFIG],cwd=repo,capture_output=True)
        if result.returncode not in (0,1):raise ValueError('Не удалось прочитать настройку реестра сборок')
        configured=result.stdout.decode().strip() if result.returncode==0 else None
    if not configured:raise ValueError('Не настроен единый реестр сборок: укажите --build-registry, '+ENVIRONMENT+' или Git '+CONFIG)
    path=Path(configured)
    if not path.is_absolute():raise ValueError('Путь общего реестра должен быть абсолютным')
    return path.resolve(strict=True)


def allocate_build(path,source,*,timeout=30):
    """Reserve a fresh number durably before any artifact can be published."""
    if (not isinstance(source['version'],str) or not source['version'].strip() or
        not re.fullmatch('[0-9a-f]{40}',source['source_commit']) or
        type(source['revision_count']) is not int or source['revision_count']<1):raise ValueError('Недостоверное основание сборки')
    connection,registry_id=_open(path,timeout=timeout)
    try:
        connection.execute('BEGIN IMMEDIATE')
        now=utc_now();day=now.astimezone(timezone.utc).date().isoformat();stamp=timestamp(now)
        sequence=connection.execute('SELECT COALESCE(MAX(sequence),0)+1 FROM allocations WHERE build_date=?',(day,)).fetchone()[0]
        allocation_id=str(uuid4())
        connection.execute("INSERT INTO allocations VALUES(?,?,?,?, 'issued',?,?)",
            (day,sequence,allocation_id,stamp,source['source_commit'],source['version']))
        connection.execute('COMMIT')
        return dict(schema_version=3,**source,build=day.replace('-','.')+'.'+str(sequence),
                    build_date=day,build_sequence=sequence,registry_id=registry_id,
                    allocation_id=allocation_id,assigned_at=stamp)
    except BaseException:
        if connection.in_transaction:connection.execute('ROLLBACK')
        raise
    finally:connection.close()


def registry_info(path):
    connection,registry_id=_open(path)
    try:
        return dict(registry_id=registry_id,issued=connection.execute("SELECT count(*) FROM allocations WHERE kind='issued'").fetchone()[0],
            reserved=connection.execute("SELECT count(*) FROM allocations WHERE kind='reserved'").fetchone()[0],
            legacy_artifacts=connection.execute('SELECT count(*) FROM legacy_artifacts').fetchone()[0],
            legacy_collisions=[dict(day=r[0],sequence=r[1],sources=r[2]) for r in connection.execute(
                'SELECT build_date,sequence,count(DISTINCT source_commit) FROM legacy_artifacts GROUP BY build_date,sequence HAVING count(DISTINCT source_commit)>1')])
    finally:connection.close()


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('init','info'))
    parser.add_argument('--registry',type=Path,required=True)
    parser.add_argument('--import-artifact',type=Path,action='append',default=[])
    args=parser.parse_args(argv)
    value=initialize_registry(args.registry,legacy_artifacts=args.import_artifact) if args.action=='init' else registry_info(args.registry)
    print(json.dumps(value,ensure_ascii=False));return 0


if __name__=='__main__':raise SystemExit(main())

"""Public identity; version comes from project metadata, build from the artifact."""
from dataclasses import dataclass
from datetime import date,datetime,timezone
from importlib import metadata,resources
import json
from pathlib import Path
import re
import tomllib
from uuid import UUID

PRODUCT_NAME='Контроль качества загрузки'
AUTHOR='Андрей Кузнецов'
TELEGRAM='@andreikuzn'
TELEGRAM_URL='https://t.me/andreikuzn'
DESCRIPTION='Сбор сообщений и подготовка статистических отчётов из MAX чата «Некачественная загрузка».'
WINDOWS_APP_ID='MaxLogisticsCollector.LoadingQuality'
BUILD_RESOURCE='data/application-build.json'
BUILD_SCHEMA_VERSIONS=(2,3)


@dataclass(frozen=True)
class Identity:
    version:str|None
    build:str|None
    source_commit:str|None=None
    source_stand:bool=False


def resource_bytes(name):
    return resources.files(__package__).joinpath(name).read_bytes()


def load_identity():
    """No Git, subprocess, network or per-launch build-number generation."""
    try:raw=resource_bytes(BUILD_RESOURCE)
    except FileNotFoundError:
        project=Path(__file__).resolve().parents[2]/'pyproject.toml'
        if project.is_file():
            version=tomllib.loads(project.read_text(encoding='utf8'))['project']['version']
        else:
            try:
                distribution=metadata.distribution('max-logistics-collector')
                own_file=Path(__file__).resolve()
                owns_module=any(Path(distribution.locate_file(f)).resolve()==own_file for f in distribution.files or ())
                version=distribution.version if owns_module else None
            except metadata.PackageNotFoundError:version=None
        return Identity(version,None)
    try:
        value=json.loads(raw)
        version=value['version'];build=value['build'];commit=value['source_commit']
        count=value['revision_count'];sequence=value['build_sequence']
        day=value['build_date']
        schema=value['schema_version']
        if type(schema) is not int or schema not in BUILD_SCHEMA_VERSIONS or not isinstance(version,str) or not version.strip():raise ValueError()
        if not isinstance(commit,str) or not re.fullmatch('[0-9a-f]{40}',commit):raise ValueError()
        if not isinstance(day,str) or date.fromisoformat(day).isoformat()!=day:raise ValueError()
        if type(count) is not int or count<1 or type(sequence) is not int or sequence<1:raise ValueError()
        if schema==2 and sequence>count:raise ValueError()
        if schema==3:
            for field in ('registry_id','allocation_id'):
                identifier=value[field]
                if not isinstance(identifier,str) or str(UUID(identifier))!=identifier:raise ValueError()
            assigned=value['assigned_at']
            if not isinstance(assigned,str) or not assigned.endswith('Z'):raise ValueError()
            moment=datetime.fromisoformat(assigned)
            if moment.utcoffset()!=timezone.utc.utcoffset(moment) or moment.date().isoformat()!=day:raise ValueError()
        if build!=f'{day.replace("-",".")}.{sequence}':raise ValueError()
        return Identity(version,build,commit)
    except (ValueError,KeyError,TypeError):
        # Malformed artifact metadata must not turn into plausible invented data.
        return Identity(None,None)

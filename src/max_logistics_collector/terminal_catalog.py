"""Validated import plans. Workbook content is data, never instructions."""
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import re

HEADERS = ('Код филиала / терминала', 'Филиал / терминал', 'Код дивизиона', 'Дивизион', 'Код региона', 'Регион')
SHEET = 'Справочник'
CODE = re.compile(r'(?:[A-Z]{3}|[A-Z][0-9]{2})', re.ASCII)
IDENTIFIER = re.compile(r'[A-Z][A-Z0-9_]*', re.ASCII)

class CatalogError(ValueError):
    pass

@dataclass(frozen=True)
class Terminal:
    code: str
    name: str
    division_code: str | None
    division: str | None
    region_code: str
    region: str

@dataclass(frozen=True)
class CatalogSource:
    filename: str
    sha256: str
    worksheet: str = SHEET

@dataclass(frozen=True)
class ImportPlan:
    source: CatalogSource
    rows: tuple[tuple[int, Terminal], ...]
    base: str
    additions: tuple[str, ...]
    changes: tuple[str, ...]
    unchanged: tuple[str, ...]
    errors: tuple[str, ...]

    @property
    def digest(self):
        return fingerprint(asdict(self))

    def payload(self):
        return {**asdict(self), 'confirmation': self.digest}


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':')).encode('ascii')).hexdigest()


def validate_terminal(row):
    if not isinstance(row, Terminal):
        raise CatalogError('terminal_record_required')
    for field, value in asdict(row).items():
        if field in ('division_code', 'division') and value is None:
            continue
        if not isinstance(value, str) or not value.strip() or value != value.strip() or any(ord(c)<32 for c in value):
            raise CatalogError('invalid_' + field)
    if not CODE.fullmatch(row.code):
        raise CatalogError('invalid_terminal_code')
    if (row.division_code is None) != (row.division is None):
        raise CatalogError('incomplete_division')
    if not IDENTIFIER.fullmatch(row.region_code) or (row.division_code is not None and not IDENTIFIER.fullmatch(row.division_code)):
        raise CatalogError('invalid_hierarchy_code')


def hierarchy_errors(rows):
    errors = []
    regions, region_names, divisions, division_names = {}, {}, {}, {}
    for row in rows:
        try:
            validate_terminal(row)
        except CatalogError as exc:
            errors.append(str(exc));continue
        for mapping, key, value, reason in (
            (regions,row.region_code,row.region,'region_code_name_conflict'),
            (region_names,row.region,row.region_code,'region_name_code_conflict'),
            (divisions,row.division_code,(row.division,row.region_code),'division_name_or_region_conflict'),
            (division_names,row.division,row.division_code,'division_name_code_conflict')):
            if key is None:continue
            if key in mapping and mapping[key] != value:errors.append(reason + ':' + row.code)
            mapping[key] = value
    return tuple(sorted(set(errors)))


def read_workbook(path):
    """Only the named sheet, exact headers, no formulas/errors/nontext guessing."""
    from openpyxl import load_workbook
    from io import BytesIO
    path=Path(path); raw=path.read_bytes()
    source=CatalogSource(path.name,hashlib.sha256(raw).hexdigest())
    rows=[];errors=[]
    with BytesIO(raw) as stream:
        wb=load_workbook(stream,read_only=True,data_only=False,keep_links=False)
        try:
            if SHEET not in wb.sheetnames:return source,(),('missing_catalog_sheet',)
            it=wb[SHEET].iter_rows()
            header=next(it,())
            if tuple(c.value for c in header)!=HEADERS:return source,(),('invalid_catalog_headers',)
            for number,cells in enumerate(it,2):
                values=tuple(c.value for c in cells)
                if all(v is None for v in values):continue
                if len(values)!=6 or any(c.data_type in ('f','e') for c in cells):
                    errors.append(f'row:{number}:invalid_cells');continue
                if any(v is not None and not isinstance(v,str) for v in values):
                    errors.append(f'row:{number}:nontext_value');continue
                values=tuple(v.strip() if isinstance(v,str) and v.strip() else None for v in values)
                values=tuple(v.upper() if i in (0,2,4) and v is not None else v for i,v in enumerate(values))
                row=Terminal(*values)
                try:validate_terminal(row)
                except CatalogError as exc:errors.append(f'row:{number}:{exc}');continue
                rows.append((number,row))
        finally:wb.close()
    return source,tuple(rows),tuple(errors)


def make_plan(source, rows, current, generation, errors=()):
    if (not isinstance(source,CatalogSource) or source.worksheet!=SHEET or
        not isinstance(source.filename,str) or Path(source.filename).name!=source.filename or not source.filename or
        not isinstance(source.sha256,str) or re.fullmatch('[0-9a-f]{64}',source.sha256) is None):
        raise CatalogError('invalid_import_source')
    errors=list(errors);seen=set();source_rows=set();incoming={}
    for number,row in rows:
        if type(number) is not int or number<2:raise CatalogError('invalid_source_row')
        validate_terminal(row)
        if number in source_rows:errors.append(f'row:{number}:duplicate_source_row')
        source_rows.add(number)
        if row.code in seen:errors.append(f'row:{number}:duplicate_terminal_code')
        seen.add(row.code);incoming[row.code]=row
    if not rows and not errors:errors.append('empty_catalog')
    merged={r.code:r for r in current};merged.update(incoming)
    errors.extend(hierarchy_errors(merged.values()))
    old={r.code:r for r in current}
    return ImportPlan(source,tuple(rows),generation,
        tuple(sorted(c for c in incoming if c not in old)),
        tuple(sorted(c for c,r in incoming.items() if c in old and r!=old[c])),
        tuple(sorted(c for c,r in incoming.items() if c in old and r==old[c])),tuple(sorted(set(errors))))

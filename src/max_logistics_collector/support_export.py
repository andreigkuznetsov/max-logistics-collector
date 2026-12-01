"""Allowlisted support ZIP and bounded application-owned technical journal.

No traversal of operation folders, DB reads, DOM, media or browser profile IO.
"""
from contextlib import contextmanager
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from threading import RLock
from uuid import uuid4
import json
import os
import stat
from zipfile import ZipFile, ZIP_DEFLATED

from .support_details import project, failure_context

SLOTS = 8
SLOT_BYTES = 128 * 1024
DIRECTORY = 'technical-journal-v1'
FORMAT = 'max-logistics-technical/1'
LOCK = RLock()
STATUSES = {'success', 'incomplete', 'error', 'cancelled'}
COUNTERS = {'inserted', 'updated', 'no_change'}
CATEGORIES = {'accepted', 'clarification', 'excluded', 'not_included'}
NETWORK_COUNTERS = {'pages', 'scrolls', 'keys', 'stored', 'quarantined', 'unverified_0934', 'sender_unverified',
                    'author_named', 'author_browser_cache', 'author_eligible', 'author_cache_error',
                    'upper_live_witness', 'upper_login_seen', 'upper_login_decoded', 'upper_other_login_responses',
                    'upper_viewer_confirmed', 'upper_target_rows', 'upper_last_usable_shape',
                    'upper_last_id_parsed', 'upper_last_time_parsed', 'upper_last_time_after_server',
                    'upper_witness_registered', 'upper_update_code', 'upper_socket_closed', 'upper_relogged',
                    'upper_id_matches', 'upper_time_matches', 'upper_chat_reply_confirmed', 'upper_chat_reply_conflict', 'upper_chat_reply_limit'}
RECORD_BYTES = 32 * 1024


def _safe_path(path):
    path = Path(path).absolute()
    for part in (path, *path.parents):
        if part.exists() and part.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError('journal_link_refused')
    return path


def _counts(value, allowed):
    if not isinstance(value, dict):
        return {}
    return {k: v for k, v in value.items() if k in allowed and type(v) is int and 0 <= v < 10**12}


def _record(value):
    """Re-project untrusted on-disk bytes, never export raw strings/errors."""
    from uuid import UUID
    if not isinstance(value, dict) or value.get('status') not in STATUSES:
        raise ValueError('invalid_journal_record')
    operation = str(UUID(value['operation']))
    instant = datetime.fromisoformat(value['time'])
    if instant.utcoffset() is None:
        raise ValueError('invalid_journal_time')
    result = dict(operation=operation, time=instant.astimezone(UTC).isoformat(),
                  status=value['status'], counts=_counts(value.get('counts'), COUNTERS),
                  categories=_counts(value.get('categories'), CATEGORIES),
                  checked_intervals=value.get('checked_intervals') if type(value.get('checked_intervals')) is int and 0 <= value['checked_intervals'] < 100000 else 0)
    result['counts_scope']='committed_observations'
    result['observation_counts']=dict(result['counts'])  # Legacy counts stays an alias.
    result['observations_total']=sum(result['counts'].values())
    unique=value.get('message_counts')
    result['message_counts']=_counts(unique,COUNTERS) if isinstance(unique,dict) else None
    result['message_counts_scope']='unique_read_messages_per_operation'
    result['message_counts_unavailable']=None if isinstance(unique,dict) else (
        'legacy_record' if 'diagnostic_version' not in value or value.get('message_counts_unavailable')=='legacy_record' else 'not_recorded')
    for key in ('messages_read', 'run_id'):
        n = value.get(key)
        if type(n) is int and 0 <= n < 10**12:
            result[key] = n
    from .card_failures import safe_card_problem
    cards=value.get('card_problems')
    if isinstance(cards,(list,tuple)):
        result['card_problems']=[p for item in cards[:64] if (p:=safe_card_problem(item)) is not None]
        result['skipped_cards']=value.get('skipped_cards') is True
        result['read_errors']=value.get('read_errors') if type(value.get('read_errors')) is int and 0<=value['read_errors']<=10**6 else None
    source_details=value.get('source_details')
    if isinstance(source_details,dict):
        details=_counts(source_details, NETWORK_COUNTERS)
        for key in ('upper_login_end_delta_ms','upper_first_end_delta_ms'):
            offset=source_details.get(key)
            if type(offset) is int and abs(offset)<10**12:
                details[key]=offset
        if details:
            result['source_details']=details
    return project(value, result)




@contextmanager
def _guard(root):
    import msvcrt
    path = _safe_path(root / 'lock.bin')
    with path.open('r+b') as stream:
        info = os.fstat(stream.fileno())
        if info.st_nlink != 1 or info.st_size != 1 or stream.read(1) != b'L':
            raise ValueError('journal_lock_refused')
        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            yield
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def _owner(root):
    path = _safe_path(root / 'owner.json')
    with path.open('rb') as stream:
        info = os.fstat(stream.fileno())
        if info.st_nlink != 1 or info.st_size > 256:
            raise ValueError('journal_owner_refused')
        value = json.loads(stream.read(257))
    from uuid import UUID
    if not isinstance(value, dict) or value.get('format') != FORMAT:
        raise ValueError('journal_owner_refused')
    generation = value.get('generation', -1)
    if type(generation) is not int or not -1 <= generation < 10**12:
        raise ValueError('journal_generation_refused')
    return str(UUID(value['owner'])), generation



def _advance_owner(root, owner, generation):
    path = _safe_path(root / 'owner.json')
    previous, previous_generation = _owner(root)
    if previous != owner or generation < previous_generation:
        raise ValueError('journal_owner_changed')
    payload = json.dumps(dict(format=FORMAT, owner=owner, generation=generation)).encode('ascii')
    with path.open('r+b') as stream:
        if os.fstat(stream.fileno()).st_nlink != 1:
            raise ValueError('journal_owner_refused')
        stream.write(payload)
        stream.truncate()
        stream.flush()
        os.fsync(stream.fileno())


def _slot(path, index, owner):
    _safe_path(path)
    with path.open('rb') as stream:
        info = os.fstat(stream.fileno())
        if info.st_nlink != 1 or info.st_size > SLOT_BYTES:
            raise ValueError('journal_file_refused')
        lines = stream.read(SLOT_BYTES + 1).splitlines()
    header = json.loads(lines[0])
    if (not isinstance(header, dict) or header.get('format') != FORMAT or header.get('owner') != owner or header.get('slot') != index
            or type(header.get('generation')) is not int or not 0 <= header['generation'] < 10**12 or header['generation'] % SLOTS != index):
        raise ValueError('journal_owner_refused')
    return header, [_record(json.loads(line)) for line in lines[1:]], info


def _result_record(result, attempts=None, *, ui_offset='+03:00', source_mode=None):
    from .storage import RequestedPeriod
    from .refresh_state import ZONE
    period = result.requested
    valid_period = isinstance(period, RequestedPeriod)
    def bounds(a, b):
        zone = ZONE if ui_offset == '+03:00' else UTC
        return [a.astimezone(zone).isoformat(), b.astimezone(zone).isoformat()]
    rows = list(attempts or ())
    stop_stage, exception = failure_context(result, rows)
    return _record(dict(operation=str(uuid4()), time=datetime.now(UTC).isoformat(),
                          status=result.status, counts=result.counts, message_counts=result.message_counts, categories=result.categories,
                          messages_read=result.messages_read, run_id=result.run_id,
                          card_problems=getattr(result,'card_problems',()), skipped_cards=getattr(result,'skipped_cards',False),
                          read_errors=getattr(result,'read_errors',None),
                          checked_intervals=len(result.checked), stop_reason=result.stop_reason,
                          diagnostic_version=3, source_mode=source_mode, source_details=result.source_details,
                          requested_period=bounds(period.requested_from, period.requested_to) if valid_period else None,
                          requested_timezone={'+03:00': 'Europe/Moscow', '+00:00': 'UTC'}.get(ui_offset) if valid_period else None,
                          confirmed_bounds=[bounds(a,b) for a,b in result.checked[:64]],
                          stop_stage=stop_stage, exception=exception,
                          backup_diagnostic=getattr(result, 'backup_diagnostic', None),
                          attempts=rows, attempt_count=rows[-1]['number'] if rows else 0))


def append(workspace, result):
    """Direct owned-journal operation; production refresh uses append_bounded."""
    return _append_value(workspace, _result_record(result))


def _append_value(workspace, record):
    """Rotate by reusing only validated owned slots; no rename/remove/unlink."""
    from .private_files import private_directory
    root = _safe_path(Path(workspace) / DIRECTORY)
    record = _record(record)
    payload = (json.dumps(record, ensure_ascii=True, separators=(',', ':')) + '\n').encode('utf8')
    with LOCK:
        if not root.exists():
            private_directory(root, exclusive=True)
            with (root / 'owner.json').open('x', encoding='ascii') as stream:
                json.dump(dict(format=FORMAT, owner=str(uuid4()), generation=-1), stream)
                stream.flush()
                os.fsync(stream.fileno())
            with (root / 'lock.bin').open('xb') as stream:
                stream.write(b'L')
        else:
            private_directory(root)
        with _guard(root):
            owner, owner_generation = _owner(root)
            slots = []
            for index in range(SLOTS):
                path = root / ('slot-' + str(index) + '.jsonl')
                if path.exists():
                    header, records, info = _slot(path, index, owner)
                    slots.append((header['generation'], index, info))
            generation, index, info = max(slots, default=(-1, -1, None))
            if owner_generation > generation:
                raise ValueError('journal_history_missing')
            rotate = info is None or info.st_size + len(payload) > SLOT_BYTES
            if rotate:
                generation += 1
                index = (index + 1) % SLOTS
            path = root / ('slot-' + str(index) + '.jsonl')
            old = next((s for s in slots if s[1] == index), None)
            _safe_path(path)
            mode = 'r+b' if old else 'xb'
            with path.open(mode) as stream:
                current = os.fstat(stream.fileno())
                if old and (current.st_ino != old[2].st_ino or current.st_nlink != 1):
                    raise ValueError('journal_identity_changed')
                if rotate:
                    header = dict(format=FORMAT, owner=owner, slot=index, generation=generation)
                    stream.seek(0)
                    stream.write((json.dumps(header) + '\n').encode('ascii') + payload)
                    stream.truncate()
                else:
                    stream.seek(0, 2)
                    stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            _advance_owner(root, owner, generation)


def read(workspace):
    root = _safe_path(Path(workspace) / DIRECTORY)
    records, missing = [], []
    generations = {}
    with LOCK:
        if not root.exists():
            return [], []
        try:
            with _guard(root):
                owner, owner_generation = _owner(root)
                for index in range(SLOTS):
                    path = root / ('slot-' + str(index) + '.jsonl')
                    if not path.exists():
                        continue
                    try:
                        header, rows, _ = _slot(path, index, owner)
                        generations[index] = header['generation']
                        records.extend((header['generation'], row) for row in rows)
                    except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError, RecursionError):
                        missing.append('slot-' + str(index))
                high = max([owner_generation, *generations.values()])
                expected = {g % SLOTS: g for g in range(max(0, high - SLOTS + 1), high + 1)}
                for index, generation in expected.items():
                    if generations.get(index) != generation:
                        missing.append('slot-' + str(index))
                records = [(g, row) for g, row in records if expected.get(g % SLOTS) == g]
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            return [], ['journal_unavailable']
    missing = sorted(set(missing))
    return [row for _, row in sorted(records, key=lambda pair: (pair[0], pair[1]['time']))], missing


def saved_update_log():
    """Read the updater's bounded public summary. Never open program or SQLite."""
    import os
    import re
    local = os.environ.get('LOCALAPPDATA')
    if not local or not Path(local).is_absolute():
        return []
    root = Path(local) / 'MAX-Logistics-Collector-Updater'
    path = root / 'update-log.json'
    try:
        if any(p.is_symlink() or p.is_junction() for p in (root.parent, root, path)):
            return []
        with path.open('rb') as stream:
            data = stream.read(65537)
        if len(data) > 65536:
            return []
        value = json.loads(data)
        if value.get('format') != 1 or not isinstance(value.get('records'), list):
            return []
    except (OSError, ValueError, TypeError, AttributeError):
        return []
    stages = {'package', 'space', 'confirmation', 'close', 'stage', 'replace', 'verify', 'launch', 'complete', 'recovery'}
    results = {'running', 'succeeded', 'failed', 'cancelled', 'rolled_back', 'rollback_failed'}
    records = []
    for item in value['records'][-16:]:
        if not isinstance(item, dict):
            continue
        stage, result = item.get('stage'), item.get('result')
        if not isinstance(stage, str) or stage not in stages or not isinstance(result, str) or result not in results:
            continue
        row = {'stage': stage, 'result': result}
        for name in ('before_build', 'after_build'):
            build = item.get(name)
            row[name] = build if isinstance(build, str) and re.fullmatch(r'[0-9]{4}\.[0-9]{2}\.[0-9]{2}\.[0-9]{1,5}', build) else None
        failed = item.get('failed_stage')
        if isinstance(failed, str) and failed in stages:
            row['failed_stage'] = failed
        records.append(row)
    return records


def export_bytes(workspace, *, identity=None):
    from .app_identity import load_identity
    identity = identity if identity is not None else load_identity()
    records, missing = read(workspace)
    updates = saved_update_log()
    # Only validated build identifiers, never arbitrary manifest strings.
    import re
    def public(value, pattern):
        return value if isinstance(value, str) and re.fullmatch(pattern, value) else None
    metadata = dict(format=2, version=public(identity.version, r'[0-9.]{1,30}'),
                    build=public(identity.build, r'(?:passive-stand\.[1-9][0-9]{0,5}(?:-rc[1-9][0-9]{0,2})?|local-candidate\.[1-9][0-9]{0,2})' if identity.source_stand else r'[0-9.]{1,40}'),
                    source_sha=public(identity.source_commit, r'[0-9a-f]{40}'),
                    data_directory='<DATA>', journal_directory='<DATA>/' + DIRECTORY,
                    operations=len(records), unavailable_slots=missing,
                    collection_materials='not_included',
                    warning='No journal records available' if not records else None)
    if identity.source_stand:
        metadata['artifact_kind'] = 'source_stand'
    stream = BytesIO()
    with ZipFile(stream, 'w', compression=ZIP_DEFLATED) as archive:
        archive.writestr('metadata.json', json.dumps(metadata, indent=2))
        if updates:
            archive.writestr('update-log.json', json.dumps({'format': 1, 'records': updates}, indent=2))
        archive.writestr('operations.jsonl', ''.join(json.dumps(row, ensure_ascii=True) + '\n' for row in records))
        archive.writestr('README.txt', 'Technical support export. No messages, DB, DOM, screenshots, media, profiles or credentials.\nPaths use <DATA>; no user name or absolute path is exported.\nMissing/expired journal material does not prove collection success or coverage.\n')
    return stream.getvalue()


def save(workspace, destination, *, identity=None):
    payload = export_bytes(workspace, identity=identity)
    # No overwrite of a report, DB or unrelated existing file, even if selected.
    with Path(destination).open('xb') as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())




def append_bounded(workspace, result, *, timeout=2, attempts=None, ui_offset='+03:00', source_mode=None):
    """Isolated writer does not reexecute the GUI host's __main__ on Windows."""
    import subprocess
    import sys
    import time
    deadline = time.monotonic() + timeout
    payload = json.dumps(_result_record(result, attempts, ui_offset=ui_offset, source_mode=source_mode),
                         ensure_ascii=True,
                         separators=(',', ':')).encode('ascii')
    if len(payload) > RECORD_BYTES:
        raise ValueError('technical_record_too_large')
    bootstrap = ('import sys,json; sys.path.insert(0,sys.argv[1]); '
                 'from max_logistics_collector.support_export import _append_value; '
                 f'_append_value(sys.argv[2],json.loads(sys.stdin.buffer.read({RECORD_BYTES})))')
    process = subprocess.Popen([sys.executable, '-I', '-B', '-c', bootstrap,
                                str(Path(__file__).resolve().parent.parent), str(workspace)],
                               stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    try:
        try:
            process.communicate(payload, timeout=max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            process.kill()
            try:
                process.communicate(timeout=1)
            except subprocess.TimeoutExpired:
                raise RuntimeError('technical_writer_not_reaped') from None
            return False
        return process.returncode == 0
    finally:
        if process.stdin is not None:
            process.stdin.close()

"""Read-only backup presentation from managed metadata and committed data events."""

from dataclasses import asdict
from datetime import datetime, timedelta, timezone

from . import backup_catalog as catalog
from .descriptor_control import decode_control
from .private_files import check_private

MOSCOW = timezone(timedelta(hours=3))
UNKNOWN = 'неизвестно'
DECISIONS = ('flight_decisions', 'case_decisions', 'manual_author_events')
DATA_EVENTS = ('message_versions', 'reply_versions', 'terminal_imports',
               'directory_operations', 'catalog_structure_events', *DECISIONS)


def moscow_time(value):
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.utcoffset() is not None:
            return stamp.astimezone(MOSCOW).strftime('%d.%m.%Y %H:%M:%S')
    except (TypeError, ValueError, OverflowError):
        pass
    return UNKNOWN


def tables(connection):
    return {row[0] for row in connection.execute("SELECT name FROM sqlite_schema WHERE type='table'")}


def last_data_change(connection):
    """Latest recorded effective data event, excluding run and observation receipts."""
    latest = None
    existing = tables(connection)
    try:
        for table in DATA_EVENTS:
            if table not in existing:
                continue
            for (value,) in connection.execute(f'SELECT recorded_at FROM {table}'):
                stamp = datetime.fromisoformat(value)
                if stamp.utcoffset() is None:
                    return None
                if latest is None or stamp > latest:
                    latest = stamp
    except (TypeError, ValueError, OverflowError):
        return None
    return latest.isoformat() if latest else None


def differences(current, copied):
    def messages(connection):
        return {tuple(r[:4]):tuple(r[4:]) for r in connection.execute("""
            SELECT m.source_system,m.identity_namespace,m.chat_id,m.source_message_id,v.*
            FROM messages m JOIN message_versions v ON v.message_id=m.id
            WHERE v.revision=(SELECT MAX(revision) FROM message_versions WHERE message_id=m.id)
        """)}
    def events(connection):
        existing = tables(connection)
        return {(table, *row) for table in DECISIONS if table in existing
                for row in connection.execute(f'SELECT * FROM {table}')}
    if current.execute('PRAGMA user_version').fetchone() != copied.execute('PRAGMA user_version').fetchone():
        return None
    left, right = messages(current), messages(copied)
    before, after = events(current), events(copied)
    return (len(left.keys()-right.keys()), len(right.keys()-left.keys()),
            sum(left[k]!=right[k] for k in left.keys()&right.keys()),
            len(before-after), len(after-before))


def restore_status(store):
    """Follow durable, hash-bound requests, including cancelled later switches."""
    owner = store._owner
    descriptor = owner._descriptor
    try:
        for _ in range(128):
            event = getattr(descriptor, 'activation', None)
            if not event:
                meta, _ = catalog._load(owner._profile_root.parent/'workspace.json')
                if (descriptor.generation == 1 and meta.get('storage_id') == descriptor.storage_id
                        and meta.get('restore_history_known') is True):
                    return 'Восстановление из копии не выполнялось'
                break
            root = owner._profile_root
            for component in ('restore-candidates', descriptor.storage_id, event['attempt_id']):
                root /= component
                check_private(root)
            request, _ = catalog._load(root/'request.json')
            selection = request['selection']
            if (catalog._hash(catalog._json(request)) != event['request_sha256']
                    or selection['backup_id'] != event['backup_id']):
                break
            if event['outcome'] == 'activated':
                value = moscow_time(selection['created_at'])
                if event['candidate'] == asdict(descriptor.active) and value != UNKNOWN:
                    return 'Восстановлена из копии от ' + value
                break
            previous = decode_control(catalog._json(selection['expected_descriptor']))
            if previous.generation >= descriptor.generation or previous.active != descriptor.active:
                break
            descriptor = previous
    except Exception:
        pass
    return 'Нет сведений о восстановлении'

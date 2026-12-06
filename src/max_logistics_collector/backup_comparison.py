"""Plain-text comparison of the current data and one verified snapshot."""

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
import json
from types import SimpleNamespace

from .backup_display_state import UNKNOWN, moscow_time, tables
from .saved_flights import candidate_fragments, message_clock, offset_value
from .storage.sqlite import _forwarded_text

FIELDS = {
    'revision': 'Номер версии',
    'text': 'Текст',
    'author_name': 'Автор из MAX',
    'author_name_origin': 'Источник имени',
    'message_time_raw': 'Исходная отметка отправки',
    'message_time_value': 'Дата и время отправки',
    'message_time_precision': 'Точность времени отправки',
    'message_time_zone': 'Часовой пояс отправки',
    'availability': 'Доступность',
    'last_content_change_detected_at': 'Обнаружено изменение текста',
    'last_source_edit_detected_at': 'Обнаружено редактирование',
    'source_edited_at_value': 'Дата и время редактирования',
    'source_edited_at_precision': 'Точность времени редактирования',
    'source_edited_at_zone': 'Часовой пояс редактирования',
    'source_edited_at_raw': 'Исходная отметка редактирования',
    'source_edit_event_key': 'Идентификатор редактирования',
    'source_edit_evidence_raw': 'Подтверждение редактирования',
}
SCOPE = 'm.source_system,m.identity_namespace,m.chat_id,m.source_message_id'
ACTIONS = {'apply': 'Номер рейса исправлен', 'exclude': 'Сообщение исключено',
           'undo_apply': 'Исправление номера отменено', 'undo_exclude': 'Исключение отменено',
           'author': 'Автор указан вручную', 'undo_author': 'Ручное указание автора отменено',
           'link': 'Связь случаев установлена', 'merge': 'Случаи объединены', 'undo': 'Решение по случаю отменено'}


@dataclass(frozen=True)
class Comparison:
    counts: tuple[int, ...]
    date_summary: str
    details: str
    report_details: str


def _latest_messages(connection, existing):
    author = ('(SELECT name FROM manual_author_events a WHERE a.message_id=m.id ORDER BY a.id DESC LIMIT 1)'
              if 'manual_author_events' in existing else 'NULL')
    number = ('(SELECT d.number FROM flight_decision_state s JOIN flight_decisions d ON d.id=s.active_id '
              'WHERE s.message_id=m.id)' if 'flight_decision_state' in existing else 'NULL')
    fields = ','.join('v.' + field for field in FIELDS)
    messages = {}
    for row in connection.execute(f"""
        SELECT {SCOPE},m.id,{fields},{author},{number}
        FROM messages m JOIN message_versions v ON v.message_id=m.id
        WHERE v.revision=(SELECT MAX(revision) FROM message_versions WHERE message_id=m.id)
    """):
        message = dict(zip((*FIELDS, 'manual_author', 'number'), row[5:], strict=True))
        message['forwarded_text'] = (
            _forwarded_text(connection, row[4], message['revision']) if message['text'] == '' else None
        )
        messages[tuple(row[:4])] = message
    return messages


def _events(connection, existing):
    result = Counter()
    if 'flight_decisions' in existing:
        for row in connection.execute(f"""
            SELECT {SCOPE},d.operation_key,d.recorded_at,
                   CASE WHEN d.kind='undo' THEN 'undo_' || target.kind ELSE d.kind END,
                   COALESCE(d.number,target.number),d.actor,d.reason
            FROM flight_decisions d JOIN messages m ON m.id=d.message_id
            LEFT JOIN flight_decisions target ON target.id=d.undo_of
        """):
            result[tuple(row)] += 1
    if 'manual_author_events' in existing:
        for row in connection.execute(f"""
            SELECT {SCOPE},a.recorded_at,a.name,LAG(a.name) OVER (PARTITION BY a.message_id ORDER BY a.id)
            FROM manual_author_events a JOIN messages m ON m.id=a.message_id
        """):
            *key, stamp, name, previous = row
            result[(*key, '', stamp, 'author' if name else 'undo_author', name or previous, None, None)] += 1
    if 'case_decisions' in existing:
        for operation, stamp, kind, actor, reason in connection.execute(
                'SELECT operation_key,recorded_at,kind,actor,reason FROM case_decisions'):
            result[(None, None, None, None, operation, stamp, kind, None, actor, reason)] += 1
    return result


def _clock(message, ui_offset, prefix='message_time'):
    version = SimpleNamespace(**{
        'message_time_' + suffix: message[prefix + '_' + suffix]
        for suffix in ('value', 'precision', 'zone')
    })
    version.message_time_zone = version.message_time_zone or ui_offset
    if version.message_time_precision == 'date' and version.message_time_value:
        # A date without time cannot be converted across zones.
        if version.message_time_zone == '+03:00':
            day = date.fromisoformat(version.message_time_value)
            return day, day.strftime('%d.%m.%Y') + ' (время неизвестно)'
    if version.message_time_zone and version.message_time_precision in ('minute', 'second'):
        day, _, _ = message_clock(version, '+03:00')
        if day:
            stamp = datetime.fromisoformat(version.message_time_value).replace(tzinfo=offset_value(version.message_time_zone))
            value = moscow_time(stamp.isoformat())
            return day, value[:-3] if version.message_time_precision == 'minute' else value
    return None, UNKNOWN


def _identity(key):
    return json.dumps(key, ensure_ascii=False)


def _value(value):
    return UNKNOWN if value is None else str(value)


def differences(current, copied, *, ui_offset=None):
    if current.execute('PRAGMA user_version').fetchone() != copied.execute('PRAGMA user_version').fetchone():
        return None
    current_tables, copy_tables = tables(current), tables(copied)
    left, right = _latest_messages(current, current_tables), _latest_messages(copied, copy_tables)
    before, after = _events(current, current_tables), _events(copied, copy_tables)
    dates = set()
    unknown_dates = False

    def describe(key, message, prefix=''):
        nonlocal unknown_dates
        day, sent = _clock(message, ui_offset)
        if day is None:
            unknown_dates = True
        else:
            dates.add(day)
        caption = message['forwarded_text']
        fragments = candidate_fragments(caption or message['text'] or '')
        number_origin = 'Номер из пересылки: ' if caption else 'Номер в тексте: '
        number = (f"Номер из ручного решения: {message['number']}" if message['number']
                  else number_origin + ', '.join(fragments) if fragments else 'Номер рейса: неизвестно')
        author = message['manual_author'] or message['author_name']
        return f"{prefix}{sent} | Автор: {_value(author)} | {number}", key

    def display_field(message, field):
        if field in ('message_time_value', 'source_edited_at_value'):
            value = _clock(message, ui_offset, field.removesuffix('_value'))[1]
            if value == UNKNOWN and message[field] is not None:
                return f'{UNKNOWN} по Москве (исходное значение: {message[field]})'
            return value
        if field.endswith('_detected_at'):
            return moscow_time(message[field])
        return _value(message[field])

    def event_lines(events, messages, opposite):
        nonlocal unknown_dates
        for event in sorted(events, key=lambda event: (event[5], _identity(event))):
            *key, operation, stamp, kind, value, actor, reason = event
            key = tuple(key)
            lines = [(f'{moscow_time(stamp)} | {ACTIONS[kind]}', None)]
            if key in messages:
                lines.append(describe(key, messages[key]))
                if key in opposite and any(messages[key][f'message_time_{suffix}'] !=
                                           opposite[key][f'message_time_{suffix}']
                                           for suffix in ('value', 'precision', 'zone')):
                    lines.append(describe(key, opposite[key], 'На другой стороне: '))
            else:
                unknown_dates = True
                lines.append(('', (operation,)))
            for label, field in (('Значение', value), ('Оператор', actor), ('Причина', reason)):
                if field is not None:
                    lines.append((f'{label}: {field}', None))
            for _ in range(events[event]):
                yield lines

    missing = [[describe(key, left[key])] for key in sorted(left.keys() - right.keys())]
    returned = [[describe(key, right[key])] for key in sorted(right.keys() - left.keys())]
    changed = []
    comparison_fields = dict(FIELDS, forwarded_text='Подпись пересылки')
    for key in sorted(left.keys() & right.keys()):
        old, new = left[key], right[key]
        fields = [field for field in comparison_fields if old[field] != new[field]]
        if not fields:
            continue
        changes = [(f'{comparison_fields[field]}:\n  Сейчас: {display_field(old, field)}\n  В копии: {display_field(new, field)}', None)
                   for field in fields]
        changed.append([describe(key, old, 'Сейчас: '), describe(key, new, 'В копии: '), *changes])
    current_events = list(event_lines(before - after, left, right))
    copied_events = list(event_lines(after - before, right, left))
    groups = (missing, returned, changed, current_events, copied_events)
    titles = ('После восстановления не будут отображаться', 'Появятся после восстановления', 'Данные карточки отличаются',
              'Ручные решения только в текущей БД', 'Ручные решения только в копии')
    date_summary = 'Даты отправки для повторного сбора: '
    if dates:
        first, last = min(dates), max(dates)
        date_summary += first.strftime('%d.%m.%Y')
        if first != last:
            date_summary += ' – ' + last.strftime('%d.%m.%Y')
    else:
        date_summary += 'неизвестны' if unknown_dates else 'различий нет'
    if unknown_dates and dates:
        date_summary += ' (часть дат неизвестна)'
    def render(include_ids):
        def render_row(row):
            lines = []
            for value, key in row:
                if include_ids and key is not None:
                    value = f'{value} | ID: {_identity(key)}' if value else f'ID решения: {key[0]}'
                if value:
                    lines.append(value)
            return '\n'.join(lines)

        sections = [
            f'{title} ({len(rows)})\n' + '\n\n'.join(map(render_row, rows))
            for title, rows in zip(titles, groups, strict=True) if rows
        ]
        return '\n\n'.join(sections) or 'Различий нет.'

    return Comparison(tuple(map(len, groups)), date_summary, render(False), render(True))

"""Synthetic saved corpus for offline MVP checks and a shareable demonstration."""
from datetime import UTC, datetime, timedelta
from max_logistics_collector.storage import (open_store, RunScope, MessageKey, MessageObservation,
    TextReading, AuthorReading, MessageTimeReading, AvailabilityReading, ReplyReading)
from max_logistics_collector.managed import bootstrap_store, managed_open
from max_logistics_collector.terminal_catalog import Terminal, CatalogSource

NOW = datetime(2026, 11, 12, 12, tzinfo=UTC)
SCOPE = RunScope('max', 'max_link', 'OFFLINE-DEMO')
CODES = ('GOJ', 'MOI', 'LED', 'ROV', 'VGD', 'A01', 'B99')
TEXTS = {
    'A': 'Сохранённое сообщение A: 0711GOJMOI1',
    'B': 'Другое сообщение того же рейса: 0711GOJMOI1',
    'OWN_REPLY': 'Ответ с собственным номером 0711GOJMOI2',
    'CAPTION': 'Подпись к вложению: 0711GOJMOI3',
    'REPEAT': '0711GOJMOI4\nНомер повторён: 0711GOJMOI4',
    'LOWER': '0311rovmoi1', 'YEAR': '031126LEDMOI1',
    'SPACE': '0511 Moivgd', 'SLASH': '2810MOILED/2',
    'UNKNOWN': '0711XYZMOI1', 'INVALID': '3211GOJMOI1',
    'FAR': '2810MOILED2', 'MULTI': '0711GOJMOI1 и 0711GOJMOI2',
    'NO_DATE': '0711GOJMOI3', 'UNAVAILABLE': '0711GOJMOI5',
    'QUOTE_ONLY': 'Принято, благодарю', 'NO_FLIGHT': 'Рейс задерживается',
    'EMPTY': None, 'DELETED': '0711GOJMOI6',
}


def key(value):
    return MessageKey('max', 'max_link', 'OFFLINE-DEMO', value)


def populate(path):
    with open_store(path, create=True):
        pass
    control = path.parent/(path.stem+'-control')
    sid = bootstrap_store(path, profile_dir=control).storage_id
    with managed_open(sid, profile_dir=control) as store:
        store.enable_reply_authors(path.parent/(path.stem+'-v1.sqlite3'))
        store.enable_terminal_catalog(path.parent/(path.stem+'-v2.sqlite3'))
        rows = tuple((i+2, Terminal(code, 'Терминал '+code, None, None, 'R', 'Демонстрационный регион')) for i, code in enumerate(CODES))
        plan = store.preview_terminal_import(CatalogSource('synthetic.xlsx', 'a'*64), rows)
        store.apply_terminal_import(plan, confirmation=plan.digest)
        store.enable_reply_relations(path.parent/(path.stem+'-v3.sqlite3'))
        run = store.start_run(SCOPE, 'browser')
        for value, text in TEXTS.items():
            timestamp = '2026-11-03T09:10' if value in ('LOWER', 'YEAR') else '2026-11-05T09:10' if value == 'SPACE' else '2026-10-28T09:10' if value == 'SLASH' else '2026-11-12T09:10' if value == 'FAR' else '2026-11-07T09:10'
            availability = AvailabilityReading('unavailable', 'test_unavailable') if value == 'UNAVAILABLE' else AvailabilityReading('deleted_confirmed', evidence='synthetic deletion') if value == 'DELETED' else AvailabilityReading('present')
            store.observe(run, value, MessageObservation(key(value), NOW, TextReading('complete', text) if text is not None else TextReading('absent'),
                AuthorReading('Автор '+value, 'message_header'), None if value == 'NO_DATE' else MessageTimeReading('Сохранённое время', timestamp, 'minute', '+03:00')))
            if availability.state != 'present':
                store.observe(run, value+'-availability', MessageObservation(key(value), NOW+timedelta(seconds=1), TextReading('absent'), availability=availability))
        # The quoted source has a flight, but QUOTE_ONLY's own text has none.
        for value in ('OWN_REPLY', 'QUOTE_ONLY'):
            store.observe_reply(run, 'reply-'+value, ReplyReading(key(value), NOW, 'confirmed', key('A')))
        store.finish_run(run, 'succeeded')
        # A reread is an observation, not an additional current message.
        run = store.start_run(SCOPE, 'browser')
        store.observe(run, 'reread-A', MessageObservation(key('A'), NOW, TextReading('complete', TEXTS['A'])))
        store.finish_run(run, 'succeeded')
        store.enable_cases(path.parent/(path.stem+'-v4.sqlite3'))
        store.link_case_messages([key('A'), key('B')], reason='Историческое тестовое решение', operation_key='fixture-case')
    return path

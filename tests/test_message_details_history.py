from types import SimpleNamespace

from max_logistics_collector.correction_dialog import display_message_datetime, history_text


def test_shared_history_preserves_decisions_and_formats_moscow_time():
    number = {'number': '0311MOIVGD1', 'source_revision': 2}
    common = dict(actor='operator', reason='reason', source_revision=2,
                  basis={'raw_fragments': ['0311 Moivgd1']})
    events = (
        dict(common, id=1, kind='apply', before=None, after=number, recorded_at='2026-11-03T22:02:33.236Z'),
        dict(common, id=2, kind='undo', undo_of=1, before=number, after=None, recorded_at='2026-11-03T23:03:00Z'),
    )
    author_events = ((1, 'First', '2026-11-03T21:01:59Z'),
                     (2, 'Second', '2026-11-03T22:30:00Z'),
                     (3, None, '2026-11-03T23:30:00Z'))
    entry = SimpleNamespace(fragments=('0311 Moivgd1',), correction=None, exclusion=None,
                            history=events, record=SimpleNamespace(manual_author_history=author_events))
    text = history_text(entry)
    labels = ['04.11.2026 00:01 - Автор указан', '04.11.2026 01:02 - Номер рейса исправлен',
              '04.11.2026 01:30 - Автор указан', '04.11.2026 02:03 - Исправление номера рейса отменено',
              '04.11.2026 02:30 - Указание автора отменено']
    assert [text.index(label) for label in labels] == sorted(text.index(label) for label in labels)
    assert 'Прежнее значение: First' in text and 'Прежнее значение: Second' in text
    assert 'Оператор: operator' in text and 'Причина: reason' in text
    assert 'Исходные кандидаты версии 2: 0311 Moivgd1' in text
    assert display_message_datetime('2026-11-03', '09:10') == '03.11.2026 09:10'

from types import SimpleNamespace

from max_logistics_collector.flight_corrections import CorrectionSession


def record(key, text, year):
    return SimpleNamespace(
        source_system='max', identity_namespace='max_link', chat_id='synthetic',
        source_message_id=key,
        current_version=SimpleNamespace(
            text=text, availability='present',
            message_time_value=f'{year}-11-13T12:00',
            message_time_precision='minute', message_time_zone='+03:00',
        ),
    )


def test_suggestions_only_reuse_the_same_route_and_full_date():
    messages = (
        record('one', '1311MOIVGD1', 2026),
        record('duplicate', '1311MOIVGD1', 2026),
        record('two', '1311MOIVGD2', 2026),
        record('last-year', '1311MOIVGD3', 2025),
        record('reverse-route', '1311VGDMOI4', 2026),
    )
    snapshot = SimpleNamespace(messages=messages, terminal_codes={'MOI', 'VGD'})
    session = SimpleNamespace(saved_snapshot=lambda: snapshot, ui_offset='+03:00')

    def suggestions(text):
        entry = SimpleNamespace(record=record('target', text, 2026), fragments=(text,))
        return CorrectionSession.number_suggestions(session, entry)

    found, incomplete = suggestions('1311 Moivgd')
    assert [number for number, _ in found] == ['1311MOIVGD1', '1311MOIVGD2']
    assert incomplete == ()
    formatted, incomplete = suggestions('1311 moivgd9')
    assert [number for number, _ in formatted] == ['1311MOIVGD9']
    assert suggestions('1211 Moivgd') == ((), ('1211MOIVGD',))

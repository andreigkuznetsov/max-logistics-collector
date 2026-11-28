"""Pure MVP admission checks; no database, MAX or old parser expectations."""
from datetime import date
from types import SimpleNamespace
import pytest
from max_logistics_collector.saved_flights import classify
from tests.offline_fixture import CODES


def record(text, *, day='2026-11-07T10:30', zone='+03:00', precision='minute', identifier='A', availability='present'):
    version = SimpleNamespace(text=text, message_time_value=day, message_time_zone=zone,
        message_time_precision=precision, availability=availability)
    return SimpleNamespace(source_system='max', identity_namespace='max_link', chat_id='TEST', source_message_id=identifier, current_version=version)


@pytest.mark.parametrize('text', ['0711GOJMOI1', 'Подпись: 0711GOJMOI01', '0711A01B991', '0711GOJMOI1, 0711GOJMOI1'])
def test_strict_own_original_and_repeated_occurrence(text):
    out = classify([record(text)], CODES)
    assert len(out.accepted) == 1 and not out.clarification and not out.not_included
    assert out.accepted[0].flight_date == date(2026, 11, 7)


@pytest.mark.parametrize('text', ['0311rovmoi1', '031126LEDMOI1', '0511 Moivgd', '2810MOILED/2',
    '0711GOJMOI1/2', '0711GOJMOI1 / 2', '0711GOJMOI1:2', '0711GOJMOI1.2', '0711GOJMOI1_2', '0711GOJ-MOI1', '0711ГОЙМОИ1', '0711GOJMOI', '0711GOJMOI1abc'])
def test_deviations_never_accepted_by_a_valid_prefix_or_proposal(text):
    out = classify([record(text)], CODES)
    assert not out.accepted and len(out.clarification) == 1 and 'format' in out.clarification[0].reasons
    assert out.clarification[0].record.current_version.text == text


@pytest.mark.parametrize('text', ['Рейс задерживается', 'Рейс 07.11', '', None, '2026 год', '0711 рейс'])
def test_no_candidate_is_not_a_review_record(text):
    out = classify([record(text)], CODES)
    assert out.not_included == 1 and not out.accepted and not out.clarification


def test_separate_full_keys_same_flight_and_multi_flight():
    rows = [record('0711GOJMOI1', identifier=v) for v in ('A', 'B')]
    out = classify(rows, CODES)
    assert len(out.accepted) == 2
    multi = classify([record('0711GOJMOI1 0711GOJMOI2')], CODES)
    assert not multi.accepted and len(multi.clarification) == 1
    assert multi.clarification[0].reasons == ('multiple_flights',)
    with pytest.raises(ValueError, match='duplicate_current_message_key'):
        classify([rows[0], rows[0]], CODES)


@pytest.mark.parametrize(('raw', 'day', 'reason'), [
    ('3211GOJMOI1', '2026-11-07T00:00', 'date_invalid'),
    ('2810GOJMOI1', '2026-11-08T00:00', 'date_window'),
    ('2902GOJMOI1', '2026-02-28T00:00', 'date_window'),
    ('0711XYZMOI1', '2026-11-07T00:00', 'unknown_terminal'),
])
def test_validation_failures_are_explained(raw, day, reason):
    out = classify([record(raw, day=day)], CODES)
    assert not out.accepted and reason in out.clarification[0].reasons


@pytest.mark.parametrize(('raw', 'day', 'expected'), [
    ('2810GOJMOI1', '2026-11-07T00:00', date(2026, 10, 28)),
    ('1711GOJMOI1', '2026-11-07T00:00', date(2026, 11, 17)),
    ('3112GOJMOI1', '2027-01-01T00:00', date(2026, 12, 31)),
    ('0101GOJMOI1', '2026-12-31T00:00', date(2027, 1, 1)),
    ('2902GOJMOI1', '2024-03-01T00:00', date(2024, 2, 29)),
])
def test_date_boundaries_and_year_choice(raw, day, expected):
    out = classify([record(raw, day=day)], CODES)
    assert out.accepted[0].flight_date == expected


def test_no_catalog_or_unknown_time_cannot_be_admitted():
    out = classify([record('0711GOJMOI1')], ())
    assert out.clarification[0].reasons == ('catalog_missing',)
    row = record('0711GOJMOI1', zone=None)
    assert classify([row], CODES).clarification[0].reasons == ('date_context',)
    assert len(classify([row], CODES, ui_offset='+03:00').accepted) == 1
    assert classify([record('0711GOJMOI1', day=None, precision='unknown')], CODES).clarification[0].reasons == ('date_context',)
    with pytest.raises(ValueError, match='invalid_ui_offset'):
        classify([], CODES, ui_offset='guess')


def test_unavailable_vs_confirmed_deleted_and_spelling_variants():
    out = classify([record('0711GOJMOI1', availability='unavailable')], CODES)
    assert out.clarification[0].reasons == ('source_unavailable',)
    assert classify([record('0711GOJMOI1', availability='deleted_confirmed')], CODES).not_included == 1
    out = classify([record('0711GOJMOI1 0711gojmoi1')], CODES)
    assert out.clarification[0].reasons == ('format',)


@pytest.mark.parametrize('text', [
    '0711GOJ MOI1', '0711 GOJ MOI1', '0711GOJ MOI 1',
    '0711GOJMOI 1', '0711A01 B991', '0711 A01 B99 1',
    '0711GOJMOI1/', '0711GOJMOI1 /',
])
def test_spaced_components_and_trailing_separator_are_complete_raw_evidence(text):
    out = classify([record(text)], CODES)
    assert not out.accepted and out.not_included == 0
    row, = out.clarification
    assert row.fragments == (text,) and row.reasons == ('format',)


@pytest.mark.parametrize('separator', [' ', '\n'])
def test_strict_plus_spaced_other_flight_cannot_be_accepted(separator):
    out = classify([record('0711GOJMOI1'+separator+'0811 GOJ MOI2')], CODES)
    assert not out.accepted and out.not_included == 0
    row, = out.clarification
    assert row.fragments == ('0711GOJMOI1', '0811 GOJ MOI2')
    assert set(row.reasons) == {'format', 'multiple_flights'}


def test_repeated_spaced_or_same_flight_spelling_stays_one_review_row():
    out = classify([record('0711GOJ MOI1 0711GOJ MOI1 0711GOJMOI1')], CODES)
    row, = out.clarification
    assert not out.accepted and row.reasons == ('format',)
    assert row.fragments == ('0711GOJ MOI1', '0711GOJMOI1')


@pytest.mark.parametrize('text', [
    '0711GOJ MOI1abc', '0711GOJ MOII1', '0711GOJJ MOI1',
    '0711GO MOI1', '0711GOJ MO1', '0711GO JMOI1',
    '0711A01 B991abc', '0711A011 B991', '0711A0 B991',
    '0711ГОЙ МОИ1abc', '0711GOJ\tMOI1abc',
    '0711GO J MOI1', '0711G O J M O I 1',
])
def test_spaced_typo_candidate_retains_complete_evidence(text):
    out = classify([record(text)], CODES)
    row, = out.clarification
    assert not out.accepted and out.not_included == 0
    assert row.fragments == (text,) and row.reasons == ('format',)


@pytest.mark.parametrize('text', [
    '0711GOJ MOI1abc 0711GOJMOI1',
    '0711GOJMOI1 0811GOJ MOI2abc',
    '0711GOJMOI1\n0811GOJJ MOI2',
    '0711GOJMOI1 0811A01 B992abc',
    '0711GOJMOI1 0811GO J MOI2',
])
def test_strict_and_spaced_typo_never_hide_second_candidate(text):
    out = classify([record(text)], CODES)
    row, = out.clarification
    assert not out.accepted and out.not_included == 0
    assert len(row.fragments) == 2
    assert set(row.reasons) == {'format', 'multiple_flights'}


@pytest.mark.parametrize('text', [
    '0711GOJMOI1 груз прибыл', '0711A01B991 Груз прибыл',
    '0711GOJMOI1 выгрузка завтра 0811GOJMOI1',
    '0711A01MOI1 2 паллеты', '0711GOJMOI1 123',
])
def test_complete_strict_token_does_not_consume_following_words_or_quantities(text):
    out = classify([record(text)], CODES)
    if text.endswith('0811GOJMOI1'):
        row, = out.clarification
        assert row.reasons == ('multiple_flights',)
        assert row.fragments == ('0711GOJMOI1', '0811GOJMOI1')
    else:
        row, = out.accepted
        assert row.fragments == (text.split()[0],)
    assert out.not_included == 0


SPACED_BODY_CASES = [
    raw[:position] + ' ' + raw[position:]
    for raw in ('0711GOJMOI1', '0711A01B991', '0711A01MOI12', '0711GOJB991')
    for position in range(4, 11)
]


@pytest.mark.parametrize('text', SPACED_BODY_CASES)
def test_each_single_space_position_in_aaa_a00_body_requires_review(text):
    out = classify([record(text)], CODES)
    row, = out.clarification
    assert not out.accepted and out.not_included == 0
    assert row.fragments == (text,) and row.reasons == ('format',)


@pytest.mark.parametrize('text', SPACED_BODY_CASES)
def test_each_spaced_aaa_a00_body_cannot_hide_a_second_flight(text):
    out = classify([record('0711GOJMOI9 ' + text)], CODES)
    row, = out.clarification
    assert not out.accepted and out.not_included == 0
    assert row.fragments == ('0711GOJMOI9', text)
    assert set(row.reasons) == {'format', 'multiple_flights'}


@pytest.mark.parametrize('text', [
    '0711A 0 1 B 9 9 1', '0711A0 1 B99 1', '0711GOJ A 0 1 1',
    '0711A 01B 991', '0711A0\t1B991',
    '0711A 0001B991', '0711A 0001B99',
])
def test_numeric_leading_continuations_and_multiple_parts_preserve_raw(text):
    out = classify([record(text)], CODES)
    row, = out.clarification
    assert not out.accepted and out.not_included == 0
    assert row.fragments == (text,) and row.reasons == ('format',)


@pytest.mark.parametrize('text,fragments,reasons', [
    ('0711GOJ 0811GOJMOI1', ('0811GOJMOI1',), ()),
    ('0711GOJ 0811 GOJ MOI1', ('0811 GOJ MOI1',), ('format',)),
    ('0711A 0001B991 0811GOJMOI1', ('0711A 0001B991', '0811GOJMOI1'),
     ('format', 'multiple_flights')),
    ('0711A 0001B99 0811GOJMOI1', ('0711A 0001B99', '0811GOJMOI1'),
     ('format', 'multiple_flights')),
    ('0711GOJ MOI1 0811A 01B992', ('0711GOJ MOI1', '0811A 01B992'),
     ('format', 'multiple_flights')),
])
def test_separated_continuation_never_swallows_the_next_date_prefix(text, fragments, reasons):
    out = classify([record(text)], CODES)
    row, = (*out.accepted, *out.clarification)
    assert out.not_included == 0
    assert row.fragments == fragments and row.reasons == reasons


@pytest.mark.parametrize('text,fragments,accepted', [
    ('0711GOJMOI1 - описание', ('0711GOJMOI1',), True),
    ('0711GOJMOI1- описание', ('0711GOJMOI1',), True),
    ('0711GOJMOI1 – описание', ('0711GOJMOI1',), True),
    ('0711GOJMOI1, описание', ('0711GOJMOI1',), True),
    ('(0711GOJMOI1)', ('0711GOJMOI1',), True),
    ('0711GOJMOI1\nописание', ('0711GOJMOI1',), True),
    ('0711GOJMOI1', ('0711GOJMOI1',), True),
    ('0711GOJMOI1 описание', ('0711GOJMOI1',), True),
    ('0711GOJMOI1/ Оператор И.И.', ('0711GOJMOI1',), True),
    ('0711GOJMOI1 / описание', ('0711GOJMOI1',), True),
    ('0711 Gojmoi описание', ('0711 Gojmoi',), False),
    ('0711GOJMOI обычное описание', ('0711GOJMOI',), False),
    ('0711GOJ MOI1 описание', ('0711GOJ MOI1',), False),
    ('0711GOJMOI1/2', ('0711GOJMOI1/2',), False),
    ('0711GOJMOI1/ 2', ('0711GOJMOI1/ 2',), False),
    ('0711GOJMOI1 / 2', ('0711GOJMOI1 / 2',), False),
    ('0711GOJMOI1 - 2', ('0711GOJMOI1 - 2',), False),
    ('0711GOJ-MOI1', ('0711GOJ-MOI1',), False),
    ('0711GOJ - MOI1', ('0711GOJ - MOI1',), False),
    ('0711GOJMOI1/abc', ('0711GOJMOI1/abc',), False),
    ('0711GOJMOI1-ABC2', ('0711GOJMOI1-ABC2',), False),
    ('0711GOJMOI1_2', ('0711GOJMOI1_2',), False),
    ('0711GOJMOI1abc описание', ('0711GOJMOI1abc',), False),
    ('0711GOJMOI1/ ABC2', ('0711GOJMOI1/ ABC2',), False),
    ('0711GOJMOI1/', ('0711GOJMOI1/',), False),
    ('0711GOJMOI1 /', ('0711GOJMOI1 /',), False),
    ('0711GOJMOI1 / LED', ('0711GOJMOI1 / LED',), False),
    ('0711GOJMOI1 - ABC', ('0711GOJMOI1 - ABC',), False),
    ('0711GOJMOI1/ МОИ', ('0711GOJMOI1/ МОИ',), False),
    ('0711GOJMOI1.2abc', ('0711GOJMOI1.2abc',), False),
    ('0711GOJMOI1:2abc', ('0711GOJMOI1:2abc',), False),
    ('0711GOJMOI1é', ('0711GOJMOI1é',), False),
])
def test_candidate_boundaries_keep_prose_out_and_malformed_evidence_in(text, fragments, accepted):
    out = classify([record(text)], CODES)
    row, = (*out.accepted, *out.clarification)
    assert row.fragments == fragments
    assert row.accepted is accepted and out.not_included == 0
    assert row.record.current_version.text == text


@pytest.mark.parametrize('separator', [' - ', ', ', ' / ', '/', '\n', ' ('])
def test_punctuation_between_distinct_flights_keeps_both_candidates(separator):
    out = classify([record('0711GOJMOI1'+separator+'0811GOJMOI2')], CODES)
    row, = out.clarification
    assert not out.accepted and out.not_included == 0
    assert row.fragments == ('0711GOJMOI1', '0811GOJMOI2')
    assert row.reasons == ('multiple_flights',)

@pytest.mark.parametrize(('text', 'raw', 'reason'), [
    ('Рейс MOIKRR1 24.11', 'MOIKRR1 24.11', 'flight_date_separate'),
    ('Качество загрузки MOILED4.', 'MOILED4', 'flight_date_missing'),
    ('MOIA011', 'MOIA011', 'flight_date_missing'),
    ('MOILED4 24.11.', 'MOILED4 24.11', 'flight_date_separate'),
    ('MOILED4 99.99', 'MOILED4 99.99', 'date_invalid'),
    ('MOILED4 24.11/2026', 'MOILED4', 'flight_date_missing'),
    ('MOILED4 24.11-2026', 'MOILED4', 'flight_date_missing'),
])
def test_known_route_without_prefixed_date_goes_to_manual_review(text, raw, reason):
    out = classify([record(text)], {*CODES, 'KRR', 'LED'})
    row, = out.clarification
    assert not out.accepted and not out.not_included
    assert row.fragments == (raw,)
    assert row.reasons == (reason,)
    assert row.flight_date is None and row.record.current_version.text == text


@pytest.mark.parametrize('text', ['Рейс 24.11', 'Заказ 2511', 'MOI1', 'XYZLED4',
                                  'Проверка _MOILED4', 'https://example.test/MOILED4',
                                  'https://example.test/?flight=MOILED4', 'MOILED4/5', 'MOILED4-ABC', 'MOILED4.abc'])
def test_no_undated_candidate_without_a_bounded_catalog_route(text):
    out = classify([record(text)], {*CODES, 'KRR', 'LED'})
    assert out.not_included == 1 and not out.clarification


@pytest.mark.parametrize(('fragment', 'reason'), [
    ('MOILED4', 'flight_date_missing'),
    ('MOIKRR1 24.11', 'flight_date_separate'),
])
def test_parenthesized_route_still_requires_clarification(fragment, reason):
    for prefix in ('', '0711GOJMOI1, '):
        result = classify([record(prefix + '(' + fragment + ')')], {*CODES, 'KRR', 'LED'})
        row, = result.clarification
        assert not result.accepted and not result.not_included
        assert fragment in row.fragments and reason in row.reasons
        if prefix:
            assert 'multiple_flights' in row.reasons


@pytest.mark.parametrize('suffix', ['?MOILED4&x=1', 'a;MOILED4', 'a,MOILED4', '(MOILED4)/next'])
def test_undated_route_inside_url_does_not_hide_independent_flight(suffix):
    text = '0711GOJMOI1 https://example.test/' + suffix
    result = classify([record(text)], {*CODES, 'LED'})
    row, = result.accepted
    assert not result.clarification
    assert row.fragments == ('0711GOJMOI1',)


def test_undated_route_rules_do_not_read_quote_and_do_not_duplicate_prefixed_token():
    quoted = record('Спасибо')
    quoted.reply = {'text': 'Рейс MOIKRR1 24.11'}
    codes = {*CODES, 'KRR'}
    assert classify([quoted], codes).not_included == 1
    out = classify([record('0711 MOIKRR1')], codes)
    row, = out.clarification
    assert row.fragments == ('0711 MOIKRR1',) and row.reasons == ('format',)
    from max_logistics_collector.saved_flights import candidate_fragments
    assert candidate_fragments('Рейс MOIKRR1 24.11') == ()


@pytest.mark.parametrize(('text','fragment','reason'), [
    ('24.11GOJMOI example', '24.11GOJMOI', 'flight_sequence_missing'),
    ('24.11GOJMOI1 example', '24.11GOJMOI1', 'format'),
    ('(24.11GOJMOI).', '24.11GOJMOI', 'flight_sequence_missing'),
    ('31.11GOJMOI example', '31.11GOJMOI', 'date_invalid'),
])
def test_catalog_dotted_attached_date_route_requires_review(text, fragment, reason):
    out=classify([record(text)], CODES)
    row,=out.clarification
    assert not out.accepted and not out.not_included
    assert row.fragments==(fragment,) and row.reasons==(reason,)
    assert row.flight_date is None and row.record.current_version.text==text
    from max_logistics_collector.saved_flights import candidate_fragments
    assert candidate_fragments(text)==()  # Keep text-only decision evidence unchanged.


@pytest.mark.parametrize('text', [
    '24.11 plain words', '24.11GOJXYZ', '24.11 GOJMOI', '24.11GOJMOIword',
    '24.11GOJMOI/2', '24.11GOJMOI.2', '24.11GOJMOI-2',
    'https://example.test/24.11GOJMOI', '124.11GOJMOI', '3.24.11GOJMOI',
])
def test_dotted_candidate_requires_exact_bounded_known_route(text):
    out=classify([record(text)], CODES)
    assert out.not_included==1 and not out.accepted and not out.clarification


@pytest.mark.parametrize('variant', [
    '0811\u00a0GOJMOI2', '0811\u202fGOJMOI', '0811GOJ.MOI2',
    '0811GOJ\u2013MOI2', '0811GOJ\u2014MOI',
])
def test_formatted_catalog_route_does_not_disappear_or_allow_other_flight(variant):
    one = classify([record(variant)], CODES)
    assert not one.accepted and not one.not_included
    assert one.clarification[0].fragments == (variant,)
    assert one.clarification[0].reasons == ('format',)
    both = classify([record('0711GOJMOI1 '+variant)], CODES)
    assert not both.accepted
    assert both.clarification[0].fragments == ('0711GOJMOI1', variant)
    assert 'multiple_flights' in both.clarification[0].reasons


@pytest.mark.parametrize(('tail', 'fragment'), [
    ('0811GOJ.MOI/2', '0811GOJ.MOI/2'),
    ('0811GOJ.MOI2/3', '0811GOJ.MOI2/3'),
    ('0811GOJ\u2014MOI2\u2014comment', '0811GOJ\u2014MOI2'),
    ('- 0811\u00a0GOJMOI2', '0811\u00a0GOJMOI2'),
])
def test_compound_separator_keeps_the_two_candidates_distinct(tail, fragment):
    out = classify([record('0711GOJMOI1 ' + tail)], CODES)
    assert not out.accepted
    row, = out.clarification
    assert row.fragments == ('0711GOJMOI1', fragment)
    assert 'multiple_flights' in row.reasons


@pytest.mark.parametrize('text', ['https://example.test/0811GOJ.MOI2', '0811BLA.DEF2', '0811GOJ.MOIword'])
def test_formatted_catalog_route_does_not_match_non_route_text(text):
    out = classify([record(text)], CODES)
    assert out.not_included == 1


def test_dotted_candidate_ignores_quote_text():
    quoted=record('No own flight')
    quoted.reply={'text':'24.11GOJMOI'}
    assert classify([quoted], CODES).not_included==1

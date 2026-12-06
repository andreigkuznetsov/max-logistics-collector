"""Read-only MVP projection of saved own text; no legacy normalized admission."""
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import re
from urllib.parse import quote

# Candidate boundaries are separate from strict admission. Keep raw spelling;
# stop at prose after the code body instead of greedily joining nearby words.
LETTERS = 'A-Za-zА-Яа-яЁё'
FRAGMENT = re.compile(r'(?<!\w)[0-9]{4,8}[ \t]*(?P<body>['+LETTERS+r']\w*)')
SPACED_PART = re.compile(r'[ \t]+(?P<word>\w+)')
SEPARATED_PART = re.compile(r'(?P<before>[ \t]*)(?P<separator>[/\\_-])(?P<after>[ \t]*)(?P<word>\w+)?')
NUMERIC_TAIL = re.compile(r'[.:][0-9]\w*')
CODE_WORD = re.compile(r'[A-Za-z]{1,3}')
BODY_SHAPE = re.compile(r'(?:[A-Za-z]{3}|[A-Za-z][0-9]{2}){2}[0-9]+', re.ASCII)
DATE_START = r'[0-9]{4,8}[ \t]*['+LETTERS+r']'
EVIDENCE_GAP = r'(?:[/\\_.:-]|[ \t](?![ \t]*'+DATE_START+r'))*'
NEXT_CANDIDATE = re.compile(r'[0-9]{4,8}[ \t]*(?=['+LETTERS+r'])'
                           + r'(?=(?:['+LETTERS+r'0-9]'+EVIDENCE_GAP+r'){5})')

TERMINAL_CODE = r'(?:[A-Z]{3}|[A-Z][0-9]{2})'
URL_TOKEN = re.compile(r'\b(?:https?://|www\.)[^\s<>"«»]+', re.IGNORECASE)
DOTTED_DATE_ROUTE = re.compile(
    r'(?<![\w./\\:-])(?P<day>[0-9]{2})\.(?P<month>[0-9]{2})'
    r'(?P<departure>'+TERMINAL_CODE+r')(?P<arrival>'+TERMINAL_CODE+r')'
    r'(?P<sequence>[0-9]*)(?![\w/\\]|[.:-]\w)')
ROUTE_WITHOUT_DATE = re.compile(
    r'(?<![^\s(\[«",;!?])(?P<departure>'+TERMINAL_CODE+r')(?P<arrival>'+TERMINAL_CODE+r')[0-9]+'
    r'(?![\w/\\]|[.:-]\w)(?:[ \t]+(?P<separate_date>[0-9]{2}\.[0-9]{2})(?![\w/\\]|[.:-][0-9]))?')


ROUTE_GAP = r'[ \t\u00a0\u202f]*(?:[.\u2013\u2014][ \t\u00a0\u202f]*)?'
FORMATTED_ROUTE = re.compile(
    r'(?<![\w./\\:-])[0-9]{4}'+ROUTE_GAP
    +r'(?P<departure>'+TERMINAL_CODE+r')'+ROUTE_GAP
    +r'(?P<arrival>'+TERMINAL_CODE+r')[0-9]*'
    +r'(?:[./\\:_\-\u2013\u2014][0-9]\w*)*(?!\w)')
UNUSUAL_SEPARATOR = re.compile(r'[.\u00a0\u202f\u2013\u2014]')


def _has_catalog_route(match, codes):
    return match is not None and all(match[name] in codes for name in ('departure', 'arrival'))


def candidate_fragments(text, terminal_codes=None):
    """Retain malformed number components without swallowing ordinary prose.

    BODY_SHAPE only ends lexical accumulation; it never admits or corrects raw.
    Whitespace plus an alphabetic word after / or - is prose punctuation.
    Numeric/attached continuations and a bare trailing separator stay evidence.
    With a catalog, also capture bounded two-terminal routes with a dotted or missing prefix.
    The text-only form is retained for persisted decision evidence.
    """
    formatted = {}
    if terminal_codes:
        urls = tuple(m.span() for m in URL_TOKEN.finditer(text))
        # This catalog-based extension is a projection rule. The text-only
        # parser still supplies the byte-for-byte evidence for saved decisions.
        for match in FORMATTED_ROUTE.finditer(text):
            start, end = match.span()
            if (UNUSUAL_SEPARATOR.search(match[0]) and _has_catalog_route(match, terminal_codes)
                    and not any(left <= start < right for left, right in urls)):
                formatted[start] = end

    fragments = list(formatted.items())
    cursor = 0
    while (match := FRAGMENT.search(text, cursor)) is not None:
        covered = next((end for start, end in formatted.items() if start <= match.start() < end), None)
        if covered is not None:
            cursor = covered
            continue
        end = match.end()
        while True:
            body = ''.join(c for c in text[match.start('body'):end] if c.isalnum())
            spaced = SPACED_PART.match(text, end)
            if spaced and spaced.start('word') not in formatted and not NEXT_CANDIDATE.match(text, spaced.start('word')):
                word = spaced['word']
                if len(body) < 6 or (not BODY_SHAPE.fullmatch(body) and word[0].isdigit()):
                    end = spaced.end()
                    continue
            separated = SEPARATED_PART.match(text, end)
            if separated:
                word = separated['word']
                if word and (separated.start('word') in formatted or NEXT_CANDIDATE.match(text, separated.start('word'))):
                    break
                code_word = word and (CODE_WORD.fullmatch(word) or (len(word) <= 3 and word.isupper()))
                prose = (word and word.isalpha() and not code_word
                         and separated['separator'] in '/\\-'
                         and (separated['before'] or separated['after']))
                if prose and len(body) >= 6:
                    break
                end = separated.end('word') if word else separated.end('separator')
                continue
            numeric = NUMERIC_TAIL.match(text, end)
            if numeric:
                end = numeric.end()
                continue
            break
        raw = text[match.start():end]
        if len(re.sub(r'[^'+LETTERS+r'0-9]', '', re.sub(r'^[0-9]+', '', raw))) >= 5:
            fragments.append((match.start(), end))
        cursor = end
    if terminal_codes:
        for pattern in (DOTTED_DATE_ROUTE, ROUTE_WITHOUT_DATE):
            for match in pattern.finditer(text):
                if (_has_catalog_route(match, terminal_codes)
                        and not any(match.start() < end and match.end() > start for start, end in fragments)
                        and not any(start <= match.start() < end for start, end in urls)):
                    fragments.append(match.span())
    return tuple(dict.fromkeys(text[start:end] for start, end in sorted(fragments)))

STRICT = re.compile(r'(?P<day>[0-9]{2})(?P<month>[0-9]{2})(?P<departure>[A-Z]{3}|[A-Z][0-9]{2})(?P<arrival>[A-Z]{3}|[A-Z][0-9]{2})(?P<sequence>[0-9]+)', re.ASCII)
REASONS = {
    'decision_stale': 'Исходная версия изменилась; исправление требует нового подтверждения',
    'decision_invalid': 'Сохранённое исправление больше не проходит проверку',
    'format': 'Отклонение от строгого формата; исправление ещё не подтверждено',
    'flight_sequence_missing': 'В номере отсутствует порядковый суффикс; укажите полный номер рейса',
    'flight_date_missing': 'В номере отсутствует дата рейса; укажите полный номер',
    'flight_date_separate': 'Дата указана отдельно от номера; подтвердите полный номер рейса',
    'multiple_flights': 'Несколько разных рейсов; требуется выбрать один',
    'catalog_missing': 'Справочник терминалов не загружен',
    'unknown_terminal': 'Код отправления или получения отсутствует в справочнике',
    'date_invalid': 'Некорректная календарная дата рейса',
    'date_window': 'Дата рейса не определяется в пределах ±10 дней от сообщения',
    'date_context': 'Не подтверждены дата сообщения или её часовой контекст',
    'source_unavailable': 'Сохранённая доступность сообщения не подтверждает его наличие',
}


def identity(record):
    return (record.source_system, record.identity_namespace, record.chat_id, record.source_message_id)


def source_link(key):
    return 'https://max.ru/c/' + quote(key[2], safe='') + '/' + quote(key[3], safe='')


def offset_value(value):
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(r'[+-](?:[01][0-9]|2[0-3]):[0-5][0-9]', value):
        raise ValueError('invalid_ui_offset')
    return timezone((1 if value[0] == '+' else -1) * timedelta(hours=int(value[1:3]), minutes=int(value[4:6])))


def message_clock(version, ui_offset=None):
    """A saved zone or an explicitly confirmed UI offset is required for admission."""
    offset = offset_value(ui_offset)
    value = version.message_time_value
    precision = version.message_time_precision
    patterns = {'date': r'[0-9]{4}-[0-9]{2}-[0-9]{2}',
                'minute': r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}',
                'second': r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}'}
    if precision not in patterns or not isinstance(value, str) or not re.fullmatch(patterns[precision], value):
        return None, '—', '—'
    try:
        local = datetime.fromisoformat(value)
        stored_offset = offset_value(version.message_time_zone)
        if stored_offset is not None:
            local = local.replace(tzinfo=stored_offset)
            if offset is not None:
                local = local.astimezone(offset)
        day = local.date()
        confirmed = stored_offset is not None or offset is not None
        return day if confirmed else None, day.isoformat(), local.strftime('%H:%M') if precision != 'date' else '—'
    except (ValueError, OverflowError):
        return None, '—', '—'


@dataclass(frozen=True)
class TerminalAtDate:
    code: str
    name: str | None
    country: str | None
    country_code: str | None
    region: str | None
    division: str | None
    confirmed: bool
    region_code: str | None = None
    region_country_ref: str | None = None
    region_basis: str | None = None
    region_country_name: str | None = None


@dataclass(frozen=True)
class SavedFlight:
    record: object
    fragments: tuple[str, ...]
    reasons: tuple[str, ...]
    flight_date: date | None
    message_date: str
    message_time: str
    correction: dict | None = None
    history: tuple = ()
    decision_note: str = ''
    exclusion: dict | None = None
    organization_note: str = ''
    organization_confirmed: bool = False
    route: tuple[TerminalAtDate, ...] = ()
    author_only_revisions: tuple[int, ...] = ()

    @property
    def key(self):
        return identity(self.record)

    @property
    def link(self):
        return source_link(self.key)

    @property
    def accepted(self):
        return not self.reasons and self.exclusion is None

    @property
    def reason_text(self):
        return '; '.join([*(REASONS[r] for r in self.reasons), *([self.decision_note] if self.decision_note else [])])

    @property
    def exclusion_reason(self):
        return next((event['reason'] for event in self.history
                     if self.exclusion and event['id']==self.exclusion['decision_id']), '')

    @property
    def number_source(self):
        return 'из пересылки' if self.fragments and forwarded_caption(self.record.current_version) else None

    @property
    def number_text(self):
        if self.accepted and self.correction:
            return self.correction['number']
        if self.exclusion and not self.reasons:
            previous = next((event['before'] for event in self.history
                             if event['id']==self.exclusion['decision_id']),None)
            if previous and previous.get('number') and (previous['source_revision']==self.record.current_version.revision or
                    previous['source_revision'] in self.author_only_revisions and
                    self.record.current_version.revision in self.author_only_revisions):
                # Preserve the displayed corrected number while excluded. The
                # active decision remains exclude; no second state is created.
                return previous['number']
        return '; '.join(self.fragments)


@dataclass(frozen=True)
class SavedFlights:
    accepted: tuple[SavedFlight, ...]
    clarification: tuple[SavedFlight, ...]
    not_included: int
    not_included_reasons: dict[str, int]
    excluded: tuple[SavedFlight, ...] = ()

    @property
    def reason_counts(self):
        # One entry per affected message/reason; groups can overlap.
        return dict(Counter(r for row in self.clarification for r in row.reasons))


def forwarded_caption(version):
    return getattr(version, 'forwarded_text', None) if version.text == '' else None


def flight_candidate_text(version):
    return forwarded_caption(version) or version.text or ''


def classify(records, terminal_codes=None, *, ui_offset=None):
    """One row per full key. Inputs must be current public Store records, not observations.

    Use the accepted own text or, for an empty card, confirmed forward evidence.
    Partial readings and quotes are outside this projection.
    """
    offset_value(ui_offset)
    codes = None if terminal_codes is None else frozenset(terminal_codes)
    if codes is not None and any(not re.fullmatch(r'[A-Z]{3}|[A-Z][0-9]{2}', c) for c in codes):
        raise ValueError('invalid_terminal_codes')
    accepted, clarification, skipped = [], [], Counter()
    seen = set()
    for record in records:
        key = identity(record)
        if key in seen:
            raise ValueError('duplicate_current_message_key')
        seen.add(key)
        version = record.current_version
        if version.availability == 'deleted_confirmed':
            skipped['deleted_confirmed'] += 1
            continue
        fragments = candidate_fragments(flight_candidate_text(version), codes)
        if not fragments:
            skipped['text_unavailable' if version.text is None else 'no_candidate'] += 1
            continue
        reasons = []
        matches = [STRICT.fullmatch(raw) for raw in fragments]
        for raw, match in zip(fragments, matches):
            if match is not None:
                continue
            dotted = DOTTED_DATE_ROUTE.fullmatch(raw)
            if codes and _has_catalog_route(dotted, codes):
                try:
                    date(2000, int(dotted['month']), int(dotted['day']))
                except ValueError:
                    reasons.append('date_invalid')
                else:
                    reasons.append('format' if dotted['sequence'] else 'flight_sequence_missing')
                continue
            undated = ROUTE_WITHOUT_DATE.fullmatch(raw)
            if not codes or not _has_catalog_route(undated, codes):
                reasons.append('format')
            elif undated['separate_date'] is None:
                reasons.append('flight_date_missing')
            else:
                day, month = map(int, undated['separate_date'].split('.'))
                try:
                    date(2000, month, day)
                except ValueError:
                    reasons.append('date_invalid')
                else:
                    reasons.append('flight_date_separate')
        # Comparison of spelling variants is not admission or a correction.
        distinct = {re.sub(r'[ \t/\\-]', '', raw).upper() for raw in fragments}
        if len(distinct) > 1:
            reasons.append('multiple_flights')
        context_date, date_text, time_text = message_clock(version, ui_offset)
        if context_date is None:
            reasons.append('date_context')
        if not codes:
            reasons.append('catalog_missing')
        dates = []
        for match in matches:
            if match is None:
                continue
            if codes and any(match[name] not in codes for name in ('departure', 'arrival')):
                reasons.append('unknown_terminal')
            day, month = int(match['day']), int(match['month'])
            valid = []
            for year in (2000, 2001):
                try:
                    valid.append(date(year, month, day))
                except ValueError:
                    pass
            if not valid:
                reasons.append('date_invalid')
                continue
            if context_date is not None:
                nearby = []
                for year in (context_date.year-1, context_date.year, context_date.year+1):
                    try:
                        candidate = date(year, month, day)
                        if abs((candidate-context_date).days) <= 10:
                            nearby.append(candidate)
                    except ValueError:
                        pass
                if len(nearby) != 1:
                    reasons.append('date_window')
                else:
                    dates.append(nearby[0])
        if version.availability != 'present':
            reasons.append('source_unavailable')
        row = SavedFlight(record, fragments, tuple(dict.fromkeys(reasons)),
                          dates[0] if len(distinct) == 1 and dates and all(matches) else None,
                          date_text, time_text)
        (accepted if row.accepted else clarification).append(row)
    return SavedFlights(tuple(accepted), tuple(clarification), sum(skipped.values()), dict(skipped))

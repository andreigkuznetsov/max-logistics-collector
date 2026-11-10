"""Conservative, derived flight candidates; never message/violation identity."""
from dataclasses import dataclass
from datetime import date
import re

# Lexical candidates also retain malformed routes for the review queue.
TOKEN = re.compile(r"(?<!\w)([0-9]{4,8})[ \t\r\n]*([A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё0-9]*)(?!\w)")
ROUTE = re.compile(r"(?P<from>[A-Za-z]{3}|[A-Za-z][0-9]{2})(?P<to>[A-Za-z]{3}|[A-Za-z][0-9]{2})(?P<sequence>[0-9]+)?", re.ASCII)
TERMINAL = re.compile(r"(?:[A-Z]{3}|[A-Z][0-9]{2})", re.ASCII)

REASONS = {
    'incomplete_number': 'Неполный номер: отсутствует номер рейса за день',
    'ambiguous_number': 'Неоднозначный или неподдерживаемый формат номера рейса',
    'invalid_date': 'Некорректная календарная дата рейса',
    'year_unconfirmed': 'Год рейса не указан и не подтверждён; предложение по контексту требует проверки',
    'explicit_year_conflict': 'Явный год не согласован с контекстом даты сообщения',
    'catalog_missing': 'Справочник пока не загружен',
    'unknown_terminal': 'Неизвестный код терминала в предоставленном справочнике',
    'no_flight_unlinked': 'Нет явного номера рейса; связь с другим сообщением не подтверждена',
    'text_unavailable': 'Исходный текст не сохранён; распознавание невозможно',
    'author_unknown': 'Автор не подтверждён в сохранённых данных',
}

@dataclass(frozen=True)
class FlightCandidate:
    raw: str
    start: int
    end: int
    normalized: str | None
    proposal: str | None
    flight_date: date | None
    proposed_date: date | None
    departure: str | None
    arrival: str | None
    sequence: str | None
    reference_status: str
    date_basis: str
    reasons: tuple[str, ...]


def _date(day, month, year):
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_candidates(text: str, message_date: date | None, terminal_codes=None):
    """Return each occurrence, including incomplete tokens; no guessed suffix/year.

    DDMM dates remain unconfirmed. A unique nearby date (within 31 days, using
    message year and adjacent years) is a separately labelled suggestion only.
    DDMMYY is accepted only if YY identifies message year or an adjacent year;
    this is deliberately not a universal two-digit-year pivot.
    """
    if terminal_codes is not None:
        terminal_codes = frozenset(terminal_codes)
        if any(not isinstance(c, str) or not TERMINAL.fullmatch(c) for c in terminal_codes):
            raise ValueError('invalid_terminal_reference')
    found = []
    for match in TOKEN.finditer(text):
        prefix, body = match.groups()
        route = ROUTE.fullmatch(body)
        reasons = []
        normalized = proposal = departure = arrival = sequence = None
        flight_date = proposed_date = None
        date_basis = 'Дата не определена'
        reference = 'Справочник пока не загружен' if terminal_codes is None else 'Не проверено: формат не разобран'
        calendar_ok = False
        if len(prefix) not in (4, 6) or route is None:
            reasons.append('ambiguous_number')
        else:
            departure, arrival, sequence = route['from'].upper(), route['to'].upper(), route['sequence']
            day, month = int(prefix[:2]), int(prefix[2:4])
            calendar_ok = any(_date(day, month, year) is not None for year in (2000, 2001))
            if not calendar_ok:
                reasons.append('invalid_date')
            elif len(prefix) == 6:
                years = [] if message_date is None else [y for y in range(message_date.year-1, message_date.year+2) if y % 100 == int(prefix[4:])]
                if len(years) != 1:
                    reasons.append('explicit_year_conflict')
                else:
                    flight_date = _date(day, month, years[0])
                    if flight_date is None:
                        reasons.append('invalid_date')
                    else:
                        date_basis = 'Год явно указан в номере; век проверен по году сообщения и соседним годам'
            else:
                reasons.append('year_unconfirmed')
                if message_date is not None:
                    nearby = [d for y in range(message_date.year-1, message_date.year+2)
                              if (d := _date(day, month, y)) is not None and abs((d-message_date).days) <= 31]
                    if len(nearby) == 1:
                        proposed_date = nearby[0]
                        date_basis = 'Только предложение: единственная дата в ±31 день от сообщения; не подтверждённая дата рейса'
            proposal = prefix[:4] + departure + arrival + (sequence or '')
            if sequence is None:
                reasons.append('incomplete_number')
            if calendar_ok and sequence is not None and 'invalid_date' not in reasons and 'explicit_year_conflict' not in reasons:
                normalized = proposal
            if terminal_codes is None:
                reasons.append('catalog_missing')
            else:
                missing = [c for c in (departure, arrival) if c not in terminal_codes]
                reference = 'Неизвестный код: ' + ', '.join(dict.fromkeys(missing)) if missing else 'Коды есть в предоставленном справочнике'
                if missing:
                    reasons.append('unknown_terminal')
        found.append(FlightCandidate(match.group(), match.start(), match.end(), normalized,
                     proposal, flight_date, proposed_date, departure, arrival, sequence,
                     reference, date_basis, tuple(reasons)))
    return tuple(found)

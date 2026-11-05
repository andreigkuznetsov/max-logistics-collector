"""Fail-closed experimental DOM adapter. Current authenticated MAX DOM is not assumed."""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
import json
from pathlib import Path
import re
import time
from urllib.parse import urlsplit
from uuid import uuid4

from .experiment import ExperimentError
from .storage import AuthorReading, MessageKey, MessageObservation, MessageTimeReading, TextReading


def validate_chat_url(value):
    parts = urlsplit(value)
    if (parts.scheme != 'https' or parts.hostname not in ('web.max.ru', 'max.ru')
            or parts.username or parts.password or parts.port not in (None, 443)):
        raise ExperimentError('unsupported_chat_url')
    return value


def parse_offset(value):
    if not re.fullmatch(r'[+-](?:0\d|1\d|2[0-3]):[0-5]\d', value):
        raise ExperimentError('invalid_ui_offset')
    minutes = int(value[1:3]) * 60 + int(value[4:])
    return timezone(timedelta(minutes=minutes if value[0] == '+' else -minutes))


@dataclass(frozen=True)
class DomContract:
    timeline: str
    message: str
    day: str
    text: str
    clock: str
    author: str | None
    link_pattern: str
    empty_text: str | None = None
    partial_text: str | None = None
    menu_button: str | None = None
    calendar_year: int | None = None
    max_scrolls: int = 50
    timeout_ms: int = 5000
    chat_title: str | None = None

    def __post_init__(self):
        for name in ('timeline', 'message', 'day', 'text', 'clock', 'link_pattern'):
            if not isinstance(getattr(self, name), str) or not getattr(self, name).strip():
                raise ExperimentError('invalid_dom_contract')
        for name in ('author', 'empty_text', 'partial_text', 'menu_button', 'chat_title'):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ExperimentError('invalid_dom_contract')
        pattern = re.compile(self.link_pattern)
        if not {'chat', 'message'} <= pattern.groupindex.keys():
            raise ExperimentError('link_groups_required')
        if (type(self.max_scrolls) is not int or not 1 <= self.max_scrolls <= 200
                or type(self.timeout_ms) is not int or not 100 <= self.timeout_ms <= 30000
                or self.calendar_year is not None and (
                    type(self.calendar_year) is not int or not 2000 <= self.calendar_year <= 2100)):
            raise ExperimentError('invalid_dom_limits')


def load_contract(path):
    value = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(value, dict) or type(value.get('format')) is not int or value.pop('format') != 1:
        raise ExperimentError('invalid_dom_format')
    return DomContract(**value)  # Unknown/missing fields fail rather than being ignored.


def message_key(link, pattern, scope):
    validate_chat_url(link)
    match = re.fullmatch(pattern, link)
    if not match or match['chat'] != scope.chat_id or not match['message']:
        raise ExperimentError('link_identity_mismatch')
    return MessageKey(scope.source_system, scope.identity_namespace, match['chat'], match['message'])


MONTHS = dict(zip(('января', 'февраля', 'марта', 'апреля', 'мая', 'июня',
                  'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря'), range(1, 13)))


def parse_day(raw, now, year=None):
    label = raw.strip().lower()
    if label in ('сегодня', 'вчера'):
        return now.date() - timedelta(days=label == 'вчера')
    for pattern in ('%Y-%m-%d', '%d.%m.%Y'):
        try:
            return datetime.strptime(label, pattern).date()
        except ValueError:
            pass
    match = re.fullmatch(r'(\d{1,2}) ([а-я]+)(?: (\d{4}))?', label)
    if match and match[2] in MONTHS and (match[3] or year is not None):
        return date(int(match[3] or year), MONTHS[match[2]], int(match[1]))
    raise ExperimentError('unconfirmed_day_context')


def time_reading(day, raw):
    # Only the configured, unique clock element is input, never message/quote text.
    # MAX's observed edit label shares that element; it provides no edit timestamp.
    match = re.fullmatch(r'([01]?[0-9]|2[0-3]):([0-5][0-9])(?: ред\.)?', raw.strip())
    if not match:
        raise ExperimentError('unconfirmed_message_time')
    hour, minute = map(int, match.groups())
    value = datetime.combine(day, datetime.min.time()).replace(hour=hour, minute=minute)
    return MessageTimeReading(raw, value.isoformat(timespec='minutes'), 'minute', None), value


def fresh_link(page, click_copy, parse, timeout_ms):
    """Overwrite with a nonce BEFORE opening Copy. Never read the old clipboard."""
    nonce = 'e1-no-link-' + str(uuid4())
    page.evaluate('(value) => navigator.clipboard.writeText(value)', nonce)
    click_copy()
    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        value = page.evaluate('() => navigator.clipboard.readText()')
        if value != nonce:
            return parse(value)  # Invalid or wrong-chat values fail; never logged.
        page.wait_for_timeout(25)
    raise ExperimentError('no_fresh_link')


@contextmanager
def browser_session(profile, chat_url):
    # Lazy dependency; importing the informational CLI never imports Playwright.
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            str(profile), headless=False, accept_downloads=False,
            permissions=['clipboard-read', 'clipboard-write'],
        )
        try:
            page = context.new_page()
            page.set_default_timeout(5000)
            page.goto(validate_chat_url(chat_url), wait_until='domcontentloaded', timeout=30000)
            yield page
        except BaseException as original:
            try:
                context.close()
            except BaseException as cleanup:
                raise BaseExceptionGroup('Browser body and close failed', [original, cleanup]) from None
            raise
        else:
            context.close()


class BrowserAdapter:
    def __init__(self, page, contract, scope, period, offset, *, clock=None, expected_title=None):
        self.page, self.contract, self.scope, self.period = page, contract, scope, period
        self.offset = offset
        self.clock = clock or (lambda: datetime.now(UTC))
        self.keys = set()
        self.expected_title = expected_title

    def preflight(self):
        timeline = self._timeline()
        if self.expected_title is not None:
            if not self.contract.chat_title:
                raise ExperimentError('chat_title_contract_required')
            title = self.page.locator(self.contract.chat_title)
            if title.count() != 1 or title.inner_text() != self.expected_title:
                raise ExperimentError('selected_chat_title_mismatch')
        # A freshly copied message link must confirm the FULL chat ID too.
        messages = timeline.locator(self.contract.message)
        if not messages.count():
            raise ExperimentError('no_message_for_chat_confirmation')
        node = messages.first.element_handle()
        try:
            self._copy_key(node)
        finally:
            node.dispose()

    def _timeline(self):
        validate_chat_url(self.page.url)
        value = self.page.locator(self.contract.timeline)
        if value.count() != 1:
            raise ExperimentError('timeline_not_unique_or_not_logged_in')
        return value

    def _fields(self, node):
        def text(selector, optional=False):
            if selector is None:
                return None
            values = node.query_selector_all(selector)
            try:
                if len(values) != 1:
                    if optional and not values:
                        return None
                    raise ExperimentError('dom_field_not_unique')
                return values[0].inner_text()  # No strip/collapse of stored message text.
            finally:
                for value in values:
                    value.dispose()
        c = self.contract
        def present(selector):
            handle = node.query_selector(selector) if selector else None
            if handle:
                handle.dispose()
                return True
            return False
        partial, empty = present(c.partial_text), present(c.empty_text)
        content = text(c.text, optional=True)
        if empty and (partial or content not in (None, '')):
            raise ExperimentError('contradictory_text_evidence')
        if content is None:
            reading = TextReading('complete', '') if empty else TextReading('absent')
        elif partial:
            reading = TextReading('partial', content)
        elif content == '' and not empty:
            raise ExperimentError('empty_text_not_confirmed')
        else:
            reading = TextReading('complete', content)
        author = text(c.author, optional=True)
        return reading, author, text(c.clock)

    def _copy_key(self, node):
        def copy():
            if self.contract.menu_button:
                node.hover(timeout=self.contract.timeout_ms)
                visible = node.wait_for_selector(self.contract.menu_button, state='visible',
                                                 timeout=self.contract.timeout_ms)
                visible.dispose()
                buttons = node.query_selector_all(self.contract.menu_button)
                if len(buttons) != 1:
                    raise ExperimentError('menu_trigger_not_unique')
                try:
                    buttons[0].click(timeout=self.contract.timeout_ms)
                finally:
                    for button in buttons:
                        button.dispose()
            else:
                node.click(button='right')
            item = self.page.get_by_text('Скопировать ссылку на сообщение', exact=True)
            item.wait_for(state='visible', timeout=self.contract.timeout_ms)
            if item.count() != 1:
                raise ExperimentError('copy_action_not_unique')
            item.click()
        return fresh_link(self.page, copy,
                          lambda link: message_key(link, self.contract.link_pattern, self.scope),
                          self.contract.timeout_ms)

    def _day_for(self, node):
        raw = node.evaluate('''(node, c) => {
            const root = document.querySelector(c.timeline);
            if (!node.isConnected || !root?.contains(node)) return null;
            let day = null;
            for (const item of root.querySelectorAll(c.day + ', ' + c.message)) {
                if (item === node) return day;
                if (item.matches(c.day)) day = item.innerText;
            }
            return null;
        }''', {'timeline': self.contract.timeline, 'day': self.contract.day,
              'message': self.contract.message})
        if raw is None:
            raise ExperimentError('message_day_context_changed')
        return parse_day(raw, self.clock().astimezone(self.offset), self.contract.calendar_year)

    def _seek_newest(self, timeline):
        from playwright.sync_api import TimeoutError as BrowserTimeout
        for _ in range(self.contract.max_scrolls):
            before = timeline.inner_text()
            timeline.evaluate('(node) => { node.scrollTop = node.scrollHeight; }')
            try:
                self.page.wait_for_function(
                    '([selector, before]) => document.querySelector(selector)?.innerText !== before',
                    arg=[self.contract.timeline, before], timeout=self.contract.timeout_ms)
            except BrowserTimeout:
                break  # Quiet DOM is not proof of reaching the true newest message.

    def read_pass(self, number):
        from playwright.sync_api import TimeoutError as BrowserTimeout
        c = self.contract
        self.page.set_default_timeout(c.timeout_ms)
        timeline = self._timeline()
        # A supplied message link is only a chat selector, never the period anchor.
        self._seek_newest(timeline)
        seen = {}
        for step in range(c.max_scrolls):
            batch_text = timeline.inner_text()
            day = None  # Never inherit a day across recycled DOM batches.
            oldest = None
            root = timeline.element_handle()
            try:
                nodes = root.query_selector_all(f'{c.day}, {c.message}')
            finally:
                root.dispose()
            if not nodes:
                raise ExperimentError('empty_timeline_or_dom_changed')
            try:
                for node in nodes:
                    if node.evaluate('(node, selector) => node.matches(selector)', c.day):
                        day = parse_day(node.inner_text(), self.clock().astimezone(self.offset), c.calendar_year)
                        oldest = day if oldest is None else min(oldest, day)
                        continue
                    if day is None:
                        raise ExperimentError('day_separator_required')
                    fields = self._fields(node)
                    reading, local = time_reading(day, fields[2])
                    instant = local.replace(tzinfo=self.offset).astimezone(UTC)
                    # The UI offset is user-confirmed filtering context, not invented
                    # source-zone metadata (the saved reading.zone remains None).
                    if not self.period.requested_from <= instant < self.period.requested_to:
                        continue
                    if self._day_for(node) != day:
                        raise ExperimentError('message_day_context_changed')
                    key = self._copy_key(node)
                    if self._fields(node) != fields or self._day_for(node) != day:
                        raise ExperimentError('message_changed_during_link_copy')
                    observation = MessageObservation(key, self.clock(), fields[0],
                        AuthorReading(fields[1], 'message_header') if fields[1] else None, reading)
                    if key in seen:
                        if seen[key] != observation.payload():
                            raise ExperimentError('message_changed_inside_pass')
                        continue
                    seen[key] = observation.payload()
                    self.keys.add(key)
                    yield observation
            finally:
                for node in nodes:
                    node.dispose()
            if oldest is not None and oldest < self.period.requested_from.astimezone(self.offset).date():
                break
            if timeline.inner_text() != batch_text:
                # Copy/menu auto-scroll may already have loaded another batch.
                # Rescan it rather than wait for a second scroll event at scrollTop=0.
                continue
            # Bounded scroll/loading wait; a timeout is not proof of history end.
            before = timeline.inner_text()
            timeline.evaluate('(node) => { node.scrollTop = 0; }')
            try:
                self.page.wait_for_function(
                    '([selector, before]) => document.querySelector(selector)?.innerText !== before',
                    arg=[c.timeline, before], timeout=c.timeout_ms)
            except BrowserTimeout:
                break
        # No amount of scrolling here is evidence of complete coverage.

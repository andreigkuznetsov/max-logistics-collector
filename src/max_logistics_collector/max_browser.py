"""Fail-closed experimental DOM adapter. Current authenticated MAX DOM is not assumed."""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sys
import time
from urllib.parse import urlsplit
from uuid import uuid4

from .experiment import ExperimentError
from .storage import AuthorReading, MessageKey, MessageObservation, MessageTimeReading, TextReading
from .message_text import read_message_text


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
class WindowValidated:
    """Opt-in stream boundary after all window handles passed atomic validation."""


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
    context_target: str | None = None
    context_media: str | None = None

    def __post_init__(self):
        for name in ('timeline', 'message', 'day', 'text', 'clock', 'link_pattern'):
            if not isinstance(getattr(self, name), str) or not getattr(self, name).strip():
                raise ExperimentError('invalid_dom_contract')
        for name in ('author', 'empty_text', 'partial_text', 'menu_button', 'chat_title', 'context_target', 'context_media'):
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


TIME_VALUE_PATTERN = r'([01]?[0-9]|2[0-3]):([0-5][0-9])'
# Two observed layouts of the SAME own-clock field; no arbitrary whitespace
# folding, timestamp search, duplicate edit labels or source-edit inference.
TIME_PATTERN = rf'(?:{TIME_VALUE_PATTERN}(?: ред\.)?|ред\.\n{TIME_VALUE_PATTERN})'


def time_reading(day, raw):
    # Only the configured, unique clock element is input, never message/quote text.
    # MAX's observed edit label shares that element; it provides no edit timestamp.
    match = re.fullmatch(TIME_PATTERN, raw.strip())
    if not match:
        raise ExperimentError('unconfirmed_message_time')
    hour, minute = map(int,(group for group in match.groups() if group is not None))
    value = datetime.combine(day, datetime.min.time()).replace(hour=hour, minute=minute)
    return MessageTimeReading(raw, value.isoformat(timespec='minutes'), 'minute', None), value


def fresh_link(page, click_copy, parse, timeout_ms, *, deadline=None, runner=None):
    """Nonce before opening Copy; one deadline includes menu and clipboard waits."""
    deadline = deadline if deadline is not None else time.monotonic() + timeout_ms / 1000

    def budget():
        value=(deadline-time.monotonic())*1000
        if runner is not None:
            from .ui_recovery import limit_ms
            value=limit_ms(value)
        return max(1,int(value))

    nonce = 'e1-no-link-' + str(uuid4())
    def seed():
        return page.evaluate(f"""value => Promise.race([
            navigator.clipboard.writeText(value).then(() => true),
            new Promise(resolve => setTimeout(() => resolve(false), {budget()}))
        ])""",nonce)
    if runner is not None:
        from .ui_recovery import UIFieldUnavailable
        seeded=False;seed_started=False
        def read_clipboard():
            value=page.evaluate(f"""() => Promise.race([
                navigator.clipboard.readText(),
                new Promise(resolve => setTimeout(() => resolve(null), {budget()}))
            ])""")
            if value is None:raise UIFieldUnavailable('clipboard_read_unconfirmed')
            return value
        def probe(wait_ms=0):
            if not seeded:return None
            end=min(deadline,time.monotonic()+wait_ms/1000)
            while True:
                value=read_clipboard()
                if value!=nonce:return parse(value)
                if time.monotonic()>=end:return None
                page.wait_for_timeout(min(25,max(1,(end-time.monotonic())*1000)))
        def perform():
            nonlocal seeded,seed_started
            if not seeded:
                if not seed_started:
                    seed_started=True;seeded=seed() is True
                else:seeded=read_clipboard()==nonce
                if not seeded:raise UIFieldUnavailable('clipboard_seed_unconfirmed')
            click_copy()
        return runner(perform,probe)
    written=seed()
    if written is False or time.monotonic()>=deadline:
        raise ExperimentError('clipboard_deadline_exceeded')
    click_copy()
    while time.monotonic() < deadline:
        value = page.evaluate(f'''() => Promise.race([
            navigator.clipboard.readText(),
            new Promise(resolve => setTimeout(() => resolve(null), {budget()}))
        ])''')
        if value is None or time.monotonic() >= deadline:
            break
        if value != nonce:
            return parse(value)  # Invalid or wrong-chat values fail; never logged.
        page.wait_for_timeout(min(25, budget()))
    raise ExperimentError('no_fresh_link')


@contextmanager
def browser_session(profile, chat_url, *, deadline=None, headless=False):
    # Lazy dependency; importing the informational CLI never imports Playwright.
    from playwright.sync_api import sync_playwright
    def budget():
        if deadline is None:
            return 30000
        remaining = int((deadline - time.monotonic()) * 1000)
        if remaining <= 0:
            raise ExperimentError('browser_deadline')
        return min(30000, remaining)
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            str(profile), headless=headless, accept_downloads=False,
            permissions=['clipboard-read', 'clipboard-write'],
            timeout=budget(),
        )
        try:
            page = context.new_page()
            page.set_default_timeout(5000)
            page.goto(validate_chat_url(chat_url), wait_until='domcontentloaded', timeout=budget())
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
    def __init__(self, page, contract, scope, period, offset, *, clock=None, expected_title=None,
                 deadline=None, scroll_limit=None, diagnostics=None, require_period_guide=False, ui_zone=None,
                 author_contract=None, quiet_limit=1, transition_wait_ms=None, window_observer=None, link_handler=None, recovery_enabled=False):
        if type(quiet_limit) is not int or not 1<=quiet_limit<=3:raise ExperimentError('invalid_quiet_limit')
        if transition_wait_ms is not None and (type(transition_wait_ms) is not int or not 100<=transition_wait_ms<=30000):raise ExperimentError('invalid_transition_wait')
        self.page, self.contract, self.scope, self.period = page, contract, scope, period
        self.offset = offset
        self.clock = clock or (lambda: datetime.now(UTC))
        self.keys = set()
        self.expected_title = expected_title
        self.deadline, self.scroll_limit, self.diagnostics = deadline, scroll_limit, diagnostics
        self.scrolls = 0
        self.pass_stops = {}
        self.require_period_guide = require_period_guide
        self.ui_zone=ui_zone  # Explicit informational context, never inferred from offset.
        self.author_contract=author_contract
        self.author_profile_opens=0;self.author_copy_count=0
        self.author_outcomes={}
        self.recovery_enabled=recovery_enabled
        self.link_handler=link_handler
        self.quiet_limit=quiet_limit;self.transition_wait_ms=transition_wait_ms;self.window_observer=window_observer

    def _transition_budget(self):
        if self.transition_wait_ms is None:return self._budget()
        remaining=(self.deadline-time.monotonic())*1000 if self.deadline is not None else self.transition_wait_ms
        if remaining<=0:raise ExperimentError('collection_deadline')
        return min(self.transition_wait_ms,remaining)

    def _budget(self):
        value = self.contract.timeout_ms
        if self.deadline is not None:
            value = min(value, (self.deadline-time.monotonic())*1000)
        if value <= 0:
            raise ExperimentError('collection_deadline')
        if self.recovery_enabled:
            from .ui_recovery import limit_ms
            value=limit_ms(value)
        self.page.set_default_timeout(value)
        return value

    def _event(self, stage, **details):
        if self.diagnostics is not None:
            self.diagnostics.event(stage, **details)

    def _scroll(self, timeline, *, newest=False):
        self._budget()
        if self.scroll_limit is not None and self.scrolls >= self.scroll_limit:
            raise ExperimentError('collection_scroll_limit')
        self.scrolls += 1
        self._event('history_scroll', number=self.scrolls, newest=newest)
        timeline.evaluate('(node, newest) => { node.scrollTop = newest ? node.scrollHeight : 0; }', newest)

    def preflight(self, *, selected_node=None):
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
        node = selected_node if selected_node is not None else messages.first.element_handle()
        try:
            self._copy_key(node)
        finally:
            if selected_node is None:
                node.dispose()

    def _timeline(self):
        validate_chat_url(self.page.url)
        value = self.page.locator(self.contract.timeline)
        count=value.count()
        if count != 1:
            error=ExperimentError('timeline_not_unique_or_not_logged_in')
            error.history_selector=self.contract.timeline
            error.history_count=count
            error.add_note(f'history_selector={self.contract.timeline}; match_count_at_failure={count}')
            self._capture_history('timeline_guard_failure',error=error,count_at_failure=count)
            raise error
        return value

    def _capture_history(self,stage,*,error=None,count_at_failure=None):
        if self.diagnostics is None:return
        try:
            self.diagnostics.history_selector=self.contract.timeline
            return self.diagnostics.history_state(stage,self.page,self.contract.timeline,
                                                   count_at_failure=count_at_failure)
        except BaseException as diagnostic_error:
            if error is None and not isinstance(diagnostic_error,Exception):raise
            if error is not None:
                error.add_note('history_diagnostics_failed: '+type(diagnostic_error).__name__+': '+str(diagnostic_error))
            else:
                try:self._event('history_diagnostics_failed',diagnostic_stage=stage,error_type=type(diagnostic_error).__name__)
                except BaseException:pass

    def _clock_failure(self,node,error,*,stage,raw,count,day=None,day_raw=None,rule):
        if self.diagnostics is None:return
        try:
            from .diagnostic_trace import failure_scope
            with failure_scope(self.diagnostics,error):
                self.diagnostics.clock_failure(stage=stage,selector=self.contract.clock,raw=raw,count=count,
                    context={'day':day.isoformat() if day else None,'day_raw':day_raw,
                             'ui_offset':str(self.offset),'ui_zone':self.ui_zone},rule=rule,node=node)
        except BaseException as diagnostic_error:
            # Preserve the parser/source exception even if the disk or DOM fails.
            error.add_note('private_clock_diagnostics_failed: '+type(diagnostic_error).__name__)

    def _message_time(self,node,day,raw,day_raw=None):
        try:return time_reading(day,raw)
        except ExperimentError as error:
            self._clock_failure(node,error,stage='message_time_parse',raw=raw,count=1,
                day=day,day_raw=day_raw,rule={'name':'clock_fullmatch','pattern':TIME_PATTERN,
                                           'transform':'str.strip only'})
            raise

    def _clock_text(self,node,day=None,day_raw=None):
        values=node.query_selector_all(self.contract.clock)
        try:
            if len(values)!=1:
                error=ExperimentError('dom_field_not_unique')
                self._clock_failure(node,error,stage='clock_field_selection',raw=None,count=len(values),
                    day=day,day_raw=day_raw,rule={'name':'clock_match_count_equals_one'})
                raise error
            try:return values[0].inner_text()
            except BaseException as error:
                self._clock_failure(node,error,stage='clock_field_read',raw=None,count=1,
                    day=day,day_raw=day_raw,rule={'name':'clock_inner_text_read_succeeded'})
                raise
        finally:
            for value in values:value.dispose()

    def inspect_time_window(self):
        """One currently loaded window; no scrolling, copying, Store or replay.

        Caller confirms chat via existing preflight and supplies a short deadline.
        Each fresh DOM batch is pinned once; never recover a lost target by ordinal.
        No failure means not_reproduced, never that the historical card was checked.
        """
        self._budget()
        if self.diagnostics is None:
            raise ExperimentError('clock_probe_private_diagnostics_required')
        if self.deadline is None or self.deadline-time.monotonic()>30:
            raise ExperimentError('clock_probe_short_deadline_required')
        root=self._timeline().element_handle()
        try:nodes=root.query_selector_all(f'{self.contract.day}, {self.contract.message}')
        finally:root.dispose()
        day=None;day_raw=None;checked=0
        try:
            if len(nodes)>200:raise ExperimentError('probe_card_limit')
            for node in nodes:
                self._budget()
                if not node.evaluate('n=>n.isConnected'):raise ExperimentError('message_target_lost')
                if node.evaluate('(n,s)=>n.matches(s)',self.contract.day):
                    day_raw=node.inner_text()
                    day=parse_day(day_raw,self.clock().astimezone(self.offset),self.contract.calendar_year)
                    continue
                if day is None:raise ExperimentError('day_separator_required')
                if checked>=100:raise ExperimentError('probe_card_limit')
                raw=self._clock_text(node,day,day_raw)
                if not node.evaluate('n=>n.isConnected'):raise ExperimentError('message_target_lost')
                self._message_time(node,day,raw,day_raw)
                checked+=1
            return {'stop':'not_reproduced','checked_clocks':checked,'coverage':'unknown',
                    'historical_target_identity':'unknown','explicit_scrolls':0}
        finally:
            for node in nodes:node.dispose()

    def _fields(self, node, *, day=None, day_raw=None):
        def text(selector, optional=False, message=False):
            if selector is None:
                return None
            values = node.query_selector_all(selector)
            try:
                if len(values) != 1:
                    if optional and not values:
                        return None
                    raise ExperimentError('dom_field_not_unique')
                return read_message_text(values[0]) if message else values[0].inner_text()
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
        content = text(c.text, optional=True, message=True)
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
        try:return reading, author, self._clock_text(node,day,day_raw)
        except BaseException as error:
            error.available_fields=(reading,author,None);raise


    def _read_card_recovering(self,node,day,day_raw):
        from .ui_recovery import run_ui,UIFieldUnavailable,UITargetLost,UIExhausted
        from .history_reply_probe import require_authenticated
        from .reply_author import ReplyAuthorResolver
        from playwright.sync_api import Error as BrowserError
        result={};partial={}
        def action():
            require_authenticated(self.page)
            try:
                fields=self._fields(node,day=day,day_raw=day_raw);partial['fields']=fields
                reading,local=self._message_time(node,day,fields[2],day_raw)
                if not node.evaluate('n=>n.isConnected'):raise UITargetLost('card_read_target',0)
                result['value']=(fields,reading,local)
            except Exception as error:
                if isinstance(error,BrowserError) or (type(error) is ExperimentError and str(error) in
                    ('dom_field_not_unique','unconfirmed_message_time','empty_text_not_confirmed')):
                    if hasattr(error,'available_fields'):partial['fields']=error.available_fields
                    raise UIFieldUnavailable(str(error)) from error
                raise
        try:
            return run_ui(self,'read_card',action,lambda wait:result.get('value'),
                lambda error:(require_authenticated(self.page),ReplyAuthorResolver(self).safe()))
        except UIExhausted as error:
            error.available_fields=partial.get('fields');raise

    def _copy_key(self, node):
        if self.author_contract is not None:
            if self.author_copy_count>=1200:raise ExperimentError('author_lookup_copy_limit')
            self.author_copy_count+=1
        from playwright.sync_api import Error as BrowserError, TimeoutError as BrowserTimeout

        # Bind to this exact card, not its current ordinal or a text fingerprint.
        # The local marker survives controls rerenders, but a lost card is unsafe
        # to recover without a source identity and must fail closed.
        token = str(uuid4())
        deadline = time.monotonic() + self._budget() / 1000
        stage = 'target_binding'
        copy_guard = None
        def safe_copy():
            if copy_guard is not None:return copy_guard.safe()
            from .reply_author import ReplyAuthorResolver
            return ReplyAuthorResolver(self).safe()
        def action(name, callback):
            nonlocal stage
            stage = name
            self._event(name)
            if self.recovery_enabled:
                from .history_reply_probe import require_authenticated
                require_authenticated(self.page);safe_copy();check_target()
                if name in ('controls_click','context_click'):
                    copy_guard.reset()
                    interaction.evaluate('s=>{s.inputStarted=false;s.inputCompleted=false;s.trigger=null;s.ownedPointer=false;s.ownedClick=false;s.error=null;}')
            observed=name in ('controls_click','context_click','copy_action_click','copy_action_visible')
            from .copy_evidence import record
            if observed and name!='copy_action_visible' and self.diagnostics is not None:
                record(self,'before_'+name,node,selector=self.contract.menu_button,token=token)
            callback_error=None
            try:result=callback()
            except BaseException as error:callback_error=error;raise
            finally:
                if observed and self.diagnostics is not None:
                    record(self,'after_'+name,node,selector=self.contract.menu_button,token=token,error=callback_error)
            if self.recovery_enabled:
                require_authenticated(self.page);safe_copy()
            return result
        timeline = self._timeline()
        marked = node.evaluate('''(node, token) => {
            if (!node.isConnected || node.hasAttribute('data-e1-copy-target')) return false;
            node.setAttribute('data-e1-copy-target', token);
            return true;
        }''', token)
        if not marked:
            if self.recovery_enabled:
                from .ui_recovery import UITargetLost
                raise UITargetLost('copy_link_target',0)
            raise ExperimentError('message_target_lost')
        target = timeline.locator(self.contract.message).and_(
            self.page.locator(f'[data-e1-copy-target="{token}"]'))

        def remaining():
            value = (deadline - time.monotonic()) * 1000
            if self.recovery_enabled:
                from .ui_recovery import limit_ms
                value=limit_ms(value)
            if value <= 0:
                raise ExperimentError('copy_deadline_exceeded')
            return value

        def check_target():
            if not node.evaluate('(node) => node.isConnected'):
                if self.recovery_enabled:
                    from .ui_recovery import UITargetLost
                    raise UITargetLost('copy_link_target',1)
                raise ExperimentError('message_target_lost')
            if target.count() != 1:
                if self.recovery_enabled:
                    from .ui_recovery import UITargetLost
                    raise UITargetLost('copy_link_target',1)
                raise ExperimentError('message_target_not_unique')

        interaction = None
        copy_input = None
        trigger_input = None
        media_context = False
        use_controls = bool(self.contract.menu_button)

        def native_trigger(control,**options):
            nonlocal trigger_input
            if not self.recovery_enabled:return control.click(**options)
            from .ui_recovery import InputEvidence,UIUnsafe
            if trigger_input is None:
                trigger_input=InputEvidence(node,self.contract.menu_button if use_controls else '*',button=0 if use_controls else 2)
            trigger_input.begin()
            options['timeout']=min(options['timeout'],remaining())
            try:return trigger_input.click(control,**options)
            except UIUnsafe as error:
                guard_error=interaction.evaluate('s=>s.error') if use_controls else None
                if guard_error and guard_error!='copy_menu_open_result_uncertain':
                    raise ExperimentError(guard_error) from error
                raise UIUnsafe('copy_native_input_state_unconfirmed') from error

        def copy():
            nonlocal stage,copy_input
            check_target()
            item = self.page.get_by_text('Скопировать ссылку на сообщение', exact=True)
            # Never reuse an action left by a prior, uncertain menu opening.
            opened_items=item
            if self.recovery_enabled:
                opened_items=item.and_(self.page.get_by_role('menu').locator('*'))
            opened=any(opened_items.nth(i).is_visible() for i in range(opened_items.count()))
            owned=self.recovery_enabled and (interaction is not None and interaction.evaluate('s=>s.inputStarted'))
            if opened and not owned:raise ExperimentError('copy_menu_already_open')
            for attempt in range(0 if opened else (1 if self.recovery_enabled else 3)):
                check_target()
                if not use_controls:
                    hit = target
                    if self.contract.context_target:
                        # Native CSS query returns descendants only, unlike a
                        # Playwright selector engine (e.g. xpath=..). Keep this
                        # exact handle through input; never resolve a new card.
                        region = node.evaluate_handle('''(node, selector) => {
                            const matches = node.querySelectorAll(selector);
                            return matches.length === 1 ? matches[0] : null;
                        }''', self.contract.context_target)
                        try:
                            hit = region.as_element()
                            if hit is None:
                                raise ExperimentError('context_target_not_unique')
                            check_target()
                            action('context_click', lambda: native_trigger(hit,button='right',timeout=remaining()))
                        finally:
                            region.dispose()
                    else:
                        action('context_click', lambda: native_trigger(hit,button='right',timeout=remaining()))
                    if self.diagnostics is not None:
                        self.diagnostics.copy_state('after_context_click',self.page,node,token=token,menu_button=self.contract.menu_button)
                    break
                # Syntax was checked with native querySelectorAll before input.
                # Force CSS here as well: no Playwright engine chaining / XPath
                # may escape this pinned card while a locator is re-resolved.
                buttons = target.locator('css=' + self.contract.menu_button)
                # Reserve time for another hover if loading moves the card and
                # removes its controls. All slices come from the SAME deadline.
                attempt_deadline = time.monotonic() + remaining() / (1 if self.recovery_enabled else (3-attempt)) / 1000

                def attempt_remaining():
                    return min(remaining(), max(1, (attempt_deadline - time.monotonic()) * 1000))

                hover_completed = False
                try:
                    action('hover', lambda: target.hover(timeout=attempt_remaining()))
                    hover_completed = True
                    action('controls_visible', lambda: buttons.first.wait_for(state='visible', timeout=attempt_remaining()))
                    check_target()
                    count = buttons.count()
                    if count > 1:
                        raise ExperimentError('menu_trigger_not_unique')
                    if not count:
                        continue  # Controls disappeared after the visibility wait.
                    # Prepare actionability and pointer position BEFORE entering
                    # the guarded click API. Native click may otherwise scroll a
                    # clipped hover-only control out of existence and leave its
                    # input completion unprovable. Hover failures have sent no
                    # button input; the SAME operation budget/identity guards apply.
                    if self.recovery_enabled and buttons.evaluate("""(b,selector)=>{
                        const root=document.querySelector(selector);
                        if(!root||!b.isConnected)return true;
                        const r=b.getBoundingClientRect(),v=root.getBoundingClientRect();
                        return r.top<Math.max(0,v.top)||r.bottom>Math.min(innerHeight,v.bottom)||
                               r.left<Math.max(0,v.left)||r.right>Math.min(innerWidth,v.right);
                    }""",self.contract.timeline):
                        action('controls_hover', lambda: buttons.hover(timeout=attempt_remaining()))
                        check_target()
                    # Locator resolves a replacement button inside the SAME card.
                    action('controls_click', lambda: native_trigger(buttons,timeout=attempt_remaining()))
                    ownership_error = interaction.evaluate('state => state.error')
                    if ownership_error:
                        raise ExperimentError(ownership_error)
                    if not interaction.evaluate('state => state.ownedClick'):
                        raise ExperimentError('copy_menu_open_result_uncertain')
                    if self.diagnostics is not None:
                        self.diagnostics.copy_state('after_controls_click',self.page,node,token=token,menu_button=self.contract.menu_button)
                    break
                except BrowserError as error:
                    ownership_error = interaction.evaluate('state => state.error')
                    if ownership_error:
                        raise ExperimentError(ownership_error) from None
                    check_target()
                    if buttons.count() > 1:
                        raise ExperimentError('menu_trigger_not_unique') from None
                    if (interaction.evaluate('state => state.inputStarted')
                            or any(item.nth(i).is_visible() for i in range(item.count()))):
                        raise ExperimentError('copy_menu_open_result_uncertain') from None
                    if isinstance(error, BrowserTimeout):
                        # Controls can disappear before a geometry snapshot could
                        # observe movement. Retry their absence after a completed
                        # hover, only before input and on the same verified card.
                        # A hover failure or visible control keeps its timeout.
                        if hover_completed and (not buttons.count() or not buttons.is_visible()):
                            remaining()
                            continue
                        raise
                    if 'not attached' not in str(error) and 'detached' not in str(error):
                        raise
            else:
                if not opened:raise ExperimentError('menu_rerender_limit')
            check_target()
            if copy_guard is not None:item=copy_guard.item(item)
            action('copy_action_visible', lambda: item.wait_for(state='visible', timeout=remaining()))
            if copy_guard is not None:item=copy_guard.item(item)
            if item.count() != 1:
                raise ExperimentError('copy_action_not_unique')
            if self.recovery_enabled:
                from .ui_recovery import InputEvidence
                if copy_input is not None:copy_input.close()
                item_node=item.element_handle()
                try:copy_input=InputEvidence(item_node,'*')
                finally:item_node.dispose()
            def copy_item():
                if copy_input is not None:return copy_input.click(item,timeout=remaining())
                return item.click(timeout=remaining())
            action('copy_action_click',copy_item)
            stage = 'clipboard_freshness'
            check_target()

        try:
            check_target()
            if self.contract.context_media:
                # Native descendant evidence selects an input path, never identity.
                media_context=node.evaluate('(n,s)=>n.querySelector(s)!==null',self.contract.context_media)
                if media_context:use_controls=False
            self._event('copy_strategy',strategy='media_context' if media_context else 'controls' if use_controls else 'context')
            if use_controls:
                stage = 'menu_trigger_selector'
                selector_error = node.evaluate('''(node, {selector, message}) => {
                    try { node.querySelectorAll(selector); }
                    catch { return 'invalid_menu_trigger_selector'; }
                    try { node.matches(message); }
                    catch { return 'invalid_message_selector'; }
                    return null;
                }''', {'selector': self.contract.menu_button, 'message': self.contract.message})
                if selector_error:
                    raise ExperimentError(selector_error)
                root = timeline.element_handle()
                try:
                    interaction = node.evaluate_handle('''(node, {selector, message, token, root}) => {
                        const state = {inputStarted: false, ownedPointer: false, ownedClick: false, inputCompleted: false, trigger: null, error: null};
                        // Capture before descendant handlers. A locator may
                        // rerender between our last check and native input;
                        // never let that input activate a different card.
                        const input = event => {
                            if (state.ownedClick || !event.isTrusted) return;
                            state.inputStarted = true;
                            const pinned = root.querySelectorAll('[data-e1-copy-target="' + token + '"]');
                            const cards = [...root.querySelectorAll(message)];
                            const buttons = node.querySelectorAll(selector);
                            const path = event.composedPath();
                            let error = state.error;
                            if (!node.isConnected || !root.isConnected || !root.contains(node))
                                error ||= 'message_target_lost';
                            else if (pinned.length !== 1 || pinned[0] !== node || !cards.includes(node))
                                error ||= 'message_target_not_unique';
                            else if (buttons.length !== 1)
                                error ||= 'menu_trigger_not_unique';
                            else if (!path.includes(buttons[0]) || !node.contains(buttons[0]) ||
                                     cards.some(card => card !== node && node.contains(card) && path.includes(card)))
                                error ||= 'menu_trigger_not_owned';
                            if (error) {
                                state.error = state.ownedPointer ? 'copy_menu_open_result_uncertain' : error;
                                event.preventDefault();
                                event.stopImmediatePropagation();
                            } else if (event.type === 'pointerdown') {
                                state.ownedPointer = true; state.trigger = buttons[0];
                            } else if (event.type === 'click') {
                                state.ownedClick = true; state.inputCompleted = true;
                            }
                        };
                        document.addEventListener('pointerdown', input, true);
                        document.addEventListener('click', input, true);
                        state.stop = () => {
                            document.removeEventListener('pointerdown', input, true);
                            document.removeEventListener('click', input, true);
                        };
                        return state;
                    }''', {'selector': self.contract.menu_button, 'message': self.contract.message,
                          'token': token, 'root': root})
                finally:
                    root.dispose()
            else:
                interaction = node.evaluate_handle('''(node, selector) => {
                    const state = {inputStarted: false,inputCompleted:false,trigger:null};
                    const input = event => {
                        if (!event.isTrusted) return;
                        const button = event.target instanceof Element && (selector ? event.target.closest(selector) : event.target);
                        if (button && node.contains(button)){
                            state.inputStarted=true;
                            if(event.type==='pointerdown')state.trigger=button;
                            if((event.type==='click'||event.type==='pointerup')&&state.trigger===button)state.inputCompleted=true;
                        }
                    };
                    node.addEventListener('pointerdown', input, true);
                    node.addEventListener('pointerup', input, true);
                    node.addEventListener('click', input, true);
                    state.stop = () => {
                        node.removeEventListener('pointerdown', input, true);
                        node.removeEventListener('pointerup', input, true);
                        node.removeEventListener('click', input, true);
                    };
                    return state;
                }''', self.contract.menu_button if use_controls else None)
            runner=None
            if self.recovery_enabled:
                from .ui_recovery import run_ui,UIFieldUnavailable,UIUnsafe,UITargetLost,UIExhausted,recoverable
                from .history_reply_probe import require_authenticated
                from .copy_dialog import CopyDialogGuard
                copy_guard=CopyDialogGuard(self,node,token,interaction,self.contract.menu_button if use_controls else None)
                def require_current_input_safe():
                    try:
                        if trigger_input is not None:trigger_input.require_retry_safe()
                        if copy_input is not None:copy_input.require_retry_safe()
                        state=interaction.evaluate('s=>({started:s.inputStarted,completed:s.inputCompleted})')
                        if state['started'] and not state['completed']:raise UIUnsafe('copy_native_input_state_unconfirmed')
                    except UIUnsafe:raise
                    except Exception as evidence_error:
                        raise UIUnsafe('copy_input_evidence_unavailable') from evidence_error
                def restore(error):
                    require_authenticated(self.page);safe_copy();require_current_input_safe()
                    try:check_target()
                    except ExperimentError as lost:raise UITargetLost('copy_link_target',1,lost) from lost
                    item=self.page.get_by_text('Скопировать ссылку на сообщение',exact=True)
                    menus=self.page.locator('[role="menu"]')
                    visible=[menus.nth(i) for i in range(menus.count()) if menus.nth(i).is_visible()]
                    owned=interaction is not None and interaction.evaluate('s=>s.inputStarted')
                    completed=interaction is not None and interaction.evaluate('s=>s.inputCompleted')
                    if owned and not completed:raise UIUnsafe('copy_native_input_state_unconfirmed')
                    if visible and not owned:raise UIUnsafe('copy_foreign_menu')
                    if len(visible)>1:raise UIUnsafe('copy_menu_not_unique')
                    if visible and not any(item.nth(i).is_visible() for i in range(item.count())):
                        if copy_guard.owned:copy_guard.finish()
                        else:
                            self._budget();self.page.keyboard.press('Escape')
                        if visible[0].is_visible():raise UIUnsafe('copy_menu_recovery_failed')
                    safe_copy()
                def once(action):
                    try:action()
                    except ExperimentError as error:
                        if str(error) in ('message_target_lost','message_target_not_unique'):
                            raise UITargetLost('copy_link_target',1,error) from error
                        if str(error)=='copy_menu_open_result_uncertain':
                            # No observed native cycle is not proof that input
                            # never happened. Only resume a positively owned,
                            # completed trigger; otherwise stop without replay.
                            completed=interaction.evaluate('s=>s.inputCompleted&&'+('s.ownedClick' if use_controls else 'true'))
                            if not completed:raise UIUnsafe('copy_native_input_state_unconfirmed') from error
                            raise UIFieldUnavailable(str(error)) from error
                        if str(error) in ('menu_rerender_limit','copy_deadline_exceeded'):
                            raise UIFieldUnavailable(str(error)) from error
                        raise
                runner=lambda action,probe:run_ui(self,'copy_link',lambda:once(action),probe,restore,deadline=deadline)
            options={'deadline':deadline}
            if runner is not None:options['runner']=runner
            try:
                key = fresh_link(self.page, copy,
                                 lambda link: message_key(link, self.contract.link_pattern, self.scope),
                                 self.contract.timeout_ms, **options)
            except Exception as error:
                # The final attempt has no restoration callback. A partial last
                # input is still globally unsafe, never a local exhausted field.
                if self.recovery_enabled and recoverable(error):
                    # A nested owner can propagate UIFieldUnavailable or a
                    # BrowserError directly, without wrapping UIExhausted.
                    # Prove input safety before its local evidence is disposed.
                    require_current_input_safe();copy_guard.finish()
                raise
            if self.recovery_enabled:require_current_input_safe()
            check_target()
            if copy_guard is not None:copy_guard.finish()
            if not self.recovery_enabled:remaining()
            if self.link_handler is not None:self.link_handler.copied(node,key)
            return key
        except BaseException as error:
            from .diagnostic_trace import failure_scope
            with failure_scope(self.diagnostics,error):
                error.copy_failure_stage=stage
                if self.recovery_enabled:
                    error.copy_owned_input=False
                    error.copy_input_completed=False
                    if interaction is not None:
                        try:
                            error.copy_owned_input=interaction.evaluate('s=>s.inputStarted')
                            error.copy_input_completed=interaction.evaluate('s=>s.inputCompleted')
                        except BaseException as auxiliary:error.add_note('input_state_unavailable: '+type(auxiliary).__name__)
                if self.diagnostics is not None:
                    try:
                        self.diagnostics.failure(stage, error, self.page, timeline, node)
                    except Exception as diagnostic_error:
                        from .diagnostic_file import observe_failed_open, remember_diagnostic_failure
                        observe_failed_open(diagnostic_error, self.diagnostics.directory)
                        remember_diagnostic_failure(error, diagnostic_error)
            raise
        finally:
            original=sys.exception();cleanup_errors=[]
            def clean(label,action):
                try:action()
                except BaseException as error:cleanup_errors.append((label,error))
            if trigger_input is not None:clean('trigger_input',trigger_input.close)
            if copy_input is not None:clean('copy_input',copy_input.close)
            if copy_guard is not None:clean('copy_guard',copy_guard.close)
            if interaction is not None:
                def stop_interaction():
                    try:interaction.evaluate('state => state.stop()')
                    finally:interaction.dispose()
                clean('interaction',stop_interaction)
            # Each independent release runs once, even if another release failed.
            clean('target_marker',lambda:node.evaluate('''(node, token) => {
                if (node.getAttribute('data-e1-copy-target') === token)
                    node.removeAttribute('data-e1-copy-target');
            }''',token))
            clean('duplicate_markers',lambda:self.page.locator(f'[data-e1-copy-target="{token}"]').evaluate_all(
                "nodes => nodes.forEach(node => node.removeAttribute('data-e1-copy-target'))"))
            if cleanup_errors:
                from .ui_recovery import recoverable,UIUnsafe
                if original is not None and (not self.recovery_enabled or not recoverable(original)):
                    for label,error in cleanup_errors:
                        original.add_note('copy_cleanup_failed: '+label+': '+type(error).__name__+': '+str(error))
                elif self.recovery_enabled:
                    unsafe=UIUnsafe('copy_cleanup_unconfirmed')
                    for label,error in cleanup_errors:unsafe.add_note('copy_cleanup_failed: '+label+': '+type(error).__name__+': '+str(error))
                    raise unsafe from cleanup_errors[0][1]
                else:raise cleanup_errors[0][1]

    def _day_for(self, node):
        from .observed_day import VALID_LEAF_DAY_JS, leaf_day_selector
        raw = node.evaluate('''(node, c) => {
            const validLeafDay=(''' + VALID_LEAF_DAY_JS + ''');
            const root = document.querySelector(c.timeline);
            if (!node.isConnected || !root?.contains(node)) return null;
            let day = null;
            const wrapper=c.leafDay?'.capsuleSeparator':null;
            const selector=[c.day,c.message,wrapper].filter(Boolean).join(', ');
            for (const item of root.querySelectorAll(selector)) {
                if (item === node) return day;
                // An unconfirmed heading must not let the previous date
                // carry over to the cards below it during an addressed read.
                if (wrapper&&item.closest('.messageWrapper')) continue;
                if (wrapper&&item.matches(wrapper)) day = null;
                if (item.matches(c.day)) {
                    day = c.leafDay&&item.matches(c.leafDay)&&!validLeafDay(item,c.message)?null:item.innerText;
                }
            }
            return null;
        }''', {'timeline': self.contract.timeline, 'day': self.contract.day,
              'message': self.contract.message, 'leafDay': leaf_day_selector(self.contract)})
        if raw is None:
            raise ExperimentError('message_day_context_changed')
        return parse_day(raw, self.clock().astimezone(self.offset), self.contract.calendar_year)


    def _scroll_window(self,timeline,*,newest=False):
        from .ui_recovery import run_ui
        from .history_reply_probe import require_authenticated
        from .reply_author import ReplyAuthorResolver
        before=timeline.inner_text()
        def probe(wait_ms=0):
            if wait_ms:
                try:self.page.wait_for_function('v=>document.querySelector(v.s)?.innerText!==v.before',
                    arg={'s':self.contract.timeline,'before':before},timeout=max(1,wait_ms))
                except Exception as error:
                    from playwright.sync_api import TimeoutError
                    if not isinstance(error,TimeoutError):raise
            return True if timeline.inner_text()!=before else None
        def restore(error):
            require_authenticated(self.page);ReplyAuthorResolver(self).safe()
        return run_ui(self,'history_scroll',lambda:self._scroll(timeline,newest=newest),probe,restore,
            budget_ms=self._transition_budget())

    def _seek_newest(self, timeline):
        from playwright.sync_api import TimeoutError as BrowserTimeout
        quiet=0
        if self.recovery_enabled:
            from .ui_recovery import UIExhausted
            for _ in range(self.contract.max_scrolls):
                try:self._scroll_window(timeline,newest=True)
                except UIExhausted:
                    self.newest_stop='three_quiet_scrolls_not_newest_proof';return
            self.newest_stop='window_limit_not_newest_proof';return
        for _ in range(self.contract.max_scrolls):
            before = timeline.inner_text()
            self._scroll(timeline, newest=True)
            try:
                self.page.wait_for_function(
                    '([selector, before]) => document.querySelector(selector)?.innerText !== before',
                    arg=[self.contract.timeline, before], timeout=self._transition_budget())
                quiet=0
            except BrowserTimeout:
                quiet+=1
                if quiet<self.quiet_limit:continue
                self.newest_stop='quiet_dom_not_newest_proof'
                break  # Quiet DOM is not proof of reaching the true newest message.
        else:self.newest_stop='window_limit_not_newest_proof'

    def _confirm_message_reading(self,node,key,fields,day,day_raw):
        after=self._fields(node,day=day,day_raw=day_raw)
        after_day=self._day_for(node)
        if after!=fields or after_day!=day:
            if self.recovery_enabled:
                from .ui_recovery import UITargetLost
                error=UITargetLost('copy_link_reading_changed',1)
                from .diagnostic_trace import failure_scope
                with failure_scope(self.diagnostics,error):
                    self._event('copy_reading_changed',text_changed=after[0]!=fields[0],
                        author_changed=after[1]!=fields[1],clock_changed=after[2]!=fields[2],
                        day_before=day.isoformat(),day_after=after_day.isoformat())
                raise error
            raise ExperimentError('message_changed_during_link_copy')
        return fields

    def _unreadable_anchor(self, problem):
        # A bound identity/clock may establish scroll overlap, never coverage.
        # read_observed withholds all checkpoints and checked intervals after
        # any skip, so this entry cannot become a durable proof.
        if problem.key is None or problem.value['local_time'] is None:
            return None
        instant=datetime.fromisoformat(problem.value['local_time']).replace(tzinfo=self.offset).astimezone(UTC)
        return dict(key=problem.key.source_message_id,instant=instant.isoformat())

    def read_pass(self, number, *, prepare_newest=True):
        from playwright.sync_api import TimeoutError as BrowserTimeout
        from .author_resolution import AuthorResolver,GroupAuthorContract
        c = self.contract
        self.page.set_default_timeout(c.timeout_ms)
        timeline = self._timeline()
        if type(prepare_newest) is not bool:raise ExperimentError('invalid_newest_preparation_flag')
        if prepare_newest:self._seek_newest(timeline)
        seen = {}; seen_fields = {}; author_evidence = {}
        card_failures=getattr(self,'card_failures',None)
        quiet=0;unconfirmed_rescans=0
        preview_rescanned = set()
        identity_changed=getattr(self,'window_identity_changed',None)

        def note_card_identity_change():
            nonlocal unconfirmed_rescans
            unconfirmed_rescans+=1
            if unconfirmed_rescans>3:raise ExperimentError('window_changed_during_reading')
            self._event('read_window_rescan',reason='card_identity_changed',number=unconfirmed_rescans)
        resolver=AuthorResolver(self,self.author_contract,number,known_authors=author_evidence) if self.author_contract else None
        for step in range(c.max_scrolls):
            previous_count=len(seen)
            rescan=True
            while rescan:
                rescan=False
                self._budget()
                self._event('read_window',pass_number=number,window=step)
                timeline=self._timeline()
                before_window=getattr(self,'before_window',None)
                if before_window:before_window(timeline)
                batch_text=timeline.inner_text()
                day=None;day_raw=None;oldest=None;window_keys=[];window_entries=[];card_count=0;outside=0;window_stable=False;stop=None
                facts_reader=getattr(self,'window_facts',None)
                facts_before=facts_reader(timeline) if facts_reader else None
                root=timeline.element_handle()
                try:nodes=root.query_selector_all(f'{c.day}, {c.message}')
                finally:root.dispose()
                if not nodes:raise ExperimentError('empty_timeline_or_dom_changed')
                try:
                    select_window=getattr(self,'window_selection',None)
                    selection=select_window(nodes) if select_window is not None else None
                    for ordinal,node in enumerate(nodes):
                        self._budget()
                        if node.evaluate('(node, selector) => node.matches(selector)',c.day):
                            day_raw=node.inner_text()
                            day=parse_day(day_raw,self.clock().astimezone(self.offset),c.calendar_year)
                            oldest=day if oldest is None else min(oldest,day)
                            continue
                        if day is None:raise ExperimentError('day_separator_required')
                        card_count+=1
                        if selection is not None and ordinal not in selection:
                            outside+=1;continue
                        if not prepare_newest and (day<self.period.requested_from.astimezone(self.offset).date()
                                or day>self.period.requested_to.astimezone(self.offset).date()):
                            outside+=1;continue  # Cached remote days are not an addressed extraction target.
                        if self.link_handler is not None and not self.link_handler.view(node):continue
                        if self.recovery_enabled:
                            from .ui_recovery import UIExhausted,UIFieldUnavailable
                            card=card_failures.start(node,day) if card_failures is not None else None
                            if card is not None and card['reusable'] and card['id'] in card_failures.skipped:
                                skipped=card_failures.skipped[card['id']]
                                if (anchor:=self._unreadable_anchor(skipped)) is not None:
                                    try:
                                        card_failures.recheck_anchor(skipped,node,day,card)
                                    except Exception as error:
                                        problem=card_failures.problem(card,node,day,error)
                                        self._event('card_read_problem',occurrence_id=card['id'],problem=problem.value)
                                        yield problem
                                        raise
                                    window_entries.append(anchor)
                                continue
                            if card is not None:self._event('card_read_start',**card)
                            try:fields,reading,local=self._read_card_recovering(node,day,day_raw)
                            except Exception as error:
                                if card is not None:
                                    problem=card_failures.problem(card,node,day,error)
                                    self._event('card_read_problem', occurrence_id=card['id'], problem=problem.value)
                                    yield problem
                                    if problem.error is not error and problem.error is not None:
                                        raise problem.error from error
                                    if problem.value['result'] in ('skipped','outside'):
                                        if (anchor:=self._unreadable_anchor(problem)) is not None:
                                            window_entries.append(anchor)
                                        continue
                                if not isinstance(error,UIExhausted) or self.link_handler is None:raise
                                self.link_handler.failed_fields(node,error,day_raw=day_raw)
                                if not node.evaluate('n=>n.isConnected'):self.link_handler.quarantine_new_nodes(nodes)
                                continue
                        else:
                            fields=self._fields(node,day=day,day_raw=day_raw)
                            reading,local=self._message_time(node,day,fields[2],day_raw)
                        instant=local.replace(tzinfo=self.offset).astimezone(UTC)
                        if not self.period.requested_from<=instant<self.period.requested_to:
                            outside+=1;continue
                        if self._day_for(node)!=day:raise ExperimentError('message_day_context_changed')
                        if self.link_handler is not None and not self.link_handler.before_link(node,fields,reading):continue
                        preview_rescan_key = None
                        try:
                            key=self._copy_key(node)
                            # Own-slot confirmation is another local read. Capture
                            # its exact node after the guarded native copy.
                            confirm_card=(card_failures.start(node,day,confirming=card['id'])
                                          if card_failures is not None else None)
                            if confirm_card is not None:
                                from .ui_recovery import UITargetLost
                                preview_materialized = confirm_card.pop('preview_materialized')
                                if (card['instance'] != confirm_card['instance'] or
                                        (card['id'] != confirm_card['id'] and not (card['reusable'] and confirm_card['reusable']))):
                                    if preview_materialized:
                                        preview_rescan_key = key
                                    raise UITargetLost('copy_link_reading_changed',1)
                                self._event('card_confirm_start',**confirm_card)
                            try:
                                fields=self._confirm_message_reading(node,key,fields,day,day_raw)
                            except ExperimentError as error:
                                if confirm_card is None:raise
                                if type(error) is ExperimentError and str(error) in (
                                        'dom_field_not_unique','unconfirmed_message_time','empty_text_not_confirmed'):
                                    local_error=UIFieldUnavailable(str(error))
                                elif isinstance(error,UIFieldUnavailable):
                                    local_error=error
                                else:raise
                                problem=card_failures.problem(confirm_card,node,day,local_error,copied_key=key)
                                self._event('card_read_problem',occurrence_id=confirm_card['id'],problem=problem.value)
                                yield problem
                                if problem.error is not None:raise problem.error
                                if (anchor:=self._unreadable_anchor(problem)) is not None:
                                    window_entries.append(anchor)
                                continue
                        except Exception as error:
                            # A fresh identity was copied, but its fields/day
                            # did not survive the input boundary. Accept NONE of
                            # that reading. The observed-history path can discard
                            # all handles and enumerate a new window, retaining
                            # its normal fresh-ID/overlap/final atomic validation.
                            if (getattr(self,'period_evidence',False) and self.link_handler is None and self.window_observer is not None and getattr(self,'window_committer',None) is not None and
                                    type(error).__name__=='UITargetLost' and
                                    getattr(error,'operation',None)=='copy_link_reading_changed'):
                                if (preview_rescan_key is not None and preview_rescan_key not in preview_rescanned
                                        and len(preview_rescanned)<8):
                                    preview_rescanned.add(preview_rescan_key)
                                    self._event('read_window_rescan',reason='media_preview_materialized',
                                                number=len(preview_rescanned))
                                else:
                                    unconfirmed_rescans+=1
                                    if unconfirmed_rescans>3:raise ExperimentError('window_changed_during_reading') from error
                                    self._event('read_window_rescan',reason='copy_link_reading_changed',number=unconfirmed_rescans)
                                rescan=True;break
                            if self.link_handler is None or not self.link_handler.failed(node,fields,reading,error):raise
                            if self.recovery_enabled and not node.evaluate('n=>n.isConnected'):
                                self.link_handler.quarantine_new_nodes(nodes)
                            continue
                        if self.link_handler is not None:self.link_handler.accepted(node,key)
                        window_keys.append(key)
                        window_entries.append(dict(key=key.source_message_id,instant=instant.isoformat()))
                        identity_observer=getattr(self,'identity_observer',None)
                        if identity_observer:identity_observer(key)
                        fingerprint=(fields[0],fields[2],day)
                        if resolver is not None and key in seen:
                            if fingerprint!=seen_fields[key]:raise ExperimentError('message_changed_inside_pass')
                            old_name=json.loads(seen[key]).get('author')
                            if fields[1] and old_name and fields[1]!=old_name['name']:
                                raise ExperimentError('author_changed_inside_pass')
                            if old_name is not None or not isinstance(self.author_contract,GroupAuthorContract):continue
                        author=AuthorReading(fields[1],'message_header') if fields[1] and fields[1].strip() else None
                        needs_author=getattr(self,'observation_author_needed',lambda instant:True)(instant)
                        if resolver is not None and not needs_author:
                            if author is not None:resolver.record(key,'message_header')
                        elif resolver is not None and isinstance(self.author_contract,GroupAuthorContract):
                            author=resolver.resolve_group(node,key,fingerprint,author)
                        elif resolver is not None and (author is None or self.author_contract.verify_headers):
                            # Dispose ALL old-window handles before any profile
                            # input, including the current one. Only plain key /
                            # field/date values cross that UI boundary.
                            for handle in nodes:handle.dispose()
                            nodes=[]
                            author=resolver.resolve(key,fingerprint)
                            rescan=True
                        elif resolver is not None:
                            resolver.record(key,'message_header')
                        if identity_changed is not None and identity_changed(timeline):
                            note_card_identity_change()
                            rescan=True;break
                        observation=MessageObservation(key,self.clock(),fields[0],author,reading)
                        if key in seen:
                            if seen[key]==observation.payload():continue
                            old=json.loads(seen[key]);new=json.loads(observation.payload())
                            # A later overlapping window may finally contain the
                            # owner header. Only proven unknown -> known author
                            # enrichment is allowed; all other fields stay exact.
                            if (not isinstance(self.author_contract,GroupAuthorContract) or old['author'] is not None or
                                    new['author'] is None or {k:v for k,v in old.items() if k!='author'}!={k:v for k,v in new.items() if k!='author'}):
                                raise ExperimentError('message_changed_inside_pass')
                        seen[key]=observation.payload();seen_fields[key]=fingerprint
                        self.keys.add(key)
                        if author is not None:author_evidence[key]=(author,fingerprint)
                        yield observation
                        if rescan:break
                    if self.window_observer is not None and not rescan:
                        prepare_commit=getattr(self,'prepare_window_commit',None)
                        if prepare_commit is not None:prepare_commit(timeline,facts_before)
                        def stable():
                            return timeline.evaluate('''(root,v)=>{
                                const current=[...root.querySelectorAll(v.selector)];
                                return current.length===v.nodes.length&&current.every((n,i)=>n===v.nodes[i])&&root.innerText===v.text;
                            }''',{'selector':f'{c.day}, {c.message}','nodes':nodes,'text':batch_text})
                        window_stable=stable()
                        if window_stable and identity_changed is not None and identity_changed(timeline):
                            note_card_identity_change()
                            rescan=True;continue
                        window_value={'pass_number':number,'number':step,'keys':tuple(window_keys),'cards':card_count,'outside_period':outside,'stable':window_stable,
                            'entries':window_entries,'facts_before':facts_before,'facts_after':facts_reader(timeline) if facts_reader else None}
                        stop=self.window_observer(window_value)
                        if stop=='rescan_window':window_stable=False
                        validator=getattr(self,'window_validator',None)
                        if window_stable and validator is not None:
                            final=validator(timeline,nodes,batch_text,window_value['facts_after'])
                            window_stable=bool(final['valid'])
                            if final.get('identity_changed'):note_card_identity_change()
                            if window_stable:stop=self.window_committer(window_value,final)
                        else:window_stable=window_stable and stable()
                finally:
                    for node in nodes:node.dispose()
                if self.window_observer is not None:
                    if not window_stable:
                        rescan=True;quiet=0;continue
                    if window_value.get('proof_committed',False) and getattr(self,'emit_window_commits',False):
                        # Let the owner acknowledge this proof before a scroll or
                        # a second window which may contain no new observations.
                        yield WindowValidated()
                    if stop is not None:
                        if not isinstance(stop,str) or not stop:raise ExperimentError('invalid_window_stop')
                        self.pass_stops[number]=stop
                        return
                if self.window_observer is None or window_value.get('proof_committed',False):unconfirmed_rescans=0
                if len(seen)>previous_count:quiet=0
            if oldest is not None and oldest<self.period.requested_from.astimezone(self.offset).date():
                self.pass_stops[number]='older_day_guide_reached'
                self._event('pass_stop',pass_number=number,reason=self.pass_stops[number])
                break
            if timeline.inner_text()!=batch_text:
                quiet=0;continue
            if self.recovery_enabled:
                from .ui_recovery import UIExhausted,UIUnsafe
                try:self._scroll_window(timeline)
                except UIExhausted as error:
                    self.pass_stops[number]='three_scroll_attempts_without_progress'
                    raise UIUnsafe('history_traversal_progress_unconfirmed') from error
                continue
            before=timeline.inner_text()
            self._scroll(timeline)
            try:
                self.page.wait_for_function('([selector, before]) => document.querySelector(selector)?.innerText !== before',
                    arg=[c.timeline,before],timeout=self._transition_budget())
                quiet=0
            except BrowserTimeout:
                quiet+=1
                self._event('quiet_window',pass_number=number,consecutive=quiet,limit=self.quiet_limit)
                if quiet<self.quiet_limit:continue
                self.pass_stops[number]='quiet_dom_not_history_end'
                self._event('pass_stop',pass_number=number,reason=self.pass_stops[number])
                break
        else:
            self.pass_stops[number]='window_limit_not_history_end'
            self._event('pass_stop',pass_number=number,reason=self.pass_stops[number])
        if self.require_period_guide and self.pass_stops.get(number)!='older_day_guide_reached':
            raise ExperimentError('period_lower_guide_not_reached')

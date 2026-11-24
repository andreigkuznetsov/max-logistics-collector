"""Unreadable cards carry no observation or evidence of period coverage."""
from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID, uuid4

from .experiment import ExperimentError
from .ui_recovery import UIExhausted, UIFieldUnavailable, UIUnsafe

LOCAL_REASONS = frozenset('''
own_body_not_unique own_body_not_visible own_body_loading own_text_not_unique
unsupported_header_structure unsupported_meta_structure unsupported_media_structure
unsupported_quote_structure unsupported_reactions_structure unsupported_attachment_structure
unrecognized_body_child own_text_outside_supported_slot own_body_content_unconfirmed
technical_or_quote_inside_own_slot own_slot_changed dom_field_not_unique
unconfirmed_message_time empty_text_not_confirmed message_emoji_value_unconfirmed message_text_unconfirmed
'''.split())


def safe_card_problem(value):
    if not isinstance(value, dict):
        return None
    try:
        token = str(UUID(value['id'], version=None))
        if UUID(token).version != 4:
            return None
        day = date.fromisoformat(value['day']).isoformat()
        raw_time = value.get('local_time')
        local_time = datetime.fromisoformat(raw_time) if raw_time is not None else None
        if local_time is not None and (local_time.date().isoformat() != day or local_time.tzinfo is not None):
            return None
    except (KeyError, ValueError, TypeError, AttributeError):
        return None
    reason = value.get('reason')
    attempts = value.get('attempts')
    if not isinstance(reason,str) or reason not in LOCAL_REASONS | {'operation_exception', 'authorization_required', 'target_chat_lost'}:
        return None
    if attempts is not None and (type(attempts) is not int or not 0 <= attempts <= 3):
        return None
    result, identity = value.get('result'), value.get('identity')
    if result not in ('skipped', 'stopped') or identity not in ('confirmed', 'unavailable'):
        return None
    return dict(id=token, day=day, local_time=local_time.isoformat() if local_time else None,
                stage='read_card', reason=reason, attempts=attempts, result=result, identity=identity)


@dataclass(frozen=True)
class CardProblem:
    value: dict
    error: Exception | None = None


class CardFailures:
    def __init__(self, adapter):
        self.adapter = adapter
        self.slot = 'refreshCard_' + uuid4().hex
        self.skipped = set()
        self.confirmed = {}

    def start(self, node, day):
        from .max_browser import time_reading
        # One random token per mounted node and DOM identifier. No raw DOM ID,
        # text, or unvalidated time is written to diagnostics.
        captured = node.evaluate('''(n, v) => {
            if (!n.isConnected || !n.closest(v.timeline)) return null;
            const map = globalThis[v.slot] ??= new WeakMap();
            const domId = n.getAttribute('data-id');
            const old = map.get(n);
            if (!old || old.domId !== domId || old.day !== v.day)
                map.set(n, {domId, day:v.day, token:v.token});
            const clocks = [...n.querySelectorAll(v.clock)];
            const clock = clocks.length===1 && clocks[0].closest('.messageWrapper')===n
                && clocks[0].matches('.bubble > .bubbleContent > .meta > .meta > .text')
                ? clocks[0].innerText : null;
            return {id:map.get(n).token, clock};
        }''', dict(slot=self.slot, token=str(uuid4()), day=day.isoformat(),
                  timeline=self.adapter.contract.timeline, clock=self.adapter.contract.clock))
        if captured is None:
            raise UIUnsafe('card_read_target_unconfirmed')
        local = None
        if captured['clock'] is not None:
            try:
                _, parsed = time_reading(day, captured['clock'])
                local = parsed.isoformat()
            except ExperimentError:
                pass
        return dict(id=captured['id'], day=day.isoformat(), local_time=local)

    def problem(self, card, node, day, day_raw, error):
        from .history_reply_probe import require_authenticated
        from .refresh_process import outcome
        original = error.cause if type(error) is UIExhausted else None
        code = str(original) if isinstance(original, UIFieldUnavailable) else outcome(error)['code']
        reason = code if code in LOCAL_REASONS | {'authorization_required', 'target_chat_lost'} else 'operation_exception'
        value = dict(card, stage='read_card', reason=reason,
                     attempts=error.attempts if isinstance(error, UIExhausted) else None,
                     result='stopped', identity='unavailable')
        if type(error) is not UIExhausted or error.operation != 'read_card' or not isinstance(original, UIFieldUnavailable) or code not in LOCAL_REASONS:
            return CardProblem(value, error)
        try:
            require_authenticated(self.adapter.page)
            self.adapter._timeline()
            if self.start(node, day) != card or self.adapter._day_for(node) != day:
                raise UIUnsafe('card_read_target_unconfirmed')
            try:
                key = self.adapter._copy_key(node)
            except UIExhausted as identity_error:
                # Ordinary exhaustion has completed the owned-menu cleanup.
                # Target loss or an uncertain native action remains fatal.
                if type(identity_error) is not UIExhausted or identity_error.operation != 'copy_link':
                    raise
                key = None
            require_authenticated(self.adapter.page)
            self.adapter._timeline()
            if self.start(node, day) != card or self.adapter._day_for(node) != day:
                raise UIUnsafe('card_read_target_unconfirmed')
        except Exception as stop:
            return CardProblem(value, stop)
        self.skipped.add(card['id'])
        if key is not None:
            value.update(id=self.confirmed.setdefault(key, card['id']), identity='confirmed')
        return CardProblem(dict(value, result='skipped'))

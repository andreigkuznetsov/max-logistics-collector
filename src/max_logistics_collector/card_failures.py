"""Unreadable cards carry no observation or evidence of period coverage."""
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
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
STOP_REASONS = frozenset({'operation_exception', 'authorization_required', 'target_chat_lost', 'card_read_target_unconfirmed'})


# Classifies a reason to try a fresh window only. The original full-markup
# marker still rejects the first observation and every subsequent comparison.
PREVIEW_MATERIALIZED_JS = r'''(before, after) => {
    if (before===null || after===null || before.length>262144 || after.length>262144) return false;
    const old = document.createElement('template'), next = document.createElement('template');
    try {
        old.innerHTML=before; next.innerHTML=after;
    } catch {
        // Trusted Types can prohibit inert parsing. Use the ordinary rescan.
        return false;
    }
    const tiles = template => [...template.content.querySelectorAll('div.media > div.grid > button.tile')]
        .filter(tile => tile.parentElement.parentElement.parentNode===template.content);
    const a=tiles(old), b=tiles(next);
    if (!a.length || a.length!==b.length) return false;
    const isDecoration = node => node.nodeType===8 || (node.nodeType===3 && !node.nodeValue.trim());
    const placeholder = tile => {
        const [box]=tile.children;
        return tile.children.length===1 && box.matches('div.image-placeholder')
            && [...tile.childNodes].every(node=>node===box || isDecoration(node))
            && [...box.childNodes].every(node=>node.nodeType===1 || isDecoration(node)) ? box : null;
    };
    let materialized = false;
    for (let i=0;i<a.length;i++) {
        if (a[i].innerHTML===b[i].innerHTML) continue;
        const pending=placeholder(a[i]), loaded=placeholder(b[i]);
        if (!pending || pending.children.length || !loaded || loaded.children.length!==1) return false;
        const image=loaded.firstElementChild;
        if (!image.matches('img.image[src]') || image.childNodes.length ||
            ![...image.attributes].every(attr => ['alt','class','decoding','loading','src','style'].includes(attr.name)))
            return false;
        // Several tiles can finish loading in the same render. Only the
        // placeholder style and its decorative children may change.
        if (pending.hasAttribute('style') && loaded.hasAttribute('style'))
            loaded.setAttribute('style',pending.getAttribute('style'));
        loaded.replaceChildren(...[...pending.childNodes].map(node=>node.cloneNode(true)));
        if (pending.outerHTML!==loaded.outerHTML) return false;
        b[i].replaceChildren(...[...a[i].childNodes].map(node=>node.cloneNode(true)));
        materialized = true;
    }
    return materialized && old.innerHTML===next.innerHTML;
}'''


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
    if not isinstance(reason,str) or reason not in LOCAL_REASONS | STOP_REASONS:
        return None
    if attempts is not None and (type(attempts) is not int or not 0 <= attempts <= 3):
        return None
    result, identity = value.get('result'), value.get('identity')
    if result not in ('skipped', 'stopped') or identity not in ('confirmed', 'unavailable'):
        return None
    stage=value.get('stage')
    if stage not in ('read_card','confirm_card'):
        return None
    return dict(id=token, day=day, local_time=local_time.isoformat(timespec='minutes') if local_time else None,
                stage=stage, reason=reason, attempts=attempts, result=result, identity=identity)


@dataclass(frozen=True)
class CardProblem:
    value: dict
    error: Exception | None = None
    key: object = None


class CardFailures:
    def __init__(self, adapter, period):
        self.adapter = adapter
        self.period = period
        self.has_gap = False
        self.slot = 'refreshCard_' + uuid4().hex
        self.skipped = {}
        self.confirmed = {}

    def start(self, node, day, *, confirming=None):
        from .max_browser import time_reading
        from .own_text_check import OWN_META_CHECK_JS
        # One random token per mounted node and DOM identifier. No raw DOM ID,
        # text, or unvalidated time is written to diagnostics.
        captured = node.evaluate('''(n, v) => {
            if (!n.isConnected || !n.closest(v.timeline)) return null;
            const map = globalThis[v.slot] ??= new WeakMap();
            const domId = n.getAttribute('data-id');
            // Virtualized history can reuse the same mounted element. Compare
            // the owned body in page memory only; never export this markup.
            const body = n.querySelector('.bubble > .bubbleContent');
            const markup = body?.innerHTML ?? null;
            const old = map.get(n);
            const sameInstance = old && old.domId === domId && old.day === v.day;
            const previewMaterialized=!!(v.confirming && sameInstance && domId===null &&
                old.token===v.confirming && old.markup!==markup &&
                ('''+PREVIEW_MATERIALIZED_JS+r''')(old.markup,markup));
            if (!sameInstance || old.markup !== markup)
                map.set(n, {domId, day:v.day, markup, instance:sameInstance ? old.instance : v.token, token:v.token});
            const metaOK='''+OWN_META_CHECK_JS+r''';
            const bodies=[...n.querySelectorAll('.bubble > .bubbleContent')].filter(b=>b.closest('.messageWrapper')===n);
            const meta=bodies.length===1 ? [...bodies[0].children].filter(e=>e.classList.contains('meta')) : [];
            const clocks=[...n.querySelectorAll(v.clock)];
            const clock=clocks.length===1 && meta.length===1 && metaOK(meta[0])
                && clocks[0]===meta[0].firstElementChild.firstElementChild
                && clocks[0].getClientRects().length
                && getComputedStyle(clocks[0]).visibility==='visible' ? clocks[0].innerText : null;
            const current=map.get(n);
            return {id:current.token, clock, instance:current.instance, reusable:!!domId && markup!==null, previewMaterialized};
        }''', dict(slot=self.slot, token=str(uuid4()), day=day.isoformat(),
                  timeline=self.adapter.contract.timeline, clock=self.adapter.contract.clock, confirming=confirming))
        if captured is None:
            raise UIUnsafe('card_read_target_unconfirmed')
        local = None
        if captured['clock'] is not None:
            try:
                _, parsed = time_reading(day, captured['clock'])
                local = parsed.isoformat()
            except ExperimentError:
                pass
        card = dict(id=captured['id'], day=day.isoformat(), local_time=local,
                    instance=captured['instance'], reusable=captured['reusable'])
        if confirming is not None:
            card['preview_materialized'] = captured['previewMaterialized']
        return card

    def require_target(self, node, day, card):
        from .history_reply_probe import require_authenticated
        require_authenticated(self.adapter.page)
        self.adapter._timeline()
        if self.start(node, day) != card or self.adapter._day_for(node) != day:
            raise UIUnsafe('card_read_target_unconfirmed')

    def recheck_anchor(self, problem, node, day, card):
        """An unreadable card may anchor another window only with a fresh key."""
        self.require_target(node, day, card)
        fresh = self.adapter._copy_key(node)
        self.require_target(node, day, card)
        if fresh != problem.key:
            raise UIUnsafe('card_read_target_unconfirmed')

    def problem(self, card, node, day, error, *, copied_key=None):
        from .refresh_process import outcome
        confirming=copied_key is not None
        original = error if confirming else (error.cause if type(error) is UIExhausted else None)
        code = str(original) if isinstance(original, UIFieldUnavailable) else outcome(error)['code']
        reason = code if code in LOCAL_REASONS | STOP_REASONS else 'operation_exception'
        value = dict(id=card['id'], day=card['day'], local_time=card['local_time'],
                     stage='confirm_card' if confirming else 'read_card', reason=reason,
                     attempts=1 if confirming else (error.attempts if isinstance(error, UIExhausted) else None),
                     result='stopped', identity='unavailable')
        from .diagnostic_file import has_diagnostic_failure
        local_failure = (isinstance(original, UIFieldUnavailable) and code in LOCAL_REASONS
                         and not has_diagnostic_failure(error) and not has_diagnostic_failure(original))
        if not local_failure or (not confirming and (type(error) is not UIExhausted or error.operation != 'read_card')):
            return CardProblem(value, error)
        try:
            self.require_target(node, day, card)
            try:
                contract=self.adapter.contract
                can_copy=node.evaluate('''(n,v)=>{
                    const useControls=!!v.menu && !(v.media && n.querySelector(v.media));
                    if(useControls || !v.target)return true;
                    const regions=n.querySelectorAll(v.target);
                    return regions.length===1 && regions[0].closest('.messageWrapper')===n;
                }''',dict(menu=contract.menu_button,media=contract.context_media,target=contract.context_target))
                key = self.adapter._copy_key(node) if can_copy else None
                if confirming and key is not None and key != copied_key:
                    raise UIUnsafe('card_read_target_unconfirmed')
            except UIExhausted as identity_error:
                # Ordinary exhaustion has completed the owned-menu cleanup.
                # Target loss or an uncertain native action remains fatal.
                if (type(identity_error) is not UIExhausted or identity_error.operation != 'copy_link'
                        or has_diagnostic_failure(identity_error)):
                    raise
                key = None
            self.require_target(node, day, card)
        except Exception as stop:
            return CardProblem(value, stop)
        if key is not None:
            value.update(id=self.confirmed.setdefault(key, card['id']), identity='confirmed')
        local_time = None if code=='unsupported_meta_structure' else card['local_time']
        value['local_time']=local_time
        inside = True
        if key is not None and local_time is not None:
            instant = datetime.fromisoformat(local_time).replace(tzinfo=self.adapter.offset).astimezone(UTC)
            inside = (instant < self.period.requested_to and
                      instant + timedelta(minutes=1) > self.period.requested_from)
        self.has_gap |= inside
        problem=CardProblem(dict(value, result='skipped' if inside else 'outside'),key=key)
        self.skipped[card['id']]=problem
        return problem

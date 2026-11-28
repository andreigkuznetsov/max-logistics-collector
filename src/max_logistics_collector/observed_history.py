"""Evidence for a bounded interval in MAX's *available UI history*.

Reuses BrowserAdapter.read_pass. No database-size/quiet-scroll authority, no
claim about messages the server did not expose to the interface.
"""
from contextlib import suppress
from datetime import UTC, datetime, timedelta

from .message_refresh import Batch
from .observed_day import VALID_LEAF_DAY_JS, leaf_day_selector
from .storage import RequestedPeriod


class HistoryGap(ValueError):
    pass


STRUCTURE_KEYS=('indices','kinds','days','busy','sequence_count','unplaced','unknown_children','unknown_branches','misplaced_days')

def observe_card_identity(timeline, contract):
    return timeline.evaluate_handle('''(root, message) => {
      const selector = '.messageWrapper,' + message;
      const mounted = [...root.querySelectorAll(selector)];
      const identities = new Map(mounted.map(card => [card, card.getAttribute('data-id')]));
      const containsCard = node => node.nodeType === 1 &&
        (node.matches(selector) || node.querySelector(selector) ||
         mounted.some(card => node.contains(card)));
      let changed = false;
      const note = records => {
        changed ||= records.some(record => record.type === 'attributes'
          ? identities.has(record.target) || record.target.matches(selector)
          : [...record.addedNodes, ...record.removedNodes].some(containsCard));
      };
      const observer = new MutationObserver(note);
      observer.observe(root, {subtree: true, attributes: true, attributeFilter: ['data-id'], childList: true});
      return {changed: (current, confirm = false) => {
                note(observer.takeRecords());
                if (changed || current !== root || !root.isConnected) return true;
                if (!confirm) return false;
                const cards = [...root.querySelectorAll(selector)];
                return cards.length !== mounted.length || cards.some((card, i) =>
                  card !== mounted[i] || card.getAttribute('data-id') !== identities.get(card));
              },
              close: () => observer.disconnect()};
    }''', contract.message)


def window_facts(timeline, contract, *, nodes=None, text=None, expected=None, identity_guard=None):
    return timeline.evaluate('''(root,c)=>{
      const visible=n=>{const r=n.getBoundingClientRect(),s=getComputedStyle(n);
        return r.width>0&&r.height>0&&s.visibility!=='hidden'&&s.display!=='none'};
      const content=[...root.querySelectorAll('.scrollListContent')];
      const sequence=content.length===1?content[0]:null;
      const items=sequence?[...sequence.children].filter(n=>n.matches('.item')):[];
      const validLeafDay=(''' + VALID_LEAF_DAY_JS + ''');
      const isDay=n=>n.matches(c.day)&&(!c.leafDay||!n.matches(c.leafDay)||validLeafDay(n,c.message));
      const isData=n=>n.matches('.messageWrapper')||isDay(n);
      const spacer=n=>n.matches('div.spacer')&&n.children.length===0&&!n.textContent.trim()&&
        n.parentElement===items.at(-1)&&n===n.parentElement.lastElementChild&&
        n.previousElementSibling?.matches('.block')&&n.previousElementSibling.querySelectorAll('.messageWrapper').length===1;
      const unread=n=>{
        if(!n.matches('div.unreadSeparator')||n.children.length!==0||
           n.textContent.trim()!=='Новые сообщения'||!n.parentElement?.matches('.item')||
           n.parentElement.parentElement!==sequence)return false;
        const next=n.nextElementSibling;
        // Previously observed form: the marker directly precedes its block.
        if(next?.matches('.block')&&next.querySelectorAll('.messageWrapper').length===1)return true;
        // Run111: first unread marker, one day capsule, then one ordinary card.
        // Do not skip arbitrary neighbours or recursively search for a block.
        const item=n.parentElement,day=next,block=day?.nextElementSibling;
        return n.matches('.unreadSeparator--first')&&item.matches('div.item')&&
          item.children.length===3&&item.firstElementChild===n&&
          day?.matches('div.capsuleSeparator')&&day.children.length===1&&
          ![...day.childNodes].some(x=>x.nodeType===3&&x.textContent.trim())&&
          day.firstElementChild.matches('span.capsule')&&day.firstElementChild.matches(c.day)&&
          day.firstElementChild.children.length===0&&!!day.firstElementChild.textContent.trim()&&
          block?.matches('div.block[role="listitem"]')&&block.children.length===1&&
          block.firstElementChild.matches('.messageWrapper')&&
          block.querySelectorAll('.messageWrapper').length===1&&block.querySelectorAll(c.message).length===1;
      };
      const aux=n=>spacer(n)||unread(n)||((n.matches('.loader,.messageControls')&&!n.textContent.trim())&&
        !n.querySelector('.messageWrapper,'+c.day+',.bubbleContent,img,video,audio'));
      const branch=n=>isData(n)||aux(n)||(!n.matches('.spacer')&&
        ![...n.childNodes].some(x=>x.nodeType===3&&x.textContent.trim())&&n.children.length>0&&[...n.children].every(branch));
      const first=[...(sequence?.querySelectorAll('.messageWrapper,'+c.day)||[])][0];
      const loading=[...root.querySelectorAll('[aria-busy="true"],.loader,.spinner,.skeleton')].filter(n=>!n.closest('.messageWrapper')&&visible(n));
      const older=n=>!!(first&&n.closest('.loader')&&aux(n.closest('.loader'))&&(n.compareDocumentPosition(first)&Node.DOCUMENT_POSITION_FOLLOWING));
      const last=items.at(-1),r=root.getBoundingClientRect(),q=last?.getBoundingClientRect();
      const lastMessage=last?.querySelector('.messageWrapper'),messageRect=lastMessage?.getBoundingClientRect();
      const endGap=sequence&&last?sequence.getBoundingClientRect().bottom-last.getBoundingClientRect().bottom:null;
      const facts={indices:items.map(n=>n.getAttribute('data-index')),
        unknown_children:sequence?[...sequence.children].filter(n=>!n.matches('.item')&&!aux(n)).length:0,
        unknown_branches:items.filter(n=>!branch(n)).length,
        unknown_indices:items.filter(n=>!branch(n)).map(n=>n.getAttribute('data-index')),
        misplaced_days:[...root.querySelectorAll(c.day)].filter(n=>n.closest('.messageWrapper')).length,
        unplaced:[...root.querySelectorAll(c.message+','+c.day)].filter(n=>{const i=n.closest('.item');return !i||i.parentElement!==sequence}).length,
        kinds:items.map(n=>({cards:n.querySelectorAll(c.message).length,
          raw:n.querySelectorAll('.messageWrapper').length,days:n.querySelectorAll(c.day).length})),
        control_markup:[...root.querySelectorAll('.messageWrapper')].filter(n=>!n.matches(c.message)).map(n=>n.outerHTML),
        days:items.flatMap(n=>[...n.querySelectorAll(c.day)].map(d=>d.innerText)),
        busy:root.getAttribute('aria-busy')==='true'||loading.some(n=>!older(n)),
        older_loading:loading.some(older),
        sequence_count:content.length,
        top:root.scrollTop,height:root.scrollHeight,viewport:root.clientHeight,
        end_gap:endGap,last_bottom:q?.bottom??null,view_bottom:Math.min(innerHeight,r.bottom),
        end_distance:root.scrollHeight-root.clientHeight-Math.max(0,root.scrollTop),
        direction:getComputedStyle(root).flexDirection,
        bottom_aligned:!!sequence?.matches('.scrollListContent--bottom'),
        terminal:!!(sequence?.matches('.scrollListContent--bottom')&&last&&q&&
          last.querySelectorAll('.messageWrapper').length===1&&Math.abs(endGap)<2&&
          lastMessage&&visible(lastMessage)&&messageRect.bottom>Math.max(0,r.top)&&messageRect.top<Math.min(innerHeight,r.bottom)&&
          messageRect.right>Math.max(0,r.left)&&messageRect.left<Math.min(innerWidth,r.right)&&
          q.bottom<=Math.min(innerHeight,r.bottom)+2&&q.bottom>=r.top&&
          root.scrollHeight-root.clientHeight-Math.max(0,root.scrollTop)<2)};
      if(c.check){
        const current=[...root.querySelectorAll(c.day+','+c.message)];
        const structure=Object.fromEntries(c.keys.map(k=>[k,facts[k]]));
        facts.identity_changed=!!c.identityGuard&&c.identityGuard.changed(root,true);
        facts.valid=!facts.identity_changed&&current.length===c.nodes.length&&current.every((n,i)=>n===c.nodes[i])&&
          root.innerText===c.text&&JSON.stringify(structure)===JSON.stringify(c.expected)&&
          JSON.stringify(facts.control_markup)===JSON.stringify(c.markup);
      }
      return facts;
    }''',dict(message=contract.message,day=contract.day,
              leafDay=leaf_day_selector(contract),
              check=nodes is not None,nodes=nodes,text=text,identityGuard=identity_guard,
              keys=STRUCTURE_KEYS,expected=None if expected is None else {k:expected[k] for k in STRUCTURE_KEYS},
              markup=None if expected is None else expected['control_markup']))


class PeriodProof:
    """Connected, ordered windows plus actual day/time boundaries.

    Window indices are local integrity evidence, never cross-window identities.
    Only fresh full message keys establish overlap across virtualization/restart.
    """
    def __init__(self, period, offset, snapshot=None):
        self.period=period;self.offset=offset
        self.chain=[];self.times={};self.days=set();self.generation=0
        self.end_at=None
        if snapshot:
            self.chain=list(snapshot['chain']);self.times=dict(snapshot['times'])
            self.days=set(snapshot['days']);self.generation=snapshot['generation']
            self.end_at=snapshot.get('end_at')

    def prepare(self,*args,**kwargs):
        candidate=PeriodProof(self.period,self.offset,self.snapshot())
        complete=candidate._advance(*args,**kwargs)
        return candidate,complete

    def accept(self,*args,**kwargs):
        candidate,complete=self.prepare(*args,**kwargs)
        for name in ('chain','times','days','generation','end_at'):setattr(self,name,getattr(candidate,name))
        return complete

    def _advance(self, entries, days, *, stable, busy, indices, known_items=True, end_at=None):
        if not stable:raise HistoryGap('window_changed_during_reading')
        if busy:raise HistoryGap('history_loading_not_finished')
        if not known_items:raise HistoryGap('unknown_history_item')
        try:
            values=[int(i) for i in indices]
            if not values or any(str(n)!=str(raw) for n,raw in zip(values,indices)):
                raise ValueError()
            if any(b!=a+1 for a,b in zip(values,values[1:])):raise ValueError()
        except (ValueError,TypeError):raise HistoryGap('history_item_gap') from None
        ids=[e['key'] for e in entries]
        if len(ids)!=len(set(ids)):raise HistoryGap('duplicate_identity_in_window')
        instants=[datetime.fromisoformat(e['instant']) for e in entries]
        if any(b<a for a,b in zip(instants,instants[1:])):raise HistoryGap('message_order_unconfirmed')
        if not ids:raise HistoryGap('empty_history_without_identity_anchors')
        previous=list(self.chain)
        if previous:
            shared=set(previous)&set(ids)
            if not shared:raise HistoryGap('window_overlap_missing')
            if [k for k in previous if k in shared]!=[k for k in ids if k in shared]:
                raise HistoryGap('window_overlap_reordered')
            # Neither window may insert unseen cards between shared anchors.
            a,b=next(i for i,k in enumerate(previous) if k in shared),max(i for i,k in enumerate(previous) if k in shared)
            x,y=next(i for i,k in enumerate(ids) if k in shared),max(i for i,k in enumerate(ids) if k in shared)
            if a and x or b<len(previous)-1 and y<len(ids)-1:
                raise HistoryGap('window_overlap_changed')
            if previous[a:b+1]!=ids[x:y+1]:raise HistoryGap('window_overlap_changed')
            prefix=ids[:x];suffix=ids[y+1:]
            if set(prefix+suffix)&set(previous):raise HistoryGap('window_overlap_ambiguous')
            self.chain=prefix+previous+suffix
            if prefix:self.generation+=1  # Backward traversal extended its durable frontier.
        else:
            self.chain=ids;self.generation=1
        for e in entries:
            old=self.times.get(e['key'])
            if old is not None and old!=e['instant']:raise HistoryGap('message_time_changed_between_windows')
            self.times[e['key']]=e['instant']
        self.days.update(d.isoformat() for d in days)
        if end_at is not None:self.end_at=end_at.isoformat()
        return self.complete()

    def complete(self):
        if not self.chain:return False
        a,b=self.period.requested_from,self.period.requested_to
        first=min(datetime.fromisoformat(t) for t in self.times.values())
        last=max(datetime.fromisoformat(t) for t in self.times.values())
        start_day=a.astimezone(self.offset).date()
        end_local=b.astimezone(self.offset)
        # An observed day separator begins that day. Missing empty-day labels
        # are bracketed by the connected neighbouring nonempty days instead.
        lower=first<a or any(datetime.fromisoformat(d).date()<start_day for d in self.days)
        upper=last>=b or any(datetime.fromisoformat(d).date()>=end_local.date()
                            and (end_local.time().isoformat()=='00:00:00' or datetime.fromisoformat(d).date()>end_local.date())
                            for d in self.days)
        if not upper and self.end_at is not None:
            upper=datetime.fromisoformat(self.end_at)>=b
        if not any(a<=datetime.fromisoformat(t)<b for t in self.times.values()):
            # Empty intervals have no read message of their own to anchor the
            # date labels. Both temporal sides need fresh supported identities;
            # only the current day's observed UI end can replace the upper ID.
            lower=first<a;upper=last>=b
            if not upper and self.end_at is not None:
                end=datetime.fromisoformat(self.end_at)
                upper=(end>=b and end.astimezone(self.offset).date()==
                    (b-timedelta(microseconds=1)).astimezone(self.offset).date())
        return lower and upper

    def snapshot(self):
        return dict(chain=list(self.chain),times=dict(self.times),days=sorted(self.days),generation=self.generation,end_at=self.end_at)


def read_observed(adapter, budget, *, checkpoint=None, record=lambda value:None):
    """The same native reader, widened only for non-persisted boundary anchors."""
    from .refresh_diagnostic import history_window_shape, DiagnosticStop
    from .card_failures import CardFailures, CardProblem
    from .max_browser import parse_day
    from .service_events import classify_control
    wanted=adapter.period
    proof=PeriodProof(wanted,adapter.offset,(checkpoint or {}).get('proof'))
    original_period=adapter.period
    missing=object()
    hook_names=('period_evidence','window_facts','window_selection','observation_author_needed',
        'window_observer','window_validator','window_committer','before_window','identity_observer',
        'prepare_window_commit','emit_window_commits','card_failures','window_identity_changed')
    previous_hooks={name:getattr(adapter,name,missing) for name in hook_names}
    adapter.period=RequestedPeriod('1970-01-01T00:00:00Z','2100-01-01T00:00:00Z')
    adapter.period_evidence=True
    adapter.card_failures=CardFailures(adapter,wanted)
    adapter.window_facts=lambda timeline:window_facts(timeline,adapter.contract)
    pending=[];completed=[False]
    candidate=[None]
    resume_key=(checkpoint or {}).get('position',{}).get('key')
    first_window=[True]
    start_day=wanted.requested_from.astimezone(adapter.offset).date()
    end_day=(wanted.requested_to-timedelta(microseconds=1)).astimezone(adapter.offset).date()
    adapter.observation_author_needed=lambda instant:wanted.requested_from<=instant<wanted.requested_to
    def select_window(nodes):
        """Reuse the reader on requested days and two supported date anchors.

        Unrelated mounted days must not make their text/quote parser a
        prerequisite of the selected interval. Dates come from real separators;
        outside candidates never become successful selected observations.
        """
        from .own_text_check import own_reading
        from .ui_recovery import UIFieldUnavailable
        from .experiment import ExperimentError
        day=None;raw=None;cards=[]
        for i,node in enumerate(nodes):
            adapter._budget()
            if node.evaluate('(n,s)=>n.matches(s)',adapter.contract.day):
                raw=node.inner_text();day=parse_day(raw,adapter.clock().astimezone(adapter.offset),adapter.contract.calendar_year)
            else:
                if day is None:raise HistoryGap('day_separator_required')
                cards.append((i,node,day,raw))
        selected={i for i,n,d,r in cards if start_day<=d<=end_day}
        if resume_key is not None:
            # Time is only an addressed lookup hint. The reader still copies a
            # fresh full key; first-return and overlap require the exact ID.
            hint=datetime.fromisoformat(checkpoint['position']['instant'])
            for i,node,day,raw in cards:
                if day!=hint.astimezone(adapter.offset).date():continue
                try:
                    own_reading(node,allow_opaque_attachment=True)
                    _,local=adapter._message_time(node,day,adapter._clock_text(node,day,raw),raw)
                except (UIFieldUnavailable,ExperimentError):continue
                if local.replace(tzinfo=adapter.offset).astimezone(UTC)==hint:selected.add(i)
        before=[v for v in cards if v[2]<start_day];after=[v for v in cards if v[2]>end_day]
        # Navigation outside the selected days is not claimed as covered history.
        current_empty_end=(before and end_day==adapter.clock().astimezone(adapter.offset).date() and
            getattr(adapter,'latest_prepared',False) and window_facts(adapter._timeline(),adapter.contract)['terminal'])
        if not selected and not (before and after) and not current_empty_end:return set()
        for candidates in (reversed(before),iter(after)):
            for i,node,day,raw in candidates:
                try:
                    own_reading(node,allow_opaque_attachment=True)
                    adapter._message_time(node,day,adapter._clock_text(node,day,raw),raw)
                except (UIFieldUnavailable,ExperimentError):continue
                selected.add(i);break
        return selected
    adapter.window_selection=select_window
    def window(value):
        candidate[0]=None
        shape=history_window_shape(adapter._timeline(),adapter.contract)
        facts=value['facts_after']
        # Classify the EXACT inputs that the final atomic DOM check compares.
        # A separate shape read alone cannot bind classification across redraws.
        controls_known=all(classify_control(markup)['kind']=='service_event' for markup in facts['control_markup'])
        known=(controls_known and shape['unknown']==0 and facts['sequence_count']==1 and facts['unplaced']==0 and
               not any(facts[k] for k in ('unknown_children','unknown_branches','misplaced_days')) and
               all((k['cards']+k['days']>0 or k['raw']) and max(k.values())<=1 for k in facts['kinds']))
        entries=value['entries']
        if not value['stable']:return None  # Existing read_pass rescans a moving window.
        if facts['busy']:return 'rescan_window'
        if first_window[0] and resume_key is not None and resume_key not in {e['key'] for e in entries}:
            raise HistoryGap('checkpoint_not_found_in_return_window')
        if not entries:return None  # Navigation/no usable anchors is never complete.
        days=[parse_day(raw,adapter.clock().astimezone(adapter.offset),adapter.contract.calendar_year) for raw in facts['days']]
        relevant=lambda f:{k:f[k] for k in STRUCTURE_KEYS}
        if relevant(value['facts_before'])!=relevant(facts):return 'rescan_window'
        # Prepare plain evidence only. The reader must perform its final atomic
        # DOM check before any frontier/day/end/return-state can be committed.
        candidate[0]=dict(entries=entries,days=days,known=known)

    def commit(value,facts):
        nonlocal proof
        data=candidate[0]
        if data is None:return None
        end_at=adapter.clock() if facts['terminal'] and getattr(adapter,'latest_prepared',False) else None
        draft,complete=proof.prepare(data['entries'],data['days'],stable=True,
            busy=facts['busy'],indices=facts['indices'],known_items=data['known'],end_at=end_at)
        # A leading loader concerns older history, not the cached span between
        # fresh IDs. It cannot close the requested interval until THIS window
        # also contains a confirmed message before its lower boundary.
        if facts['older_loading'] and not any(datetime.fromisoformat(e['instant'])<wanted.requested_from for e in data['entries']):complete=False
        proof=draft;first_window[0]=False
        value['proof_committed']=True
        position=dict(key=proof.chain[0],instant=proof.times[proof.chain[0]])
        if not adapter.card_failures.has_gap:
            pending.append(Batch(checkpoint=dict(position=position,proof=proof.snapshot())))
        record(dict(stage='observed_window',complete=complete and not adapter.card_failures.has_gap,entries=len(data['entries']),generation=proof.generation,
                    facts={k:v for k,v in facts.items() if k!='control_markup'},entries_details=data['entries'],proof=proof.snapshot(),**budget.values()))
        if complete:
            completed[0]=True
            return 'observed_period_partial' if adapter.card_failures.has_gap else 'observed_period_complete'
    def prepare_commit(timeline,facts):
        # Native copy/hover can move the viewport away from the prepared UI end.
        # Restore only an end actually observed at this window's start. The same
        # node/text/structure/identity checks still run AFTER this UI input;
        # a redraw, loader, hidden tail or unexpected item cannot commit proof.
        if getattr(adapter,'latest_prepared',False) and facts['terminal']:
            adapter._scroll(timeline,newest=True)
    adapter.prepare_window_commit=prepare_commit
    adapter.emit_window_commits=True
    adapter.window_observer=window
    identity_guard=None

    def close_identity_guard():
        nonlocal identity_guard
        if identity_guard is not None:
            from playwright.sync_api import Error
            # The page or JS context can already have closed on cancellation.
            with suppress(Error):
                identity_guard.evaluate('guard => guard.close()')
            with suppress(Error):
                identity_guard.dispose()
            identity_guard=None

    adapter.window_identity_changed=lambda timeline:timeline.evaluate(
        '(root, guard) => guard.changed(root)', identity_guard)
    adapter.window_validator=lambda timeline,nodes,text,facts:window_facts(
        timeline,adapter.contract,nodes=nodes,text=text,expected=facts,identity_guard=identity_guard)
    adapter.window_committer=commit

    def before_window(timeline):
        nonlocal identity_guard
        close_identity_guard()
        while True:
            facts=window_facts(timeline,adapter.contract)
            if any(facts[k] for k in ('unknown_children','unknown_branches','misplaced_days')):
                error=HistoryGap('unknown_history_item')
                # Reuse the bounded, sanitized private capture for the EXACT
                # rejected item; a whole-page prefix can omit a virtual tail.
                from .diagnostic_trace import failure_scope
                with failure_scope(adapter.diagnostics,error):
                    indices=[raw for raw in facts['unknown_indices'] if isinstance(raw,str) and raw.isdecimal() and str(int(raw))==raw]
                    selector=','.join(adapter.contract.timeline+' .scrollListContent > .item[data-index="'+raw+'"]' for raw in indices[:8])
                    if selector:
                        try:adapter.diagnostics.history_state('unknown_history_branch',adapter.page,selector,count_at_failure=facts['unknown_branches'])
                        except Exception as diagnostic_error:
                            from .diagnostic_file import observe_failed_open, remember_diagnostic_failure
                            observe_failed_open(diagnostic_error, adapter.diagnostics.directory)
                            remember_diagnostic_failure(error, diagnostic_error)
                raise error
            if not facts['busy']:break
            budget.check(counters=False)
            adapter.page.wait_for_timeout(budget.ms(50))
        identity_guard=observe_card_identity(timeline,adapter.contract)
    adapter.before_window=before_window
    traversal=[0];traversed=set()
    def identity(key):
        if key in traversed:return
        traversed.add(key)
        traversal[0]+=1
        if budget.telemetry:
            budget.telemetry.emit('point','progress','history_traversal',state=dict(traversal_count=traversal[0]))
    adapter.identity_observer=identity
    try:
        record(dict(stage='observed_start',facts={k:v for k,v in window_facts(adapter._timeline(),adapter.contract).items() if k!='control_markup'}))
        from .max_browser import WindowValidated
        for observation in adapter.read_pass(1,prepare_newest=False):
            while pending:yield pending.pop(0)
            if isinstance(observation,WindowValidated):continue
            if isinstance(observation,CardProblem):
                if observation.value['result']!='outside':
                    yield Batch(card_problems=(observation.value,))
                continue
            local=datetime.fromisoformat(observation.message_time.value)
            moment=local.replace(tzinfo=adapter.offset).astimezone(UTC)
            if wanted.requested_from<=moment<wanted.requested_to:
                # Saving a card is not validation of its containing window.
                # Only commit() publishes a resumable proof/position pair.
                yield Batch((observation,))
        while pending:yield pending.pop(0)
        if completed[0]:
            if not adapter.card_failures.has_gap:
                yield Batch(checked=((wanted.requested_from,wanted.requested_to),))
        else:raise DiagnosticStop('period_boundary_not_observed')
    finally:
        close_identity_guard()
        adapter.period=original_period
        for name,value in previous_hooks.items():
            if value is missing:delattr(adapter,name)
            else:setattr(adapter,name,value)

"""Evidence for a bounded interval in MAX's *available UI history*.

Reuses BrowserAdapter.read_pass. No database-size/quiet-scroll authority, no
claim about messages the server did not expose to the interface.
"""
from datetime import UTC, datetime

from .message_refresh import Batch
from .storage import RequestedPeriod


class HistoryGap(ValueError):
    pass


def window_facts(timeline, contract):
    return timeline.evaluate('''(root,c)=>{
      const visible=n=>{const r=n.getBoundingClientRect(),s=getComputedStyle(n);
        return r.width>0&&r.height>0&&s.visibility!=='hidden'&&s.display!=='none'};
      const content=[...root.querySelectorAll('.scrollListContent')];
      const sequence=content.length===1?content[0]:null;
      const items=sequence?[...sequence.children].filter(n=>n.matches('.item')):[];
      const last=items.at(-1),r=root.getBoundingClientRect(),q=last?.getBoundingClientRect();
      const endGap=sequence&&last?sequence.getBoundingClientRect().bottom-last.getBoundingClientRect().bottom:null;
      return {indices:items.map(n=>n.getAttribute('data-index')),
        unplaced:[...root.querySelectorAll(c.message+','+c.day)].filter(n=>{const i=n.closest('.item');return !i||i.parentElement!==sequence}).length,
        kinds:items.map(n=>({cards:n.querySelectorAll(c.message).length,
          raw:n.querySelectorAll('.messageWrapper').length,days:n.querySelectorAll(c.day).length})),
        days:items.flatMap(n=>[...n.querySelectorAll(c.day)].map(d=>d.innerText)),
        busy:root.getAttribute('aria-busy')==='true'||[...root.querySelectorAll('[aria-busy="true"],.loader,.spinner,.skeleton')].some(n=>!n.closest('.messageWrapper')&&visible(n)),
        sequence_count:content.length,
        top:root.scrollTop,height:root.scrollHeight,viewport:root.clientHeight,
        end_gap:endGap,last_bottom:q?.bottom??null,view_bottom:Math.min(innerHeight,r.bottom),
        end_distance:root.scrollHeight-root.clientHeight-Math.max(0,root.scrollTop),
        direction:getComputedStyle(root).flexDirection,
        bottom_aligned:!!sequence?.matches('.scrollListContent--bottom'),
        terminal:!!(sequence?.matches('.scrollListContent--bottom')&&last&&q&&
          last.querySelectorAll('.messageWrapper').length===1&&Math.abs(endGap)<2&&
          q.bottom<=Math.min(innerHeight,r.bottom)+2&&q.bottom>=r.top&&
          root.scrollHeight-root.clientHeight-Math.max(0,root.scrollTop)<2)};
    }''',dict(message=contract.message,day=contract.day))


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

    def accept(self, entries, days, *, stable, busy, indices, known_items=True, end_at=None):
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
        return lower and upper

    def snapshot(self):
        return dict(chain=self.chain,times=self.times,days=sorted(self.days),generation=self.generation,end_at=self.end_at)


def read_observed(adapter, budget, *, checkpoint=None, record=lambda value:None):
    """The same native reader, widened only for non-persisted boundary anchors."""
    from .refresh_diagnostic import history_window_shape, DiagnosticStop
    from .max_browser import parse_day
    wanted=adapter.period
    proof=PeriodProof(wanted,adapter.offset,(checkpoint or {}).get('proof'))
    original_period=adapter.period
    adapter.period=RequestedPeriod('1970-01-01T00:00:00Z','2100-01-01T00:00:00Z')
    adapter.period_evidence=True
    adapter.window_facts=lambda timeline:window_facts(timeline,adapter.contract)
    pending=[];completed=[False]
    resume_key=(checkpoint or {}).get('position',{}).get('key')
    first_window=[True]
    def window(value):
        shape=history_window_shape(adapter._timeline(),adapter.contract)
        facts=value['facts_after']
        known=(shape['unknown']==0 and facts['sequence_count']==1 and facts['unplaced']==0 and
               all((k['cards']+k['days']>0 or k['raw']) and max(k.values())<=1 for k in facts['kinds']))
        entries=value['entries']
        if not value['stable']:return None  # Existing read_pass rescans a moving window.
        if facts['busy']:return 'rescan_window'
        if first_window[0] and resume_key is not None and resume_key not in {e['key'] for e in entries}:
            raise HistoryGap('checkpoint_not_found_in_return_window')
        first_window[0]=False
        days=[parse_day(raw,adapter.clock().astimezone(adapter.offset),adapter.contract.calendar_year) for raw in facts['days']]
        relevant=lambda f:{k:f[k] for k in ('indices','kinds','days','busy','sequence_count','unplaced')}
        if relevant(value['facts_before'])!=relevant(facts):return 'rescan_window'
        end_at=adapter.clock() if facts['terminal'] and getattr(adapter,'latest_prepared',False) else None
        complete=proof.accept(entries,days,stable=relevant(value['facts_before'])==relevant(facts),
            busy=facts['busy'],indices=facts['indices'],known_items=known,end_at=end_at)
        position=dict(key=proof.chain[0],instant=proof.times[proof.chain[0]])
        pending.append(Batch(checkpoint=dict(position=position,proof=proof.snapshot())))
        record(dict(stage='observed_window',complete=complete,entries=len(entries),generation=proof.generation,
                    facts=facts,entries_details=entries,proof=proof.snapshot(),**budget.values()))
        if complete:
            completed[0]=True
            return 'observed_period_complete'
    adapter.window_observer=window
    def before_window(timeline):
        while window_facts(timeline,adapter.contract)['busy']:
            budget.check(counters=False)
            adapter.page.wait_for_timeout(budget.ms(50))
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
        record(dict(stage='observed_start',facts=window_facts(adapter._timeline(),adapter.contract)))
        for observation in adapter.read_pass(1,prepare_newest=False):
            while pending:yield pending.pop(0)
            local=datetime.fromisoformat(observation.message_time.value)
            moment=local.replace(tzinfo=adapter.offset).astimezone(UTC)
            if wanted.requested_from<=moment<wanted.requested_to:
                position=dict(key=observation.key.source_message_id,instant=moment.isoformat())
                yield Batch((observation,),checkpoint=dict(position=position,proof=proof.snapshot()))
        while pending:yield pending.pop(0)
        if completed[0]:yield Batch(checked=((wanted.requested_from,wanted.requested_to),))
        else:raise DiagnosticStop('period_boundary_not_observed')
    finally:
        adapter.period=original_period

from datetime import datetime,timezone,timedelta
import pytest
from max_logistics_collector.observed_history import PeriodProof,HistoryGap
from max_logistics_collector.storage import RequestedPeriod

ZONE=timezone(timedelta(hours=3))
PERIOD=RequestedPeriod('2026-11-13T10:00+03:00','2026-11-13T12:00+03:00')

def entries(*values):return [dict(key=k,instant='2026-11-'+v+':00+03:00') for k,v in values]
def accept(p,e,days=(),**kw):
    args=dict(stable=True,busy=False,indices=[str(i) for i in range(len(e))]);args.update(kw)
    return p.accept(e,[datetime.fromisoformat(d).date() for d in days],**args)

def test_connected_windows_time_boundaries_and_snapshot_resume():
    p=PeriodProof(PERIOD,ZONE)
    assert not accept(p,entries(('C','13T11:08'),('D','13T12:03')),['2026-11-13'])
    # Without that start guide a virtual middle window has no lower authority.
    p=PeriodProof(PERIOD,ZONE)
    assert not accept(p,entries(('C','13T11:08'),('D','13T12:03')))
    q=PeriodProof(PERIOD,ZONE,p.snapshot())
    assert accept(q,entries(('A','13T09:58'),('B','13T10:02'),('C','13T11:08')))
    assert q.chain==['A','B','C','D'] and q.generation==2
    assert accept(q,entries(('A','13T09:58'),('B','13T10:02'),('C','13T11:08')))
    assert q.generation==2

def test_empty_day_bracketed_by_actual_neighbouring_days():
    p=PeriodProof(RequestedPeriod('2026-11-13T00:00+03:00','2026-11-14T00:00+03:00'),ZONE)
    assert accept(p,entries(('A','12T19:00'),('B','14T09:00')),['2026-11-12','2026-11-14'])

@pytest.mark.parametrize('side',['before','after'])
def test_empty_day_labels_do_not_replace_a_missing_fresh_identity(side):
    p=PeriodProof(RequestedPeriod('2026-11-13T00:00+03:00','2026-11-14T00:00+03:00'),ZONE)
    values=entries(('A','12T19:00')) if side=='after' else entries(('B','14T09:00'))
    assert not accept(p,values,['2026-11-12','2026-11-14'])

@pytest.mark.parametrize('change,reason',[
    ({'indices':['10','12']},'history_item_gap'),
    ({'indices':[None,'12']},'history_item_gap'),
    ({'stable':False},'window_changed'),
    ({'busy':True},'loading_not_finished'),
    ({'known_items':False},'unknown_history_item'),
])
def test_bad_window_never_confirms_coverage(change,reason):
    p=PeriodProof(PERIOD,ZONE)
    with pytest.raises(HistoryGap,match=reason):accept(p,entries(('A','13T09:00'),('B','13T12:03')),**change)
    assert not p.complete()

def test_gap_between_windows_and_changed_overlap():
    p=PeriodProof(PERIOD,ZONE);accept(p,entries(('C','13T11:08'),('D','13T12:03')))
    with pytest.raises(HistoryGap,match='overlap_missing'):accept(p,entries(('A','13T09:00'),('B','13T10:02')))
    assert not p.complete()

def test_rejected_candidate_and_snapshot_never_mutate_accepted_frontier():
    p=PeriodProof(PERIOD,ZONE);accept(p,entries(('C','13T11:08'),('D','13T12:03')))
    before=p.snapshot()
    with pytest.raises(HistoryGap,match='message_time_changed'):
        accept(p,entries(('A','13T09:00'),('C','13T11:09')))
    assert p.snapshot()==before
    snapshot=p.snapshot();snapshot['chain'].clear();snapshot['times'].clear()
    assert p.snapshot()==before

def test_current_day_requires_explicit_observed_end_cutoff():
    p=PeriodProof(RequestedPeriod('2026-11-16T00:00+03:00','2026-11-16T14:00+03:00'),ZONE)
    e=entries(('Z','15T19:00'),('A','16T12:00'))
    assert not accept(p,e,['2026-11-16'])
    assert not accept(p,e,['2026-11-16'],end_at=datetime.fromisoformat('2026-11-16T13:59+03:00'))
    assert accept(p,e,['2026-11-16'],end_at=datetime.fromisoformat('2026-11-16T14:01+03:00'))

def test_one_guide_without_upper_boundary_is_not_complete():
    p=PeriodProof(PERIOD,ZONE)
    assert not accept(p,entries(('A','13T10:02'),('B','13T11:08')),['2026-11-13'])

def test_recovery_counter_only_resets_on_durable_frontier_extension():
    from max_logistics_collector.refresh_process import RecoveryCounter
    c=RecoveryCounter()
    assert c.recover() and c.recover()
    c.committed({'proof':{'generation':0}});assert c.failures==2
    c.committed({'proof':{'generation':1}});assert c.failures==0
    assert c.recover() and c.recover() and c.recover() and not c.recover()
    c.committed({'proof':{'generation':1}});assert not c.recover()

def test_two_unshared_prefixes_cannot_be_silently_merged():
    p=PeriodProof(PERIOD,ZONE);accept(p,entries(('P','13T10:05'),('A','13T11:08'),('B','13T12:03')))
    with pytest.raises(HistoryGap,match='overlap_changed'):
        accept(p,entries(('X','13T09:00'),('A','13T11:08'),('B','13T12:03')))

def test_successful_failure_capture_clears_provisional_but_preserves_nested_scope():
    import multiprocessing as mp,time
    from max_logistics_collector.diagnostic_trace import Trace,Channel,Collector
    from max_logistics_collector.refresh_process import exception_scope
    from max_logistics_collector.experiment import ExperimentError
    channel=Channel(mp.get_context('spawn'));trace=Trace(channel,time.monotonic()+10)
    observe=exception_scope(trace);collector=Collector(channel,trace.deadline)
    with observe('source_failure',{'error':ExperimentError('unconfirmed_clock')}):
        collector.poll();assert collector.capture_outcome['name']=='ExperimentError'
        with observe('source_failure',{'error':ValueError('synthetic')}):
            collector.poll();assert collector.capture_outcome['name']=='ValueError'
        collector.poll();assert collector.capture_outcome['name']=='ExperimentError'
    collector.poll();assert collector.capture_outcome is None and collector.outcome is None

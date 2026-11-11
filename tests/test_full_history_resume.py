"""Explicit continuation reuses the same Store and collector; no real MAX."""
from datetime import datetime,UTC,timedelta
from pathlib import Path
from hashlib import sha256
import json
import pytest
from tests.test_full_history import setup,scenario
from max_logistics_collector import full_history as full
from max_logistics_collector.experiment import ExperimentError
from max_logistics_collector.storage import MessageKey


def test_resume_first_interrupted_window_does_not_skip_newer_unread_card(setup,monkeypatch):
    root,browser,sha,state=setup;native=full.HistoryAdapter.read_pass
    def partial(self,number):
        for i,observation in enumerate(native(self,number),1):
            yield observation
            if i==2:raise ExperimentError('synthetic_interrupt')
    monkeypatch.setattr(full.HistoryAdapter,'read_pass',partial)
    first,before=full.execute(root,source_sha=sha,recovery_enabled=False,pass_count=1,budget_s=90,scroll_limit=12,window_wait_ms=100)
    assert first['status']=='stopped' and first['collected']==2 and not first['passes']
    old_report=(root/'full-report.json').read_bytes();old_backup=sha256((root/'final-verified.sqlite3').read_bytes()).hexdigest()
    old_info=json.loads((root/'trial.json').read_text());old_runs=list(old_info['run_ids']);cutoff=old_info['requested_to']
    monkeypatch.setattr(full.HistoryAdapter,'read_pass',native)
    report,after=full.execute(root,source_sha=sha,recovery_enabled=False,pass_count=1,budget_s=90,scroll_limit=12,window_wait_ms=100,resume=True)
    assert report['status']=='finished_bounded_unknown' and report['collected']==3 and report['existing_messages']==2
    assert report['traversal_to']==report['cutoff'] and [p['scope'] for p in report['passes']]==['older_gap','full_frozen_period']
    assert report['reuse_loaded_window'] and report['reopen_verified'] and report['browser_closed']
    assert report['sets_equal'] is None and report['coverage']=='unknown'
    assert (root/'full-report.json').read_bytes()==old_report
    assert sha256((root/'final-verified.sqlite3').read_bytes()).hexdigest()==old_backup
    info=json.loads((root/'trial.json').read_text());assert info['run_ids'][:len(old_runs)]==old_runs and info['requested_to']==cutoff
    assert after[0]['runs'][old_runs[0]]==before[0]['runs'][old_runs[0]]
    assert after[0]['observations'][old_runs[0]]==before[0]['observations'][old_runs[0]]
    assert {k.source_message_id for k in after[0]['messages']}=={'SOURCE','REPLY','DUPLICATE'}
    for key in before[0]['messages']:assert after[0]['versions'][key]==before[0]['versions'][key]
    directory=Path(report['report_file']).parent
    assert (directory/'before-continuation.sqlite3').exists() and (directory/'final-verified.sqlite3').exists()
    output,stats,sheets=full.export_trial(root,directory/'resume.xlsx',ui_zone='Europe/Moscow',expected_count=3,with_replies=True,history_report=report)
    assert len(sheets['\u0421\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u044f'])==4
    assert not stats['reply_count_complete']


def test_older_gap_then_full_scope_retains_prior_history_and_new_sources(setup,monkeypatch):
    root,browser,sha,state=setup
    p=root/'full-scope.json';settings=json.loads(p.read_text());settings['first_key']['source_message_id']='OLDER';p.write_text(json.dumps(settings))
    first,before=full.execute(root,source_sha=sha,recovery_enabled=False,pass_count=1,budget_s=90,scroll_limit=12,window_wait_ms=100)
    assert first['collected']==3 and not first['beginning_proven']
    cutoff=first['cutoff'];prior_info=json.loads((root/'trial.json').read_text());native=full.HistoryAdapter._scroll
    def scroll(self,timeline,*,newest=False):
        native(self,timeline,newest=newest)
        if newest:return
        self.page.evaluate(r"""()=>{
          if(window.olderAdded)return;window.olderAdded=true;
          const root=document.querySelector('.history .scrollListContent');
          const day=document.createElement('div');day.className='day';day.textContent='2026-10-31';
          const card=document.querySelectorAll('.history .messageWrapper')[1].cloneNode(true);
          card.querySelector('.bubbleContent > .text').textContent='Older body';
          const button=card.querySelector('.messageControls button');
          button.onclick=()=>{
            const menu=document.createElement('div');menu.role='menu';
            const b=document.createElement('button');b.textContent='\u0421\u043a\u043e\u043f\u0438\u0440\u043e\u0432\u0430\u0442\u044c \u0441\u0441\u044b\u043b\u043a\u0443 \u043d\u0430 \u0441\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u0435';
            b.onclick=async()=>{await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/OLDER');menu.remove();};
            menu.append(b);document.body.append(menu);
          };
          root.prepend(card);root.prepend(day);
        }""")
    monkeypatch.setattr(full.HistoryAdapter,'_scroll',scroll)
    report,after=full.execute(root,source_sha=sha,recovery_enabled=False,pass_count=1,budget_s=90,scroll_limit=12,window_wait_ms=100,resume=True)
    assert report['status']=='finished_bounded_unknown' and report['collected']==4
    assert [p['scope'] for p in report['passes']]==['older_gap','full_frozen_period']
    assert report['passes'][0]['count']==2 and report['passes'][1]['count']==4
    assert report['cutoff']==cutoff and datetime.fromisoformat(report['traversal_to'])<datetime.fromisoformat(cutoff)
    assert report['first_anchor_passes']==[2] and report['sets_equal'] is None
    assert report['reuse_loaded_window'] and report['reopen_verified'] and report['coverage']=='unknown'
    for run in prior_info['run_ids']:
        assert after[0]['runs'][run]==before[0]['runs'][run]
        assert after[0]['observations'][run]==before[0]['observations'][run]
    for key in before[0]['messages']:assert after[0]['versions'][key]==before[0]['versions'][key]
    assert len(after[0]['messages'])==4


def test_resume_refuses_uncertain_storage_without_new_browser(setup,monkeypatch):
    root,browser,sha,state=setup
    info=json.loads((root/'trial.json').read_text());info['run_ids']=[123];(root/'trial.json').write_text(json.dumps(info))
    (root/'full-report.json').write_text(json.dumps({'status':'stopped','storage_uncertain':True}))
    monkeypatch.setattr(full,'browser_session',lambda *a,**k:pytest.fail('browser must not open'))
    with pytest.raises(ExperimentError,match='storage_recovery_required'):
        full.execute(root,source_sha=sha,resume=True,pass_count=1)


def test_plan_uses_completed_window_boundary_not_partial_older_record(setup):
    from max_logistics_collector.history_probe import load_probe_config
    from max_logistics_collector.storage import RequestedPeriod,MessageObservation,TextReading,MessageTimeReading
    from max_logistics_collector.managed import managed_open
    root,browser,sha,state=setup
    p=root/'full-scope.json';settings=json.loads(p.read_text());settings['first_key']['source_message_id']='OLDER';p.write_text(json.dumps(settings))
    report,_=full.execute(root,source_sha=sha,recovery_enabled=False,pass_count=1,budget_s=90,scroll_limit=12,window_wait_ms=100)
    info=json.loads((root/'trial.json').read_text());config,contract,scope,offset=load_probe_config(browser)
    period=RequestedPeriod(info['requested_from'],info['requested_to'])
    with managed_open(info['storage_id'],profile_dir=root/'control') as store:
        run=store.start_run(scope,'browser',period)
        key=MessageKey('max','max_link','TEST-CHAT','PARTIAL')
        reading=MessageTimeReading('08:00','2026-10-31T08:00','minute',None)
        store.observe(run,'partial',MessageObservation(key,datetime.now(UTC),TextReading('complete','Partial next-window body'),None,reading))
        store.finish_run(run,'failed',error_code='synthetic_next_window_interrupt')
    info['run_ids'].append(run);(root/'trial.json').write_text(json.dumps(info))
    report['status']='stopped';report['collected']=4;(root/'full-report.json').write_text(json.dumps(report))
    before,traversal,previous=full.continuation_plan(root,info,offset,period)
    assert len(before['messages'])==4
    assert traversal.requested_to==datetime.fromisoformat('2026-11-01T06:01:00+00:00')
    assert traversal.requested_to>datetime.fromisoformat('2026-10-31T08:01:00+03:00')


def test_resume_reply_metadata_uses_full_scope_not_two_equal_passes():
    from max_logistics_collector.history_register import assess_reply_context,annotate_history
    from datetime import date,time
    report={'planned_passes':1,'resume':True,'cutoff':'2026-11-08T14:12:00+00:00',
      'status':'finished_bounded_unknown','reopen_verified':True,'sets_equal':None,
      'continuity_proven':True,'upper_boundary_proven':True,'first_anchor_passes':[1,2],
      'passes':[{'number':1,'scope':'older_gap','stop':'user_first_message_anchor_reached'},
                {'number':2,'scope':'full_frozen_period','stop':'user_first_message_anchor_reached'}]}
    context={'complete':True,'edges':{},'messages':{}}
    assess_reply_context(context,report)
    assert context['complete']
    book={'\u0421\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u044f':[('header',), (1,date(2026,11,1),time(9))],
          '\u041e \u0432\u044b\u0433\u0440\u0443\u0437\u043a\u0435':[('key','value')]}
    annotate_history(book,report)
    meta=dict(book['\u041e \u0432\u044b\u0433\u0440\u0443\u0437\u043a\u0435'])
    comparison=meta['\u0421\u0440\u0430\u0432\u043d\u0435\u043d\u0438\u0435 \u043f\u0440\u043e\u0445\u043e\u0434\u043e\u0432']
    assert '\u043d\u0435 \u0441\u0440\u0430\u0432\u043d\u0438\u0432\u0430\u043b\u0438\u0441\u044c' in comparison
    report['status']='stopped';report['passes']=report['passes'][:1]
    context={'complete':True,'edges':{},'messages':{}};assess_reply_context(context,report)
    assert not context['complete']
    fresh={'\u0421\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u044f':book['\u0421\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u044f'],
           '\u041e \u0432\u044b\u0433\u0440\u0443\u0437\u043a\u0435':[('key','value')]}
    annotate_history(fresh,report)
    assert '\u043d\u0435 \u0437\u0430\u0432\u0435\u0440\u0448\u0451\u043d' in dict(fresh['\u041e \u0432\u044b\u0433\u0440\u0443\u0437\u043a\u0435'])['\u0421\u0440\u0430\u0432\u043d\u0435\u043d\u0438\u0435 \u043f\u0440\u043e\u0445\u043e\u0434\u043e\u0432']


@pytest.mark.parametrize('change',['text','different_author'])
def test_resume_mismatch_preserves_exact_comparison_before_browser_close(setup,monkeypatch,change):
    root,browser,sha,state=setup
    p=root/'full-scope.json';settings=json.loads(p.read_text());settings['first_key']['source_message_id']='OLDER';p.write_text(json.dumps(settings))
    full.execute(root,source_sha=sha,recovery_enabled=False,pass_count=1,budget_s=90,scroll_limit=12,window_wait_ms=100)
    cutoff=datetime.fromisoformat(json.loads((root/'trial.json').read_text())['requested_to'])
    native=full.HistoryAdapter._copy_key;verify=full.HistoryAdapter._verify_frontier_reading;captured=[]
    def changed(self,node):
        key=native(self,node)
        if self.period.requested_to<cutoff:
            if change=='text':node.evaluate("n=>n.querySelector('.bubbleContent > .text').textContent+=' changed'")
            else:node.evaluate("n=>n.querySelector('.bubbleContent > .header .name').textContent='Different synthetic author'")
        return key
    def check(self,*args):
        try:return verify(self,*args)
        except Exception:
            files=list(self.diagnostics.directory.glob('frontier-comparison-*.json'))
            assert len(files)==1 and not self.page.is_closed()
            captured.append(json.loads(files[0].read_text()))
            raise
    monkeypatch.setattr(full.HistoryAdapter,'_copy_key',changed)
    monkeypatch.setattr(full.HistoryAdapter,'_verify_frontier_reading',check)
    report,data=full.execute(root,source_sha=sha,recovery_enabled=False,pass_count=1,budget_s=90,scroll_limit=12,window_wait_ms=100,resume=True)
    assert report['status']=='stopped' and report['error']=='frontier_reading_changed_during_link'
    assert report['browser_closed'] and report['reopen_verified'] and report['collected']==3
    assert len(captured)==1
    evidence=captured[0];assert evidence['checks']=={'connected':True,'same_day':True,'same_fields':False}
    before=evidence['before']['fields'];after=evidence['after']['fields']
    if change=='text':assert after['text']['value']==before['text']['value']+' changed'
    else:assert after['own_header']=='Different synthetic author' and after['text']==before['text']
    assert before['raw_clock_ascii']==after['raw_clock_ascii']
    assert evidence['key']['source_message_id']=='SOURCE'
    assert evidence['dom']['html'] and evidence['before']['day']==evidence['after']['day']


def test_resume_header_disappears_without_attributing_old_name(setup,monkeypatch):
    root,browser,sha,state=setup
    p=root/'full-scope.json';settings=json.loads(p.read_text());settings['first_key']['source_message_id']='OLDER';p.write_text(json.dumps(settings))
    first,before=full.execute(root,source_sha=sha,recovery_enabled=False,pass_count=1,budget_s=90,scroll_limit=12,window_wait_ms=100)
    assert not first['beginning_proven']
    settings['first_key']['source_message_id']='SOURCE';p.write_text(json.dumps(settings))
    cutoff=datetime.fromisoformat(json.loads((root/'trial.json').read_text())['requested_to'])
    native=full.HistoryAdapter._copy_key;frontier=full.HistoryAdapter.load_older_frontier;samples=[]
    def header_loss(self,node):
        key=native(self,node)
        if self.period.requested_to<cutoff:
            node.evaluate("n=>n.querySelector('.bubbleContent > .header')?.remove()")
        return key
    def capture(self,*args):
        for observation in frontier(self,*args):samples.append(observation);yield observation
    monkeypatch.setattr(full.HistoryAdapter,'_copy_key',header_loss)
    monkeypatch.setattr(full.HistoryAdapter,'load_older_frontier',capture)
    report,after=full.execute(root,source_sha=sha,recovery_enabled=False,pass_count=1,budget_s=90,scroll_limit=12,window_wait_ms=100,resume=True)
    assert report['status']=='finished_bounded_unknown' and report['reopen_verified'] and report['browser_closed']
    assert len(samples)==1 and samples[0].key.source_message_id=='SOURCE' and samples[0].author is None
    evidence=json.loads(next((Path(report['report_file']).parent/'diagnostics').glob('frontier-comparison-*.json')).read_text())
    assert evidence['decision']=='defer_author' and evidence['checks']=={'connected':True,'same_day':True,'same_fields':False}
    assert evidence['before']['fields']['own_header']=='Synthetic author' and evidence['after']['fields']['own_header'] is None
    # No clearing or reattribution of previously confirmed author/version data.
    assert len(after[0]['messages'])==3
    for key in before[0]['messages']:assert after[0]['versions'][key]==before[0]['versions'][key]

"""Small anchor windows through the existing collector; never MAX/user profiles."""
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from datetime import datetime,UTC
import json
import pytest
from tests.test_full_history import setup,scenario
from max_logistics_collector import full_history as full,addressed_history as addressed,headless_gate
from max_logistics_collector.managed import managed_open
from max_logistics_collector.history_probe import load_probe_config
from max_logistics_collector.period_trial import snapshot
from max_logistics_collector.storage import MessageKey,MessageObservation,TextReading,AuthorReading,MessageTimeReading

@pytest.fixture
def seeded(setup,monkeypatch):
    root,browser,sha,state=setup
    info=json.loads((root/'trial.json').read_text());_,_,scope,_=load_probe_config(browser)
    keys={name:MessageKey('max','max_link','TEST-CHAT',name) for name in ('SOURCE','REPLY','DUPLICATE')}
    with managed_open(info['storage_id'],profile_dir=root/'control') as store:
        run=store.start_run(scope,'browser')
        for name,body,clock in [('SOURCE','Forwarded own body','09:00'),('DUPLICATE','Reply own body','09:02')]:
            reading=MessageTimeReading(clock,'2026-11-01T'+clock,'minute',None)
            store.observe(run,name,MessageObservation(keys[name],datetime.now(UTC),TextReading('complete',body),AuthorReading('Synthetic author','message_header'),reading))
        store.finish_run(run,'succeeded',coverage_status='unknown');before=snapshot(store,[run])
    info['run_ids']=[run];(root/'trial.json').write_text(json.dumps(info))
    native=full.browser_session
    @contextmanager
    def session(*args,**kwargs):
        assert kwargs.pop('headless') is True
        with native(*args,**kwargs) as page:yield page
    monkeypatch.setattr(full,'browser_session',session)
    monkeypatch.setattr(headless_gate,'check',lambda *a,**k:{'status':'passed'})
    monkeypatch.setattr(addressed.AddressedAdapter,'_seek_newest',lambda *a:pytest.fail('must not traverse to newest'))
    plan={'expected_before':2,'windows':[{'name':'seam','from':'2026-11-01T08:59:00+03:00','to':'2026-11-01T09:03:00+03:00','entry':asdict(keys['SOURCE']),'anchors':[asdict(keys['SOURCE']),asdict(keys['DUPLICATE'])]}],
        'candidates':[{'key':asdict(keys['SOURCE']),'legacy_ref':'unknown-old-event'}]}
    return root,sha,state,plan,before,keys


def test_bounded_window_saves_new_id_same_text_distinct_id_and_reopens(seeded):
    root,sha,state,plan,before,keys=seeded
    report,after=addressed.execute(root,plan,source_sha=sha,headless_control={},budget_s=120,operation_ms=6000)
    assert report['status']=='finished_addressed_unknown' and report['browser_closed'] and report['reopen_verified']
    assert report['added_messages']==1 and report['after_count']==3 and report['windows'][0]['status']=='checked_local_window'
    assert report['copy_calls']<20 and report['candidate_checks'][0]['legacy_association']=='unconfirmed'
    assert report['candidate_checks'][0]['status']=='confirmed_current_message'
    assert after['messages'][keys['SOURCE']].current_version.text=='Forwarded own body'
    for key in before['messages']:assert after['versions'][key]==before['versions'][key]
    assert len(after['messages'])==3 and keys['REPLY'] in after['messages']
    assert state['closed'] and not state['draft_after']
    assert not any(p.name.startswith('author') for p in Path(report['report_file']).parent.rglob('*'))


def test_missing_anchor_is_unconfirmed_not_full_history_or_next_message(seeded):
    root,sha,state,plan,before,keys=seeded
    plan['windows'][0]['anchors'][1]=asdict(keys['SOURCE'])
    with pytest.raises(Exception,match='two_distinct_anchors'):
        # Rejected before browser input; report/final backup still retained.
        addressed.validate_plan(plan,before,load_probe_config(Path(json.loads((root/'trial.json').read_text())['browser_workspace']))[2],
            full.RequestedPeriod('2000-01-01T00:00:00Z','2026-12-01T00:00:00Z'),full.timedelta(hours=3))


@pytest.mark.parametrize('failed_key',['REPLY','DUPLICATE'])
def test_window_failure_does_not_promote_legacy_or_stop_next_card(seeded,monkeypatch,failed_key):
    from max_logistics_collector.ui_recovery import UIExhausted
    root,sha,state,plan,before,keys=seeded
    original=addressed.AddressedAdapter._copy_key;failed=[]
    def once(self,node):
        if self.link_handler.run_id() is not None and node.get_attribute('data-key')==failed_key and not failed:
            # Keep a known anchor available to perform the mandatory safe guard.
            failed.append(True);raise UIExhausted('copy_link',3)
        return original(self,node)
    monkeypatch.setattr(addressed.AddressedAdapter,'_copy_key',once)
    report,after=addressed.execute(root,plan,source_sha=sha,headless_control={},budget_s=120,operation_ms=6000)
    assert report['browser_closed'] and report['reopen_verified'] and report['after_count']>=2
    journal=json.loads((Path(report['report_file']).parent/'preliminary-messages.json').read_text())
    assert len(journal['records'])==1 and next(iter(journal['records'].values()))['state']=='pending'
    assert all('key' not in r for r in journal['records'].values())
    assert report['candidate_checks'] and report['candidate_checks'][0]['legacy_association']=='unconfirmed'
    assert report['windows'][0]['status']=='unconfirmed'
    assert report['windows'][0]['anchors_confirmed']==(failed_key=='REPLY')


def test_headless_gate_failure_prevents_collection_and_preserves_db(seeded,monkeypatch):
    root,sha,state,plan,before,keys=seeded
    def fail(*a,**k):raise full.ExperimentError('synthetic_gate_failure')
    monkeypatch.setattr(headless_gate,'check',fail)
    report,after=addressed.execute(root,plan,source_sha=sha,headless_control={},budget_s=120)
    assert report['status']=='stopped' and report['run_ids']==[] and report['browser_closed'] and report['reopen_verified']
    assert after==before


def test_copy_cap_stops_without_new_input_and_keeps_prior_data(seeded):
    root,sha,state,plan,before,keys=seeded
    report,after=addressed.execute(root,plan,source_sha=sha,headless_control={},budget_s=120,copy_limit=1)
    assert report['status']=='stopped' and report['error']=='addressed_copy_limit'
    assert report['copy_calls']==1 and report['browser_closed'] and report['reopen_verified']
    assert set(after['messages'])==set(before['messages'])
def test_initial_draft_stops_before_gate_navigation_or_copy(seeded,monkeypatch):
    root,sha,state,plan,before,keys=seeded;native=full.browser_session;calls=[]
    @contextmanager
    def dirty(*args,**kwargs):
        with native(*args,**kwargs) as page:
            page.locator('[data-testid=composer] [role=textbox]').evaluate("n=>n.textContent='Existing synthetic draft'")
            yield page
    monkeypatch.setattr(full,'browser_session',dirty)
    monkeypatch.setattr(headless_gate,'check',lambda *a,**k:calls.append(1))
    report,after=addressed.execute(root,plan,source_sha=sha,headless_control={},budget_s=120)
    assert report['status']=='stopped' and report['run_ids']==[] and report['browser_closed']
    assert after==before and not calls and 'copy_calls' not in report
    assert state['draft_after']=='Existing synthetic draft'


def test_removed_card_after_copy_stops_without_substitution(seeded,monkeypatch):
    root,sha,state,plan,before,keys=seeded;native=addressed.AddressedAdapter._copy_key;removed=[]
    def remove(self,node):
        key=native(self,node)
        if self.link_handler.run_id() is not None and key==keys['REPLY'] and not removed:
            removed.append(True);node.evaluate('n=>n.remove()')
        return key
    monkeypatch.setattr(addressed.AddressedAdapter,'_copy_key',remove)
    report,after=addressed.execute(root,plan,source_sha=sha,headless_control={},budget_s=120,operation_ms=6000)
    assert report['status']=='stopped' and report['error']=='frontier_reading_changed_during_link'
    assert report['browser_closed'] and report['reopen_verified'] and removed
    assert set(after['messages'])==set(before['messages'])


def test_unavailable_candidate_keeps_legacy_unknown_then_next_succeeds(seeded,monkeypatch):
    from max_logistics_collector.ui_recovery import UIExhausted
    root,sha,state,plan,before,keys=seeded;native=addressed.AddressedAdapter._copy_key
    plan['candidates'].append({'key':asdict(keys['DUPLICATE']),'legacy_ref':'second-old-event'})
    def fail(self,node):
        active=self.link_handler.run_id()
        if active is not None and self.link_handler.store.get_run(active).requested_to==full.RequestedPeriod('2000-01-01T00:00:00Z',json.loads((root/'trial.json').read_text())['requested_to']).requested_to and node.get_attribute('data-key')=='SOURCE':
            raise UIExhausted('copy_link',3)
        return native(self,node)
    monkeypatch.setattr(addressed.AddressedAdapter,'_copy_key',fail)
    report,after=addressed.execute(root,plan,source_sha=sha,headless_control={},budget_s=120,operation_ms=6000)
    assert report['status']=='finished_addressed_unknown' and report['reopen_verified']
    assert [v['status'] for v in report['candidate_checks']]==['current_target_not_confirmed','confirmed_current_message']
    assert all(v['legacy_association']=='unconfirmed' for v in report['candidate_checks'])
    assert len(after['messages'])==3


def test_final_backup_failure_retains_data_without_false_reopen(seeded,monkeypatch):
    from max_logistics_collector.managed import _ManagedStore
    root,sha,state,plan,before,keys=seeded;native=_ManagedStore.backup_to
    def fail(self,path,**kwargs):
        if Path(path).name=='final-verified.sqlite3':raise OSError('synthetic_final_backup_failure')
        return native(self,path,**kwargs)
    monkeypatch.setattr(_ManagedStore,'backup_to',fail)
    report,after=addressed.execute(root,plan,source_sha=sha,headless_control={},budget_s=120,operation_ms=6000)
    assert report['status']=='stopped' and report['stage']=='final_backup_and_reopen'
    assert report['browser_closed'] and not report['reopen_verified']
    info=json.loads((root/'trial.json').read_text())
    with managed_open(info['storage_id'],profile_dir=root/'control') as store:retained=snapshot(store,info['run_ids'])
    assert len(retained['messages'])==3 and Path(report['report_file']).parent.joinpath('before-verified.sqlite3').exists()

def test_header_loss_defers_name_on_same_freshly_confirmed_card(seeded,monkeypatch):
    root,sha,state,plan,before,keys=seeded;native=addressed.AddressedAdapter._copy_key;changed=[]
    def remove_header(self,node):
        key=native(self,node)
        if self.link_handler.run_id() is not None and key==keys['REPLY'] and not changed:
            changed.append(True);node.evaluate("n=>n.querySelector('.bubbleContent > .header').remove()")
        return key
    monkeypatch.setattr(addressed.AddressedAdapter,'_copy_key',remove_header)
    report,after=addressed.execute(root,plan,source_sha=sha,headless_control={},budget_s=120,operation_ms=6000)
    assert report['status']=='finished_addressed_unknown' and report['added_messages']==1
    assert after['messages'][keys['REPLY']].current_version.author_name is None and changed
    assert after['messages'][keys['REPLY']].current_version.text=='Reply own body'
    assert report['windows'][0]['status']=='checked_local_window' and report['reopen_verified']

def test_cached_remote_days_are_not_reread_for_addressed_window(seeded,monkeypatch):
    root,sha,state,plan,before,keys=seeded;native=full.browser_session;read=addressed.AddressedAdapter._read_card_recovering
    @contextmanager
    def cached(*args,**kwargs):
        with native(*args,**kwargs) as page:
            page.context.add_init_script("""document.addEventListener('DOMContentLoaded',()=>{
              const root=document.querySelector('.history .scrollListContent');
              const original=document.querySelectorAll('.history .messageWrapper')[1];
              const card=original.cloneNode(true);
              card.querySelector('.messageControls button').onclick=original.querySelector('.messageControls button').onclick;
              card.querySelector('.bubbleContent > .text').textContent='Outside requested day';
              card.querySelector('.meta .text').textContent='unparseable clock';
              const day=document.createElement('div');day.className='day';day.textContent='2026-04-09';
              root.prepend(card);root.prepend(day);
            });""")
            page.reload();yield page
    def fields(self,node,day,day_raw):
        assert '2026-04-09' in self._timeline().locator('.day').all_inner_texts()
        state['outside_present_during_read']=True
        assert day.month==11,'cached April message must not be extracted'
        return read(self,node,day,day_raw)
    monkeypatch.setattr(full,'browser_session',cached)
    monkeypatch.setattr(addressed.AddressedAdapter,'_read_card_recovering',fields)
    report,after=addressed.execute(root,plan,source_sha=sha,headless_control={},budget_s=120,operation_ms=6000)
    assert report['status']=='finished_addressed_unknown' and report['added_messages']==1
    assert report['windows'][0]['status']=='checked_local_window'
    assert state['outside_present_during_read']


def test_foreign_preliminary_scope_stops_classification_without_guess(seeded):
    root,sha,state,plan,before,keys=seeded
    path=root/'preliminary-messages.json'
    path.write_text(json.dumps({'records':{'legacy':{'scope':{'chat_id':'OTHER'},'state':'pending','journal_id':'legacy','failures':[]}}}))
    with pytest.raises(full.ExperimentError,match='historical_preliminary_chat_mismatch'):
        addressed.historical_controls(root)


def test_manifest_write_failure_keeps_committed_run_unverified_and_blocks_retry(seeded,monkeypatch):
    root,sha,state,plan,before,keys=seeded
    original=addressed._json;failed=[]
    def fail_once(path,value):
        if Path(path)==root/'trial.json' and not failed:
            failed.append(True);raise OSError('synthetic_manifest_write_failure')
        return original(path,value)
    monkeypatch.setattr(addressed,'_json',fail_once)
    report,after=addressed.execute(root,plan,source_sha=sha,headless_control={},budget_s=120,operation_ms=6000)
    assert failed and report['status']=='stopped' and not report['reopen_verified']
    assert report['error']=='addressed_manifest_verification_mismatch'
    disk=json.loads((root/'trial.json').read_text())
    assert not set(report['run_ids']) & set(disk['run_ids'])
    with managed_open(disk['storage_id'],profile_dir=root/'control') as store:
        retained=snapshot(store,disk['run_ids']+report['run_ids'])
    assert retained==after and retained['runs'][report['run_ids'][0]].status=='failed'
    assert retained['messages']==before['messages']
    folder=Path(report['report_file']).parent
    assert (folder/'final-verified.sqlite3').exists()
    assert json.loads((folder/'report.json').read_text())['run_ids']==report['run_ids']
    recovery=json.loads((root/'addressed-recovery-required.json').read_text())
    assert recovery['created_run_ids']==report['run_ids']
    with pytest.raises(full.ExperimentError,match='addressed_manifest_recovery_required'):
        addressed.execute(root,plan,source_sha=sha,headless_control={},budget_s=120)


def test_manifest_added_before_gate_is_preserved_without_browser_or_write(seeded,monkeypatch):
    root,sha,state,plan,before,keys=seeded;native=addressed.session_gate;added=[];browser_calls=[]
    @contextmanager
    def intervening(**kwargs):
        with native(**kwargs):
            info=json.loads((root/'trial.json').read_text())
            scope=load_probe_config(Path(info['browser_workspace']))[2]
            with managed_open(info['storage_id'],profile_dir=root/'control') as store:
                run=store.start_run(scope,'browser');store.finish_run(run,'succeeded',coverage_status='unknown')
            info['run_ids'].append(run);added.append(run)
            (root/'trial.json').write_text(json.dumps(info))
            yield
    monkeypatch.setattr(addressed,'session_gate',intervening)
    monkeypatch.setattr(full,'browser_session',lambda *a,**k:browser_calls.append(1))
    report,after=addressed.execute(root,plan,source_sha=sha,headless_control={},budget_s=120)
    assert report['status']=='stopped' and report['error']=='addressed_manifest_changed_before_lock'
    assert report['run_ids']==[] and not report['reopen_verified'] and after is None and not browser_calls
    disk=json.loads((root/'trial.json').read_text())
    assert disk['run_ids']==list(before['runs'])+added
    with managed_open(disk['storage_id'],profile_dir=root/'control') as store:
        retained=snapshot(store,disk['run_ids'])
    assert retained['messages']==before['messages'] and retained['runs'][added[0]].status=='succeeded'


def test_manifest_checked_again_after_reopen_and_elapsed_includes_finalization(seeded,monkeypatch):
    import time
    root,sha,state,plan,before,keys=seeded;native=addressed.snapshot;calls=[]
    def mutate_after_second_snapshot(store,ids):
        result=native(store,ids);calls.append(1)
        if len(calls)==3:
            # baseline, final snapshot, independent reopen snapshot
            time.sleep(.025)
            info=json.loads((root/'trial.json').read_text());info['requested_to']='2026-12-02T00:00:00+03:00'
            (root/'trial.json').write_text(json.dumps(info))
        return result
    monkeypatch.setattr(addressed,'snapshot',mutate_after_second_snapshot)
    report,after=addressed.execute(root,plan,source_sha=sha,headless_control={},budget_s=120,operation_ms=6000)
    assert len(calls)==3 and report['status']=='stopped' and not report['reopen_verified']
    assert report['error']=='addressed_manifest_verification_mismatch'
    assert report['finalization_elapsed_s']>=.025
    assert report['elapsed_s']==report['action_phase_elapsed_s']+report['finalization_elapsed_s']

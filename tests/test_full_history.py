"""Synthetic full-history orchestration; no user files, MAX or real profiles."""
from contextlib import contextmanager
from pathlib import Path
from dataclasses import replace,asdict
from datetime import datetime,UTC
import json
import pytest
from tests.test_history_reply import scenario
from max_logistics_collector import full_history as full
from max_logistics_collector.storage import open_store,MessageKey,RunScope
from max_logistics_collector.managed import bootstrap_store,managed_open
from max_logistics_collector.private_files import private_directory
from max_logistics_collector.terminal_catalog import CatalogSource,Terminal


@pytest.fixture
def setup(scenario,monkeypatch):
    probe,workspace,browser,sha,state=scenario
    private_directory(browser/'reports',exclusive=True)
    (browser/'probe-workspace.json').write_text('{"format":1,"purpose":"history-probe"}')
    source=workspace/'catalog';private_directory(source,exclusive=True)
    with open_store(source/'messages.sqlite3',create=True):pass
    sid=bootstrap_store(source/'messages.sqlite3',profile_dir=source/'control').storage_id
    (source/'trial.json').write_text(json.dumps({'storage_id':sid}))
    with managed_open(sid,profile_dir=source/'control') as store:
        store.enable_reply_authors(source/'v1.sqlite3');store.enable_terminal_catalog(source/'v2.sqlite3')
        plan=store.preview_terminal_import(CatalogSource('fixture.json','a'*64),((2,Terminal('AAA','Synthetic',None,None,'R','Region')),))
        store.apply_terminal_import(plan,confirmation=plan.digest)
    root=workspace/'full'
    full.prepare(root,browser,source,chat_id='TEST-CHAT',chat_title='TEST CHAT',entry_link='https://max.ru/c/TEST-CHAT/REPLY',first_link='https://max.ru/c/TEST-CHAT/SOURCE')
    native=probe.browser_session
    @contextmanager
    def local_session(*args,**kwargs):
        with native(*args,**kwargs) as page:
            script=r"""document.addEventListener('DOMContentLoaded',()=>{
              const root=document.querySelector('.history .scrollListContent');
              root.querySelectorAll(':scope > .day').forEach(n=>n.remove());
              const day=document.createElement('div');day.className='day';day.textContent='2026-11-01';root.prepend(day);
              document.querySelectorAll('.history .messageWrapper').forEach((c,i)=>{
                const own=c.querySelector('.bubble');
                own.querySelectorAll(':scope > .meta,:scope > .bubbleContent > .meta').forEach(n=>n.remove());
                const meta=document.createElement('div');meta.className='meta';meta.innerHTML='<span class="text">09:0'+[1,0,2][i]+'</span>';c.querySelector('.bubble').append(meta);
                if(!c.querySelector('.bubbleContent > .header')){const h=document.createElement('div');h.className='header';h.innerHTML='<span class="name">Synthetic author</span>';c.querySelector('.bubbleContent').prepend(h);}
              });
            });"""
            if state.get('textless_reply'):
                script+="document.addEventListener('DOMContentLoaded',()=>document.querySelector('.history .messageWrapper .bubbleContent > .text').remove());"
            if state.get('textless_duplicate'):
                script+="document.addEventListener('DOMContentLoaded',()=>document.querySelectorAll('.history .messageWrapper')[2].querySelector('.bubbleContent > .text').remove());"
            if state.get('outside_old_period'):
                script+="document.addEventListener('DOMContentLoaded',()=>{const d=document.createElement('div');d.className='day';d.textContent='2026-11-06';document.querySelectorAll('.history .item')[2].before(d);});"
            if state.get('excluded_wrapper'):
                script+="document.addEventListener('DOMContentLoaded',()=>{const n=document.createElement('div');n.className='messageWrapper excludedSynthetic';n.innerHTML='<div class=\"bubble\">Excluded synthetic event</div>';document.querySelector('.history .scrollListContent').append(n);});"
            if state.get('unknown_wrapper'):
                script+="document.addEventListener('DOMContentLoaded',()=>{const n=document.createElement('div');n.className='messageWrapper';n.textContent='Synthetic unsupported event';document.querySelector('.history .scrollListContent').append(n);});"
            page.context.add_init_script(script);page.reload()
            yield page
    monkeypatch.setattr(full,'browser_session',local_session)
    monkeypatch.setattr(full,'ensure_reviewed_source',lambda value:None)
    return root,browser,sha,state


@pytest.mark.parametrize('textless,duplicate',[(False,False),(True,False),(True,True)])
def test_two_independent_passes_anchor_identity_textless_and_reopen(setup,textless,duplicate):
    import hashlib
    root,browser,sha,state=setup;state['textless_reply']=textless;state['textless_duplicate']=duplicate
    report,data=full.execute(root,source_sha=sha,recovery_enabled=False,budget_s=90,scroll_limit=12,window_wait_ms=100,quiet_limit=3)
    assert report['status']=='finished_bounded_unknown' and report['sets_equal'] is True
    assert report['first_anchor_passes']==[1,2] and report['collected']==3
    assert report['enriched']==3 and report['reopen_verified'] and report['browser_closed']
    assert len(data[0]['messages'])==3 and len(data[0]['runs'])==3
    assert all(r.coverage_status=='unknown' for r in data[0]['runs'].values())
    key=MessageKey('max','max_link','TEST-CHAT','REPLY')
    assert data[1]['records'][key].current.source.source_message_id=='SOURCE'
    assert (data[0]['messages'][key].current_version.text is None)==textless
    assert state['closed'] and not state['draft_after']
    db=root/'messages.sqlite3';digest=(hashlib.sha256(db.read_bytes()).hexdigest(),db.stat().st_mtime_ns)
    path,stats,sheets=full.export_trial(root,root/'registry.xlsx',ui_zone='Europe/Moscow',expected_count=3,with_replies=True,history_report=report)
    assert stats['reply_count_complete'] is True
    assert any(row[-2]=='Ответа нет' for row in sheets['Сообщения'][1:])
    assert all('приложении' not in row[-2] for row in sheets['Сообщения'][1:])
    metadata=dict(sheets['О выгрузке'][1:])
    assert 'принимаем отсутствие пропусков как рабочее допущение' in metadata['Сравнение проходов']
    assert 'Повторная проверка в приложении' not in metadata
    assert '2000-01-01' not in metadata['Начало периода сообщений (включительно)']
    assert digest==(hashlib.sha256(db.read_bytes()).hexdigest(),db.stat().st_mtime_ns)
    info=json.loads((root/'trial.json').read_text())
    with managed_open(info['storage_id'],profile_dir=root/'control') as store:
        assert store.list_terminal_imports()[0]['source_sha256']==hashlib.sha256((root/'approved-catalog-snapshot.json').read_bytes()).hexdigest()
    with pytest.raises(Exception,match='already_started'):full.execute(root,source_sha=sha,recovery_enabled=False)


def test_partial_row_committed_before_source_failure_no_second_pass(setup,monkeypatch):
    root,browser,sha,state=setup;original=full.HistoryAdapter._copy_key;calls=[]
    def failing(self,node):
        calls.append(1)
        if len(calls)==3:raise RuntimeError('synthetic_input_unknown')
        return original(self,node)
    monkeypatch.setattr(full.HistoryAdapter,'_copy_key',failing)
    report,data=full.execute(root,source_sha=sha,recovery_enabled=False,budget_s=60,scroll_limit=12,window_wait_ms=100)
    assert report['status']=='stopped' and report['collected']==1
    assert report['passes']==[] and report['browser_closed'] and report['reopen_verified']
    assert len(data[0]['messages'])==1 and len(data[0]['runs'])==1
    assert next(iter(data[0]['runs'].values())).status=='failed'
    assert list((root/'diagnostics').glob('failure-*.txt'))


@pytest.mark.parametrize('quiet,expected',[ (1,3),(3,4) ])
def test_loading_delay_does_not_stop_after_first_quiet_window(setup,monkeypatch,quiet,expected):
    root,browser,sha,state=setup
    scope_path=root/'full-scope.json';settings=json.loads(scope_path.read_text())
    settings['first_key']['source_message_id']='NEW';scope_path.write_text(json.dumps(settings))
    original=full.HistoryAdapter._scroll
    def delayed(self,timeline,*,newest=False):
        if not newest:
            self.page.evaluate("""()=>{if(window.scheduled)return;window.scheduled=true;setTimeout(()=>{
              const c=document.querySelectorAll('.history .messageWrapper')[2].cloneNode(true);
              c.querySelector('.bubbleContent > .text').textContent='Older caption';c.querySelector('.meta > .text').textContent='08:59';
              c.querySelector('.messageControls button').onclick=()=>{
                const b=document.createElement('button');b.textContent='Скопировать ссылку на сообщение';
                b.onclick=async()=>{await navigator.clipboard.writeText('https://max.ru/c/TEST-CHAT/NEW');b.remove()};document.body.append(b);
              };document.querySelector('.history .day').after(c);
            },150);} """)
        return original(self,timeline,newest=newest)
    monkeypatch.setattr(full.HistoryAdapter,'_scroll',delayed)
    report,data=full.execute(root,source_sha=sha,recovery_enabled=False,budget_s=90,scroll_limit=20,window_wait_ms=100,quiet_limit=quiet)
    assert report['status']=='finished_bounded_unknown' and report['collected']==expected
    assert bool(report['first_anchor_passes'])==(quiet==3)
    assert report['coverage']=='unknown' and report['browser_closed']


def test_history_register_does_not_offer_nonexistent_button():
    from max_logistics_collector.history_register import assess_reply_context,annotate_history
    report={'status':'stopped','sets_equal':None,'first_anchor_passes':[],'cutoff':'2026-11-08T07:00:00+00:00'}
    ctx={'complete':True};assess_reply_context(ctx,report)
    assert not ctx['complete'] and 'приложении' not in ctx['incomplete_warning']
    book={'Сообщения':[('header',)],'О выгрузке':[('Параметр','Значение'),('Повторная проверка в приложении','not implemented')]}
    annotate_history(book,report)
    assert 'Повторная проверка в приложении' not in dict(book['О выгрузке'][1:])
    assert any('Ответы, появившиеся позднее' in str(r) for r in book['О выгрузке'])


def test_no_old_period_filter_and_same_text_different_ids(setup):
    root,browser,sha,state=setup;state['outside_old_period']=True
    report,data=full.execute(root,source_sha=sha,recovery_enabled=False,budget_s=90,scroll_limit=12,window_wait_ms=100)
    assert report['sets_equal'] and report['collected']==3
    records={k.source_message_id:m.current_version for k,m in data[0]['messages'].items()}
    assert records['DUPLICATE'].message_time_value.startswith('2026-11-06')
    assert records['DUPLICATE'].text==records['REPLY'].text


@pytest.mark.parametrize('equal,anchors,status,links_complete,expected',[
    (True,[1,2],'finished_bounded_unknown',True,True),
    (False,[1,2],'finished_bounded_unknown',True,False),
    (True,[1],'finished_bounded_unknown',True,False),
    (True,[1,2],'stopped',True,False),
    (True,[1,2],'finished_bounded_unknown',False,False),
])
def test_equal_sets_are_user_assumption_not_automatic_coverage(equal,anchors,status,links_complete,expected):
    from max_logistics_collector.history_register import assess_reply_context
    context={'complete':links_complete}
    report={'sets_equal':equal,'first_anchor_passes':anchors,'status':status,'coverage':'unknown'}
    report.update(reopen_verified=True,passes=[{'stop':'user_first_message_anchor_reached'},{'stop':'user_first_message_anchor_reached'}])
    assess_reply_context(context,report)
    assert context['complete']==expected and report['coverage']=='unknown'
    assert 'приложении' not in context['incomplete_warning']


def test_auth_interruption_stops_without_capturing_login_or_retry(setup):
    root,browser,sha,state=setup;state['auth_after_quote']=True
    report,data=full.execute(root,source_sha=sha,recovery_enabled=False,budget_s=90,scroll_limit=12,window_wait_ms=100)
    assert report['status']=='stopped' and report['auth_required'] and report['browser_closed']
    assert report['collected']==3 and report['sets_equal'] is True
    assert not list(root.rglob('*.png'))
    assert all('synthetic-auth' not in p.read_text(encoding='utf-8') for p in (root/'diagnostics').glob('*.json'))


def test_new_transition_wait_shares_global_deadline(monkeypatch):
    from types import SimpleNamespace
    from max_logistics_collector.max_browser import BrowserAdapter
    from max_logistics_collector import max_browser
    a=BrowserAdapter(None,SimpleNamespace(timeout_ms=1500),None,None,None,deadline=100,transition_wait_ms=10000)
    monkeypatch.setattr(max_browser.time,'monotonic',lambda:99.8)
    assert 0<a._transition_budget()<=201
    monkeypatch.setattr(max_browser.time,'monotonic',lambda:100)
    with pytest.raises(Exception,match='collection_deadline'):a._transition_budget()


def test_first_anchor_conflict_keeps_data_without_accepting_boundary(setup):
    root,browser,sha,state=setup
    path=root/'full-scope.json';scope=json.loads(path.read_text())
    scope['first_key']['source_message_id']='REPLY';path.write_text(json.dumps(scope))
    report,data=full.execute(root,source_sha=sha,recovery_enabled=False,budget_s=60,scroll_limit=12,window_wait_ms=100)
    assert report['status']=='stopped' and report['error']=='user_first_anchor_time_conflict'
    assert not report['first_anchor_passes'] and len(data[0]['messages'])==3


@pytest.mark.parametrize('excluded',[False,True])
def test_unclassified_card_is_not_silently_excluded(setup,excluded,monkeypatch):
    root,browser,sha,state=setup;state['excluded_wrapper' if excluded else 'unknown_wrapper']=True
    if excluded:
        original=full.load_probe_config
        def configured(*args):
            config,contract,scope,offset=original(*args)
            return config,replace(contract,message=contract.message+':not(.excludedSynthetic)'),scope,offset
        monkeypatch.setattr(full,'load_probe_config',configured)
    report,data=full.execute(root,source_sha=sha,recovery_enabled=False,budget_s=60,scroll_limit=12,window_wait_ms=100)
    assert report['status']=='stopped' and report['error']=='unclassified_message_card'
    evidence=json.loads((root/'diagnostics'/'unsupported-cards.json').read_text())
    assert evidence['count']==1 and evidence['matches']
    assert len(data[0]['messages'])==3 and report['coverage']=='unknown'


def test_checkpoint_includes_quote_observations(setup,monkeypatch):
    root,browser,sha,state=setup;monkeypatch.setattr(full,'CHECKPOINT_EVERY',3)
    report,data=full.execute(root,source_sha=sha,recovery_enabled=False,budget_s=90,scroll_limit=12,window_wait_ms=100)
    assert report['status']=='finished_bounded_unknown' and report['observations_saved']==9
    assert (root/'diagnostics'/'checkpoint-9.sqlite3').exists()
    assert json.loads((root/'diagnostics'/'checkpoint-9.json').read_text())['schema_version']==4


@pytest.mark.parametrize('fault',['backup','reopen','mismatch'])
def test_finalization_failure_cannot_leave_finished_or_false_no_answer(setup,monkeypatch,fault):
    from max_logistics_collector.managed import _ManagedStore as ManagedStore
    from max_logistics_collector.storage import StorageError
    root,browser,sha,state=setup
    original_backup=ManagedStore.backup_to;original_open=full.managed_open;original_relations=full.snapshot_relations
    calls=[]
    def backup(self,path,**kwargs):
        if Path(path).name=='final-verified.sqlite3':
            manifest=json.loads((root/'full-report.json').read_text())
            assert manifest['status']!='finished_bounded_unknown'
            if fault=='backup':raise StorageError('synthetic_final_backup_error')
        return original_backup(self,path,**kwargs)
    @contextmanager
    def opened(*args,**kwargs):
        calls.append(1)
        if fault=='reopen' and len(calls)==3:raise StorageError('synthetic_public_reopen_error')
        with original_open(*args,**kwargs) as value:yield value
    relation_calls=[]
    def relations(*args,**kwargs):
        result=original_relations(*args,**kwargs);relation_calls.append(1)
        if fault=='mismatch' and len(relation_calls)==2:result['records']={}
        return result
    monkeypatch.setattr(ManagedStore,'backup_to',backup)
    monkeypatch.setattr(full,'managed_open',opened);monkeypatch.setattr(full,'snapshot_relations',relations)
    report,data=full.execute(root,source_sha=sha,recovery_enabled=False,budget_s=90,scroll_limit=12,window_wait_ms=100)
    assert report['status']=='stopped' and not report.get('reopen_verified')
    assert report['failed_stage']=='final_backup_and_reopen' and report['browser_closed']
    assert report['storage_uncertain']==(fault!='mismatch')
    from max_logistics_collector.history_register import assess_reply_context
    context={'complete':True};assess_reply_context(context,report);assert not context['complete']


def test_unverified_reopen_cannot_approve_absence_of_replies():
    from max_logistics_collector.history_register import assess_reply_context
    report={'sets_equal':True,'first_anchor_passes':[1,2],'status':'finished_bounded_unknown','reopen_verified':False,
      'passes':[{'stop':'user_first_message_anchor_reached'}]*2}
    context={'complete':True};assess_reply_context(context,report);assert not context['complete']


def test_large_loaded_window_keeps_legacy_limit_but_allows_declared_full_budget(setup):
    import time
    from max_logistics_collector.history_probe import load_probe_config
    from max_logistics_collector.reply_author_session import NoTextNavigation
    from max_logistics_collector.reply_author import ReplyAuthorResolver
    root,browser,sha,state=setup;config,contract,scope,offset=load_probe_config(browser)
    private_directory(root/'diagnostics-test',exclusive=True)
    period=full.RequestedPeriod('2000-01-01T00:00:00+00:00','2030-01-01T00:00:00+00:00')
    with full.browser_session(browser/'browser-profile','https://web.max.ru') as page:
        page.context.add_init_script("document.addEventListener('DOMContentLoaded',()=>{for(let i=0;i<101;i++){const n=document.createElement('div');n.className='messageWrapper';n.innerHTML='<div class=\"bubble\">Extra</div>';document.querySelector('.history .scrollListContent').append(n);}});")
        adapter=full.HistoryAdapter(page,contract,scope,period,offset,expected_title=config['chat_title'],deadline=time.monotonic()+30,diagnostics=full.HistoryDiagnostics(root/'diagnostics-test'))
        with pytest.raises(Exception,match='navigation_card_limit'):
            NoTextNavigation(adapter,deadline=time.monotonic()+20).open('https://max.ru/c/TEST-CHAT/REPLY')
        adapter.card_limit=1000
        result=NoTextNavigation(adapter,deadline=time.monotonic()+20).open('https://max.ru/c/TEST-CHAT/REPLY')
        assert result['confirmed']
        node=ReplyAuthorResolver(adapter).find(MessageKey('max','max_link','TEST-CHAT','REPLY'),'Reply own body')
        assert node is not None;node.dispose()


def test_missing_source_context_cannot_approve_absence_of_replies():
    from max_logistics_collector.history_register import assess_reply_context
    report={'sets_equal':True,'first_anchor_passes':[1,2],'status':'finished_bounded_unknown','reopen_verified':True,
      'passes':[{'stop':'user_first_message_anchor_reached'}]*2}
    context={'complete':True,'edges':{'reply':'source'},'messages':{}}
    assess_reply_context(context,report)
    assert not context['complete'] and context['incomplete_warning']

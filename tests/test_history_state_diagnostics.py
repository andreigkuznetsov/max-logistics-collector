"""Private fresh structural evidence; offline DOM only, no user data/profile."""
import json
from types import SimpleNamespace
import pytest
from tests.test_message_text import page
from tests.test_full_history import setup
from tests.test_history_reply import scenario
from tests.test_preliminary_links import local
from tests.test_ui_recovery import install
from max_logistics_collector.max_browser import BrowserAdapter
from max_logistics_collector.full_history import HistoryDiagnostics
from max_logistics_collector.reply_diagnostics import ReplyDiagnostics
from max_logistics_collector.private_files import private_directory
from max_logistics_collector.experiment import ExperimentError
from max_logistics_collector.history_reply import confirm_relation
from max_logistics_collector.storage import MessageKey

SELECTOR='.history .scrollListScrollable'
HISTORY='<main><div class="openedChat"><div class="history"><div class="scrollListScrollable" role="log"><div class="messageWrapper">Synthetic</div></div></div></div></main>'
SIDEBAR='<aside><div class="scrollListScrollable">Synthetic sidebar</div></aside>'


def diagnostics(tmp_path):
 directory=tmp_path/'diagnostics';private_directory(directory,exclusive=True)
 return HistoryDiagnostics(directory)


def adapter(page,diag):
 a=BrowserAdapter.__new__(BrowserAdapter)
 a.page=SimpleNamespace(url='https://web.max.ru',locator=page.locator,evaluate=page.evaluate)
 a.contract=SimpleNamespace(timeline=SELECTOR);a.diagnostics=diag
 return a


def states(diag):
 return [json.loads(p.read_text()) for p in diag.directory.glob('history-state-*.json')]


@pytest.mark.parametrize('count',[0,1,2])
def test_failure_without_node_captures_current_dom_and_every_match(page,tmp_path,count):
 diag=diagnostics(tmp_path);page.set_content(SIDEBAR+HISTORY)
 page.set_content(SIDEBAR+HISTORY*count)
 original=ExperimentError('original transition failure')
 diag.history_selector=SELECTOR
 diag.failure('quote_transition',original,page=page,node=None)
 value=states(diag)[0]
 assert value['count']==count and len(value['matches'])==count
 assert value['global_scroll_count']==count+1
 assert value['capture_status']=='captured'
 for match in value['matches']:
  assert match['in_history'] and match['in_opened_chat'] and not match['in_aside']
  assert match['attributes']['role']=='log' and match['connected']
  assert match['ancestry'] and match['rect'] and match['dom']['html']
 if not count:assert 'aside' in value['body_dom']['html']
 assert 'original transition failure' in (diag.directory/'failure-1.txt').read_text()
 assert not list(diag.directory.glob('*.png'))


@pytest.mark.parametrize('count',[0,2])
def test_guard_records_exact_failed_count_before_outer_error_handler(page,tmp_path,count):
 diag=diagnostics(tmp_path);page.set_content(SIDEBAR+HISTORY*count);a=adapter(page,diag)
 with pytest.raises(ExperimentError,match='timeline_not_unique_or_not_logged_in') as caught:a._timeline()
 assert caught.value.history_count==count
 assert f'match_count_at_failure={count}' in caught.value.__notes__[0]
 assert states(diag)[0]['count_at_failure']==count and states(diag)[0]['count']==count


def test_capture_and_failure_logger_errors_preserve_original_exception(page,tmp_path,monkeypatch):
 diag=diagnostics(tmp_path);page.set_content(SIDEBAR);a=adapter(page,diag)
 def broken(*a,**k):raise OSError('synthetic diagnostic disk failure')
 monkeypatch.setattr(diag,'history_state',broken)
 monkeypatch.setattr(ReplyDiagnostics,'failure',broken)
 with pytest.raises(ExperimentError,match='timeline_not_unique_or_not_logged_in') as caught:
  try:a._timeline()
  except ExperimentError as original:
   diag.failure('transition',original,page=page,node=None)
   raise
 assert caught.value.history_count==0
 assert any('history_diagnostics_failed' in n for n in caught.value.__notes__)
 assert any('history_failure_log_failed' in n for n in caught.value.__notes__)


def test_cancel_before_input_is_not_suppressed_as_diagnostic_error(page,tmp_path,monkeypatch):
 diag=diagnostics(tmp_path);a=adapter(page,diag)
 def cancel(*args,**kwargs):raise KeyboardInterrupt()
 monkeypatch.setattr(diag,'history_state',cancel)
 with pytest.raises(KeyboardInterrupt):a._capture_history('quote_before_transition')


def test_dom_read_error_still_persists_count_metadata(tmp_path):
 diag=diagnostics(tmp_path)
 def broken(*args):raise RuntimeError('synthetic page closed')
 value=diag.history_state('failure',SimpleNamespace(evaluate=broken),SELECTOR,count_at_failure=2)
 assert value['capture_status']=='unavailable' and value['count_at_failure']==2
 assert states(diag)[0]['capture_error_type']=='RuntimeError'


def test_failed_guard_count_is_not_replaced_by_later_dom_count(page,tmp_path):
 diag=diagnostics(tmp_path);page.set_content(HISTORY);a=adapter(page,diag)
 a.page.locator=lambda selector:SimpleNamespace(count=lambda:0)
 with pytest.raises(ExperimentError) as caught:a._timeline()
 value=states(diag)[0]
 assert caught.value.history_count==0
 assert value['count_at_failure']==0 and value['count']==1


def test_auth_screen_is_not_captured(page,tmp_path):
 diag=diagnostics(tmp_path)
 page.set_content(HISTORY+'<input type="password" value="NEVER_CAPTURE_SECRET">')
 value=diag.history_state('failure',page,SELECTOR,count_at_failure=2)
 assert value['capture_status']=='skipped_auth' and 'matches' not in value
 assert 'NEVER_CAPTURE_SECRET' not in next(diag.directory.glob('history-state-*.json')).read_text()


@pytest.mark.parametrize('after',[0,1,2])
def test_quote_transition_captures_before_after_and_guard_failure(setup,after):
 with local(setup,recovery=True) as (a,h,s,run,root,p):
  install(a)
  a.page.evaluate('''after=>{
   const button=document.querySelector('.history button.mark'),old=button.onclick;
   window.diagnosticQuoteInputs=0;
   button.onclick=()=>{window.diagnosticQuoteInputs++;old();
    if(after===0)document.querySelector('.history').remove();
    if(after===2){const copy=document.createElement('div');copy.className='history';
     copy.innerHTML='<div class="scrollListScrollable"></div>';document.body.append(copy);}
   };
  }''',after)
  if after==1:
   result=confirm_relation(a,MessageKey('max','max_link','TEST-CHAT','REPLY'),'Reply own body',guard=lambda:None)
   assert result['state']=='confirmed'
  else:
   with pytest.raises(ExperimentError,match='timeline_not_unique_or_not_logged_in') as caught:
    confirm_relation(a,MessageKey('max','max_link','TEST-CHAT','REPLY'),'Reply own body',guard=lambda:None)
   a.diagnostics.failure('quote_transition',caught.value,page=a.page,node=None)
  values=states(a.diagnostics)
  assert any(v['stage']=='quote_before_transition' and v['count']==1 for v in values)
  assert any(v['stage']=='quote_after_transition' and v['count']==after for v in values)
  if after!=1:
   assert any(v['stage']=='timeline_guard_failure' and v['count_at_failure']==after for v in values)
   assert any(v['stage']=='failure_quote_transition' and v['count']==after for v in values)
  assert a.page.evaluate('window.diagnosticQuoteInputs')==1

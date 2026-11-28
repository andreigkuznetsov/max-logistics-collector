"""Shared refresh stage, actual local reply controls and spawned GUI-source worker."""
from dataclasses import replace
from pathlib import Path
from datetime import datetime
from threading import Event
import json
import pytest

from tests.test_grouped_refresh_author import page,prepare,consume,HTML,PERIOD
from max_logistics_collector.refresh_authors import enrich_authors
from max_logistics_collector.message_refresh import execute
from max_logistics_collector.reply_author import ReplyAuthorResolver
from max_logistics_collector.storage import AuthorReading

SCRIPT=(Path(__file__).parent/'fixtures/refresh_author_preview.js').read_text(encoding='utf8')


def local(page,tmp_path):
    a,b=prepare(page,tmp_path)
    page.evaluate(SCRIPT)
    values=consume(a,b)
    return a,b,values


def test_headerless_first_day_owner_is_confirmed_then_group_inherits(page,tmp_path,monkeypatch):
    a,b,values=local(page,tmp_path)
    # Navigation is irrelevant on this already pinned local page; resolver still
    # performs all fresh target and owner copies, native Reply and final refinds.
    monkeypatch.setattr('max_logistics_collector.refresh_authors.ChatNavigator.open_message',lambda *args,**kw:None)
    batches=list(enrich_authors(a,values));authors={o.key.source_message_id:o.author for batch in batches for o in batch.observations}
    assert authors=={'GROUP-A1':AuthorReading('AUTHOR-A','reply_panel'),
                     'GROUP-A2':AuthorReading('AUTHOR-A','group_continuation'),
                     'GROUP-A3':AuthorReading('AUTHOR-A','group_continuation')}
    assert page.evaluate('window.replyOpens')==1
    ReplyAuthorResolver(a).safe()
    assert not page.locator('[data-testid=composer] .action').count()
    assert all(o.text==next(v.text for v in values if v.key==o.key) for batch in batches for o in batch.observations)


def test_no_reply_name_keeps_unknown_and_clears_own_panel(page,tmp_path,monkeypatch):
    a,b,values=local(page,tmp_path)
    page.evaluate('window.hideReplyName=true')
    monkeypatch.setattr('max_logistics_collector.refresh_authors.ChatNavigator.open_message',lambda *args,**kw:None)
    result=list(enrich_authors(a,values[:1]))
    assert len(result)==1 and result[0].observations[0].author is None
    ReplyAuthorResolver(a).safe()
    events=[json.loads(s) for s in (tmp_path/'diagnostics/events.jsonl').read_text(encoding='utf8').splitlines()]
    evidence=[e for e in events if e.get('stage')=='author_lookup_evidence' and e['evidence_stage']=='reply-button.json']
    assert evidence and evidence[-1]['source_message_id']=='GROUP-A1'
    assert evidence[-1]['detail']['count']==1 and evidence[-1]['detail']['matches'][0]['html']


def test_missing_reply_button_keeps_count_and_sanitized_zero_match_context(page,tmp_path,monkeypatch):
    import time
    from max_logistics_collector import ui_recovery
    a,b,values=local(page,tmp_path)
    page.locator('[data-id="GROUP-A1"] .messageControls').evaluate('n=>n.innerHTML=""')
    page.locator('[data-id="GROUP-A1"] .avatarImage').evaluate('n=>n.setAttribute("src","https://private.invalid/?token=secret")')
    monkeypatch.setattr('max_logistics_collector.refresh_authors.ChatNavigator.open_message',lambda *args,**kw:None)
    original=ui_recovery.run_ui
    def bounded(adapter,name,*args,**kwargs):
        if name=='reply_open':kwargs['deadline']=min(adapter.deadline,time.monotonic()+.5)
        return original(adapter,name,*args,**kwargs)
    monkeypatch.setattr(ui_recovery,'run_ui',bounded)
    result=list(enrich_authors(a,values[:1]))
    assert result and result[0].observations[0].author is None
    events=[json.loads(s) for s in (tmp_path/'diagnostics/events.jsonl').read_text(encoding='utf8').splitlines()]
    evidence=[e for e in events if e.get('stage')=='author_lookup_evidence' and e['evidence_stage']=='reply-button.json']
    assert evidence and all(e['detail']['count']==0 and e['detail']['matches']==[] for e in evidence)
    assert all('messageWrapper' in e['detail']['context']['html'] for e in evidence)
    assert all('token=' not in e['detail']['context']['html'] for e in evidence)
    assert page.evaluate('window.replyOpens')==0


def test_cancel_before_author_action_performs_no_input(page,tmp_path,monkeypatch):
    from max_logistics_collector.message_refresh import RefreshCancelled
    a,b,values=local(page,tmp_path);b.cancel.set()
    with pytest.raises(RefreshCancelled):list(enrich_authors(a,values))
    assert page.evaluate('window.replyOpens')==0


@pytest.mark.parametrize('change',['text','key'])
def test_changed_source_or_recycled_key_cannot_emit_author(page,tmp_path,monkeypatch,change):
    from max_logistics_collector.experiment import ExperimentError
    a,b,values=local(page,tmp_path)
    monkeypatch.setattr('max_logistics_collector.refresh_authors.ChatNavigator.open_message',lambda *args,**kw:None)
    target=page.locator('[data-id="GROUP-A1"]')
    if change=='text':target.locator('.bubbleContent > .text').evaluate('n=>n.textContent="Different source"')
    else:target.evaluate('n=>n.dataset.id="RECYCLED"')
    with pytest.raises(ExperimentError):list(enrich_authors(a,values[:1]))
    assert page.evaluate('window.replyOpens')==0


@pytest.mark.parametrize('position',['after','continuation','duplicate'])
def test_separator_must_be_single_before_first_card(page,tmp_path,position):
    a,b=prepare(page,tmp_path)
    page.evaluate('''position=>{const day=document.querySelector('.item[data-index="99"] .capsuleSeparator');
      const first=document.querySelector('[data-id="GROUP-A1"]').closest('.item');
      if(position==='after')first.append(day);else if(position==='continuation')document.querySelector('[data-id="GROUP-A2"]').closest('.item').prepend(day);
      else{first.prepend(day);first.append(day.cloneNode(true));}}''',position)
    values=consume(a,b)
    assert all(o.author is None for o in values if o.key.source_message_id in ('GROUP-A2','GROUP-A3'))


@pytest.mark.parametrize('leaf_day', [False, True])
def test_real_spawned_max_source_runs_shared_author_stage_and_keeps_unique_counts(tmp_path,monkeypatch,leaf_day):
    from tests.test_refresh_process import source
    from max_logistics_collector.synthetic_demo import prepare_workspace
    monkeypatch.setenv('PLAYWRIGHT_BROWSERS_PATH','D:/git/max-logistics-collector/.playwright/browsers')
    html=HTML.replace('</div></div>\n<div data-testid="composer">',
        '<div class="item" data-index="104"><div class="capsuleSeparator"><div class="capsule">2026-11-14</div></div></div></div></div>\n<div data-testid="composer">')
    variant = '''
        const header = day.firstElementChild;
        const leaf = document.createElement('span');
        leaf.textContent = header.textContent;
        header.replaceWith(leaf);
        first.querySelector(':scope > .block').setAttribute('role', 'listitem');
    ''' if leaf_day else ''
    html+='<script>'+SCRIPT+variant+'</script>'
    s=source(tmp_path,dict(_fixture_html=html,seconds=120,transition_ms=100))
    workspace=prepare_workspace(tmp_path/'data')
    result=execute(workspace,s,PERIOD)
    assert result.status=='success' and result.messages_read==4 and result.read_errors==0
    assert result.message_counts=={'inserted':4}
    from max_logistics_collector.offline_snapshot import read_saved
    records={r.source_message_id:r for r in read_saved(workspace).messages if r.source_message_id.startswith('GROUP-')}
    assert len(records)==4 and {r.current_version.author_name for r in records.values()}=={'AUTHOR-A','AUTHOR-B'}
    assert records['GROUP-A1'].current_version.author_name_origin=='reply_panel'
    assert records['GROUP-A2'].current_version.author_name_origin=='group_continuation'
    assert records['GROUP-A3'].current_version.author_name_origin=='group_continuation'
    versions={key:r.current_version for key,r in records.items()}
    repeated=execute(workspace,s,PERIOD)
    assert repeated.status=='success' and repeated.messages_read==4
    assert repeated.message_counts=={'no_change':4}
    assert {r.source_message_id:r.current_version for r in read_saved(workspace).messages
            if r.source_message_id.startswith('GROUP-')}==versions

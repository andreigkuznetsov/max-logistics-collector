"""Observed quoted mention; unknown topology stays fail-closed. No real MAX."""
from pathlib import Path
from threading import Event
import pytest
from tests.test_refresh_diagnostic import page
from tests.test_grouped_refresh_author import prepare,consume,authors,PERIOD
from max_logistics_collector.own_text_check import own_reading
from max_logistics_collector.ui_recovery import UIFieldUnavailable,UIExhausted
from max_logistics_collector.storage import RequestedPeriod
from max_logistics_collector.refresh_process import outcome
from max_logistics_collector.message_refresh import RefreshResult
from max_logistics_collector.refresh_presentation import result_lines,technical_lines,MAX_HISTORY_HELP

FIXTURE=(Path(__file__).parent/'fixtures/quote_mention.html').read_text(encoding='utf8')


ALBUM_FIXTURE=(Path(__file__).parent/'fixtures/album_source_mark.html').read_text(encoding='utf8')
TEXT_FIXTURE=(Path(__file__).parent/'fixtures/text_source_mark.html').read_text(encoding='utf8')
FORWARD_FIXTURE=(Path(__file__).parent/'fixtures/forward_source_mark.html').read_text(encoding='utf8')


@pytest.mark.parametrize('fixture,caption', [
    (ALBUM_FIXTURE, ''), (ALBUM_FIXTURE, '1411MOITJM2 Own caption'),
    (TEXT_FIXTURE, '1511MOIOEL2 Own text'),
])
def test_observed_source_mark_reads_only_direct_text_and_own_author(page, fixture, caption):
    from max_logistics_collector.reply_author import OWN_HEADER_JS
    page.set_content(fixture)
    page.locator('.link .label').evaluate("n=>n.textContent='1311GOJMOI9'")
    page.locator('.link .name .text').evaluate("n=>n.textContent='SOURCE AUTHOR 1311GOJMOI8'")
    if caption:
        page.locator('.bubbleContent').evaluate("""(n,text)=>{
            let own=n.querySelector(':scope > .text');
            if(!own){own=document.createElement('div');own.className='text';n.append(own);}
            own.textContent=text;
        }""",caption)
    node=page.locator('.messageWrapper').element_handle()
    try:
        text,shape=own_reading(node)
        assert text==caption and shape['quote_branches']==1
        assert shape['media_branches']==int(fixture==ALBUM_FIXTURE)
        assert not node.evaluate(OWN_HEADER_JS)['name']
    finally:node.dispose()


@pytest.mark.parametrize('fixture',[ALBUM_FIXTURE,TEXT_FIXTURE])
def test_unobserved_source_mark_sibling_is_rejected(page,fixture):
    page.set_content(fixture)
    page.locator('.link > .mark').evaluate("n=>n.append(document.createElement('span'))")
    node=page.locator('.messageWrapper').element_handle()
    try:
        with pytest.raises(UIFieldUnavailable,match='unsupported_quote_structure'):own_reading(node)
    finally:node.dispose()


@pytest.mark.parametrize('unknown',[False,True])
def test_forward_source_mark_keeps_own_fields_separate(page,unknown):
    from max_logistics_collector.reply_author import OWN_HEADER_JS
    page.set_content('<div class="messageWrapper"><div class="bubble"><div class="bubbleContent"></div></div></div>')
    mount_body(page,'.bubbleContent',FORWARD_FIXTURE,wrapped=True)
    assert page.locator('.link > button.mark > .forward > .mark > button.author').count()==1
    page.locator('.forward .name .text').evaluate("n=>n.textContent='SOURCE AUTHOR 1311GOJMOI9'")
    page.locator('.bubbleContent > .header .name .text').evaluate("n=>n.textContent='OWN AUTHOR'")
    if unknown:
        page.locator('.link .attach').evaluate("n=>n.append(document.createElement('span'))")
    node=page.locator('.messageWrapper').element_handle()
    try:
        if unknown:
            with pytest.raises(UIFieldUnavailable,match='unsupported_quote_structure'):own_reading(node)
        else:
            text,shape=own_reading(node)
            assert text=='SYNTHETICSYNTHETIC' and shape['quote_branches']==1
            assert node.evaluate(OWN_HEADER_JS)['name']=='OWN AUTHOR'
    finally:node.dispose()


def body_tree(fixture=FIXTURE,*,wrapped=False):
    # MAX creates a nested button with DOM APIs. HTML fragment parsing repairs
    # that topology, so reconstruct the exact observed DOM with createElement.
    import xml.etree.ElementTree as ET
    def node(e):
        children=[e.text] if e.text else []
        for child in e:
            children.append(node(child))
            if child.tail:children.append(child.tail)
        return dict(tag=e.tag,attrs=e.attrib,children=children)
    root=ET.fromstring(fixture)
    return node(root.find("./div/div") if wrapped else root)


def mount_body(page,selector,fixture=FIXTURE,*,wrapped=False):
    page.locator(selector).evaluate('''(n,data)=>{
      const build=d=>{if(typeof d==='string')return document.createTextNode(d);
        const e=document.createElement(d.tag);for(const [k,v] of Object.entries(d.attrs))e.setAttribute(k,v);
        for(const c of d.children)e.appendChild(build(c));return e;};
      n.replaceWith(build(data));}''',body_tree(fixture,wrapped=wrapped))


@pytest.mark.parametrize('own',[True,False])
def test_observed_quote_mention_never_becomes_own_text_or_author(page,tmp_path,own):
    a,b=prepare(page,tmp_path)
    a.period=RequestedPeriod('2026-11-13T00:00+03:00','2026-11-14T00:00+03:00')
    mount_body(page,'[data-id="GROUP-B1"] .bubbleContent')
    if not own:
        page.locator('[data-id="GROUP-B1"] .bubbleContent > .text').evaluate('n=>n.remove()')
        page.locator('[data-id="GROUP-B1"] .bubbleContent').evaluate('''n=>n.appendChild(
            document.querySelector('[data-id="GROUP-A2"] .bubbleContent > .media').cloneNode(true))''')
    values=consume(a,b);target=next(o for o in values if o.key.source_message_id=='GROUP-B1')
    assert target.text.value==('1411GOJMOI1 Own caption' if own else '')
    assert target.author.name=='OWN-AUTHOR'
    assert all('1411QUOTED1' not in (o.text.value or '') for o in values)
    assert authors(values)['GROUP-A2']['name']=='AUTHOR-A'


@pytest.mark.parametrize('fragment',[
    '<span class="unknown">Unknown</span>',
    '<button class="mention"><span class="content"><b>Unknown</b></span></button>',
    '<button class="mention"><span class="content">Known</span><span>Extra</span></button>',
])
def test_unobserved_nested_quote_markup_still_rejected(page,fragment):
    page.set_content('<div class="messageWrapper"><div class="bubble"><div class="bubbleContent"></div></div></div>')
    mount_body(page,'.bubbleContent')
    page.locator('.mark > .text').evaluate('(n,html)=>n.innerHTML=html',fragment)
    node=page.locator('.messageWrapper').element_handle()
    try:
        with pytest.raises(UIFieldUnavailable,match='unsupported_quote_structure'):own_reading(node)
    finally:node.dispose()


def test_wrapped_parser_reason_is_static_not_arbitrary_exception_text():
    assert outcome(UIExhausted('read_card',3,UIFieldUnavailable('unsupported_quote_structure')))['code']=='unsupported_quote_structure'
    assert outcome(UIExhausted('read_card',3,UIFieldUnavailable('PRIVATE TEXT')))['code']=='UIExhausted'


@pytest.mark.parametrize('lower_anchor',[True,False])
@pytest.mark.parametrize('source_mark',[None,'album','text','forward'])
def test_quote_then_older_virtual_window_covers_original_period_with_empty_boundary_days(page,tmp_path,monkeypatch,lower_anchor,source_mark):
    from max_logistics_collector.observed_history import read_observed
    from max_logistics_collector.refresh_diagnostic import DiagnosticStop
    a,b=prepare(page,tmp_path);a.period=RequestedPeriod('2026-11-08T00:00+03:00','2026-11-16T00:00+03:00')
    template=page.locator('[data-id="GROUP-B1"]').evaluate('n=>n.outerHTML')
    days=(7,9,10,11,12,13,14,16);items=[]
    for index,day in enumerate(days):
        card=template.replace('GROUP-B1','DAY-'+str(day)).replace('1311GOJMOI2',f'{day:02}11GOJMOI1')
        items.extend([f'<div class="item" data-index="{index*2}"><div class="capsuleSeparator"><span class="capsule">2026-11-{day:02}</span></div></div>',
                      f'<div class="item" data-index="{index*2+1}"><div class="block">{card}</div></div>'])
    def show(html):
        page.locator('.scrollListContent').evaluate('(n,html)=>n.innerHTML=html',html)
        cell=page.locator('[data-id="DAY-14"] .bubbleContent')
        if cell.count():
            if source_mark=='forward':
                mount_body(page,'[data-id="DAY-14"] .bubbleContent',FORWARD_FIXTURE,wrapped=True)
                cell.locator('.meta .text').evaluate("n=>n.textContent='09:10'")
            elif source_mark:
                cell.evaluate("""(n,html)=>{
                  const doc=new DOMParser().parseFromString(html,'text/html');
                  const body=doc.querySelector('.bubbleContent');
                  body.querySelector('.meta .text').textContent='09:10';
                  n.replaceWith(body);
                }""",ALBUM_FIXTURE if source_mark=='album' else TEXT_FIXTURE)
            else:
                mount_body(page,'[data-id="DAY-14"] .bubbleContent')
    if source_mark=='album':
        # Scope the seam to the two-tile fixture. The synthetic context-menu
        # selector targets an individual image and cannot copy a two-tile card.
        # The traversal still reads the DOM and processes all other keys normally.
        from max_logistics_collector.storage import MessageKey
        copy_key=a._copy_key
        def fixture_key(node):
            if node.get_attribute('data-id')!='DAY-14':
                return copy_key(node)
            key=MessageKey(a.scope.source_system,a.scope.identity_namespace,a.scope.chat_id,'DAY-14')
            b.identify(key)
            return key
        monkeypatch.setattr(a,'_copy_key',fixture_key)
    show(''.join(items[10:]));transitions=[];records=[]
    def older(timeline,**kwargs):
        if transitions:raise DiagnosticStop('synthetic_lower_boundary_missing')
        b.reserve('scroll');transitions.append('older')
        show(''.join(items[:12] if lower_anchor else items[2:12]))
    monkeypatch.setattr(a,'_scroll_window',older)
    batches=[]
    try:
        for batch in read_observed(a,b,record=records.append):batches.append(batch)
    except DiagnosticStop:assert not lower_anchor
    assert transitions==['older']
    assert any(batch.checked for batch in batches)==lower_anchor
    keys={o.key.source_message_id for batch in batches for o in batch.observations}
    assert keys=={'DAY-'+str(day) for day in (9,10,11,12,13,14)}
    assert all('1411QUOTED1' not in (o.text.value or '') for batch in batches for o in batch.observations)
    accepted=[r for r in records if r['stage']=='observed_window']
    assert len(accepted)==2 and accepted[-1]['generation']>accepted[0]['generation']
    assert not {'2026-11-08','2026-11-15'}&set(accepted[-1]['proof']['days'])


def partial():
    p=RequestedPeriod('2026-11-08T00:00+03:00','2026-11-16T00:00+03:00')
    return RefreshResult('incomplete',p,counts={'no_change':7},errors=('Raw synthetic technical detail',),
        messages_read=7,message_counts={'no_change':7},categories=dict(accepted=2,clarification=1,excluded=0,not_included=4),
        coverage_basis='available_ui_history',source_notice='Technical source detail',diagnostics_saved=True,
        stop_reason='unsupported_quote_structure')


@pytest.mark.parametrize('mode,read_count',[('quote_unavailable',0),('quote_after_observation',1)])
def test_static_parser_reason_survives_worker_receipt_and_does_not_claim_empty_success(tmp_path,mode,read_count):
    from tests.test_refresh_process import source,fault,attempts
    from max_logistics_collector.synthetic_demo import prepare_workspace
    from max_logistics_collector.message_refresh import execute
    from max_logistics_collector.offline_snapshot import read_saved
    from max_logistics_collector.refresh_state import receipt
    s=source(tmp_path,fault(mode));saved=prepare_workspace(tmp_path/'saved')
    r=execute(saved,s,PERIOD)
    assert r.status=='incomplete' and r.stop_reason=='unsupported_quote_structure'
    assert r.messages_read==read_count and not r.checked and len(attempts(s))==1
    assert any(m.source_message_id=='FAULT-A' for m in read_saved(saved).messages)==bool(read_count)
    run=next(x for x in read_saved(saved).collection_runs if x.id==r.run_id)
    assert receipt(run)['stop_reason']==r.stop_reason and run.coverage_status=='unknown'
    assert 'Не удалось прочитать структуру цитаты' in '\n'.join(result_lines(r))


def test_partial_result_compact_current_counts_and_distinct_technical_detail():
    r=partial();lines=result_lines(r);text='\n'.join(lines)
    assert lines[:3]==['Обновление выполнено частично','Выбранный период: 08.11.2026 - 15.11.2026',
        'Проверены не все сообщения. Прочитанные сообщения сохранены.']
    for line in ('Прочитано сообщений: 7','- Принятые: 2','- Требуют уточнения: 1','- Исключённые вручную: 0',
                 '- Не включённые автоматически: 4','Сообщений без изменений: 7'):
        assert text.count(line)==1
    assert 'Причина остановки: Не удалось прочитать структуру цитаты' in text
    assert all(word not in text for word in ('Raw synthetic','Technical source','Не проверены сообщения','не гарантируются'))
    assert 'Raw synthetic technical detail' in technical_lines(r)


@pytest.mark.parametrize('status,enabled',[('success',False),('incomplete',True),('error',True),('cancelled',True)])
def test_refresh_problem_report_enabled_only_after_unsuccessful_result(status,enabled,monkeypatch):
    from dataclasses import replace
    from PySide6.QtWidgets import QApplication,QPushButton,QMessageBox
    from max_logistics_collector.refresh_dialog import request_dialog
    from tests.test_message_refresh import Script
    app=QApplication.instance() or QApplication([])
    calls=[]
    d=request_dialog(None,(),Script([]),on_report=calls.append)
    button=d.findChild(QPushButton,'reportRefreshProblem')
    d.show();app.processEvents()
    assert button.isVisible() and not button.isEnabled()
    button.click();assert not calls
    d.begin(Event());assert not button.isEnabled()
    d.finish(replace(partial(),status=status),(),None)
    assert button.isEnabled() is enabled
    button.click();assert calls==([d] if enabled else [])
    help_seen=[]
    monkeypatch.setattr(QMessageBox,'information',lambda *args:help_seen.append(args[2]))
    d.findChild(QPushButton,'refreshCoverageHelp').click()
    assert help_seen==[MAX_HISTORY_HELP]
    d.begin(Event());assert not button.isEnabled()
    d.finish(partial(),(),None);d.reject();app.processEvents()


@pytest.mark.parametrize('variant',['valid','no_own_text','caption','wrong_author','pending_image','extra_child','two_images','no_own_text_pending'])
def test_quoted_image_preview_is_not_own_body_or_author(page,variant):
    from max_logistics_collector.reply_author import OWN_HEADER_JS
    page.set_content('''<div class="messageWrapper"><div class="bubble"><div class="bubbleContent">
      <div class="header"><button class="header"><span class="name"><span class="text">OWN AUTHOR</span></span></button></div>
      <div class="link"><button class="mark"><span class="author"><span class="name"><span class="text">QUOTED AUTHOR 1311GOJMOI9</span></span></span>
        <div class="attach"><div class="image-placeholder"><img class="img"></div></div></button></div>
      <span class="text">1911MOIKZN1 Own text</span>
      <span class="meta"><div class="meta meta--text"><span class="text">09:07</span></div></span>
    </div></div></div>''')
    if variant=='no_own_text':page.locator('.bubbleContent > .text').evaluate('n=>n.remove()')
    elif variant=='caption':page.locator('.attach').evaluate('n=>n.insertAdjacentHTML("beforeend",`<span class="text">Hidden quote text</span>`)')
    elif variant=='wrong_author':page.locator('.mark > .author').evaluate('n=>n.className="unknown"')
    elif variant=='pending_image':page.locator('.attach img').evaluate('n=>n.remove()')
    elif variant=='extra_child':page.locator('.mark').evaluate('n=>n.append(document.createElement("span"))')
    elif variant=='no_own_text_pending':
        page.locator('.bubbleContent > .text, .attach img').evaluate_all('ns=>ns.forEach(n=>n.remove())')
    elif variant=='two_images':page.locator('.attach .image-placeholder').evaluate('n=>n.append(document.createElement("img"))')
    node=page.locator('.messageWrapper').element_handle()
    try:
        if variant in ('valid','pending_image'):
            text,shape=own_reading(node)
            assert text=='1911MOIKZN1 Own text' and shape['quote_branches']==1 and shape['media_branches']==0
            assert node.evaluate(OWN_HEADER_JS)['name']=='OWN AUTHOR'
        else:
            with pytest.raises(UIFieldUnavailable,match='unsupported_quote_structure'):own_reading(node)
    finally:node.dispose()


@pytest.mark.parametrize('case,expected',[
    ('pending','1411MOITJM2 own'), ('quote-only-number','Own without flight'),
    ('loaded','1411MOITJM2 own'), ('hidden',None), ('empty',None),
    ('absent',None), ('multiple',None), ('unknown-loading',None),
])
def test_forward_preview_readiness_preserves_own_text(page,case,expected):
    from datetime import date
    from max_logistics_collector.flight_candidates import parse_candidates
    page.set_content('<div class="messageWrapper"><div class="bubble"><div class="bubbleContent"></div></div></div>')
    mount_body(page,'.bubbleContent',FORWARD_FIXTURE,wrapped=True)
    page.locator('.forward .name .text').evaluate("n=>n.textContent='1311GOJMOI9'")
    page.locator('.link .image-placeholder').evaluate("""(n,variant)=>{
        if(variant!=='loaded')n.replaceChildren();
        if(variant==='multiple')n.after(n.cloneNode());
        if(variant==='unknown-loading')n.append(document.createElement('canvas'));
    }""",case)
    own=page.locator('.bubbleContent > .text')
    own.evaluate("""(n,variant)=>{
        n.textContent=variant==='quote-only-number'?'Own without flight':'1411MOITJM2 own';
        if(variant==='hidden')n.style.display='none';
        if(variant==='empty'){n.style.display='block';n.style.minHeight='20px';n.textContent=' ';}
        if(variant==='absent')n.remove();
    }""",case)
    node=page.locator('.messageWrapper').element_handle()
    try:
        if expected is None:
            with pytest.raises(UIFieldUnavailable):
                own_reading(node)
        else:
            text,_=own_reading(node)
            assert text==expected
            numbers=[c.raw for c in parse_candidates(text,date(2026,11,13))]
            assert numbers==(['1411MOITJM2'] if case!='quote-only-number' else [])
    finally:
        node.dispose()


@pytest.mark.parametrize('mode',['image','text','replacement','detached'])
def test_forward_preview_after_copy_keeps_original_identity_guard(page,tmp_path,mode):
    from dataclasses import asdict
    from max_logistics_collector.observed_history import read_observed
    from max_logistics_collector.storage import MessageKey
    from max_logistics_collector.ui_recovery import UIUnsafe
    from tests.test_partial_card_reading import reader

    adapter,budget=reader(page,tmp_path,())
    target='GROUP-B1'
    body=f'[data-id="{target}"] .bubbleContent'
    meta=page.locator(body+' > .meta').evaluate('n=>n.outerHTML')
    mount_body(page,body,FORWARD_FIXTURE,wrapped=True)
    page.locator(body+' > .meta').evaluate('(n,meta)=>n.outerHTML=meta',meta)
    preview=page.locator(f'[data-id="{target}"] .link .image-placeholder')
    preview.locator('img').evaluate('n=>n.remove()')
    if mode=='image':
        preview.evaluate("n=>{const card=n.closest('.messageWrapper');card.dataset.fixtureKey=card.dataset.id;card.removeAttribute('data-id')}")
    copy_calls=[];rescans=[]
    adapter._event=lambda stage,**kw:rescans.append(kw['reason']) if stage=='read_window_rescan' else None
    def copy(node):
        original=node.get_attribute('data-id') or node.get_attribute('data-fixture-key')
        copy_calls.append(original)
        if original==target and copy_calls.count(target)==1:
            node.evaluate("""(n,mode)=>{
                if(mode==='detached'){n.remove();return;}
                if(mode==='replacement'){n.dataset.id='FRESH-REUSED-NODE';return;}
                if(mode==='text'){n.querySelector('.bubbleContent > .text').textContent='Own changed';return;}
                const image=document.createElement('img');
                image.className='img';image.src='data:,fixture';
                n.querySelector('.link .image-placeholder').append(image);
            }""",mode)
            return MessageKey(source_message_id='DISCARDED-READ',**asdict(adapter.scope))
        return MessageKey(source_message_id=original,**asdict(adapter.scope))
    adapter._copy_key=copy
    batches=[]
    if mode=='detached':
        with pytest.raises(UIUnsafe,match='card_read_target_unconfirmed'):
            for batch in read_observed(adapter,budget):batches.append(batch)
        assert not any(b.checked or b.checkpoint for b in batches)
    else:
        batches=list(read_observed(adapter,budget))
        assert rescans==['copy_link_reading_changed']
        actual='FRESH-REUSED-NODE' if mode=='replacement' else target
        observed=[o for b in batches for o in b.observations if o.key.source_message_id==actual]
        assert len(observed)==1
        assert observed[0].text.value==('Own changed' if mode=='text' else 'SYNTHETICSYNTHETIC')
    keys=[o.key.source_message_id for b in batches for o in b.observations]
    assert len(keys)==len(set(keys)) and 'DISCARDED-READ' not in keys
    assert not any('DISCARDED-READ' in str(b.checkpoint) for b in batches)

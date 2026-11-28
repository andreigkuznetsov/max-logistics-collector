"""Synthetic Chromium and isolated Store checks. No live MAX network."""
from contextlib import contextmanager
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from uuid import uuid4
from zipfile import ZipFile

import pytest

from max_logistics_collector.message_refresh import execute
from max_logistics_collector.observed_history import read_observed
from max_logistics_collector.own_text_check import own_reading
from max_logistics_collector.refresh_process import decode, encode
from max_logistics_collector.synthetic_demo import prepare_workspace
from max_logistics_collector.ui_recovery import UIFieldUnavailable, UIUnsafe
from tests.test_grouped_refresh_author import PERIOD, SCOPE, prepare
from tests.test_observed_history_dom import full_html
from tests.test_refresh_diagnostic import page


@pytest.mark.parametrize(('markup', 'expected'), [
    ('<div class="text">ordinary report</div>', 'ordinary report'),
    ('<div class="attaches"><section>Other</section></div><div class="text" style="display:none">1311GOJMOI2</div>', None),
    ('<div class="attaches"><section>Other</section></div><div class="text" style="visibility:hidden">1311GOJMOI2</div>', None),
    ('<div class="media"><div class="grid"><button class="tile"></button></div></div>', ''),
    ('<div class="attaches"><section>9999SYNTHETIC1</section></div><div class="text">1311GOJMOI2</div>', '1311GOJMOI2'),
    ('<div class="attaches"><section>9999SYNTHETIC1</section></div><div class="text">ordinary report</div>', 'ordinary report'),
    ('<div class="attaches"><section>9999SYNTHETIC1</section></div>', None),
    ('<div class="link"><section>9999SYNTHETIC1</section></div><div class="text">ordinary report</div>', None),
    ('<div class="text"><div class="attaches">9999SYNTHETIC1</div></div>', None),
    ('<div class="text"><div class="messageWrapper">9999SYNTHETIC1</div></div>', None),
])
def test_text_stays_in_owned_slot(page, markup, expected):
    page.set_content('<div class="messageWrapper"><div class="bubble"><div class="bubbleContent">'+
                     markup+'</div></div></div><div class="messageWrapper">NEIGHBOUR</div>')
    node = page.locator('.messageWrapper').first.element_handle()
    try:
        if expected is None:
            with pytest.raises(UIFieldUnavailable):
                own_reading(node, allow_opaque_attachment=True)
        else:
            assert own_reading(node, allow_opaque_attachment=True)[0] == expected
    finally:
        node.dispose()


def reader(page, tmp, cards, *, repeat=False, stalled=False):
    adapter, budget=prepare(page,tmp)
    page.set_content(full_html())
    for card in cards:
        page.locator(f'[data-id="{card}"] .bubbleContent').evaluate(
            'n=>n.insertAdjacentHTML("afterbegin","<div class=unknown>PRIVATE-CAPTION</div>")')
    if repeat or stalled:
        tail=page.locator('[data-index="104"]').element_handle()
        tail.evaluate('n=>n.remove()')
        def scroll(*args, **kw):
            if stalled:
                raise UIUnsafe('history_traversal_progress_unconfirmed')
            page.locator('.scrollListContent').evaluate('(n,tail)=>n.append(tail)',tail)
        adapter._scroll_window=scroll
    return adapter,budget


@pytest.mark.parametrize('ids',[('GROUP-A2',),('GROUP-A1','GROUP-A2')])
def test_partial_batch_retains_valid_cards_without_period_proof(page,tmp_path,ids):
    adapter,budget=reader(page,tmp_path,ids,repeat=True)
    values=list(read_observed(adapter,budget))
    problems=[p for v in values for p in v.card_problems]
    assert len(problems)==len(ids)
    assert all(p['result']=='skipped' and p['identity']=='confirmed' and p['attempts']==3 for p in problems)
    assert all(p['local_time'] and p['day']=='2026-11-13' for p in problems)
    assert all(not v.checked and not v.checkpoint for v in values)
    assert 'GROUP-A3' in {o.key.source_message_id for v in values for o in v.observations}
    assert not ({o.key.source_message_id for v in values for o in v.observations} & set(ids))


def test_navigation_failure_stops_after_a_local_skip(page,tmp_path):
    adapter,budget=reader(page,tmp_path,('GROUP-A2',),stalled=True)
    values=[]
    with pytest.raises(UIUnsafe,match='history_traversal_progress_unconfirmed'):
        for batch in read_observed(adapter,budget):
            values.append(batch)
    assert any(v.card_problems for v in values)
    assert not any(v.checked for v in values)


def test_reading_auth_failure_is_not_a_skip(page,tmp_path):
    from max_logistics_collector.history_reply_probe import AuthRequired
    adapter,budget=reader(page,tmp_path,())
    def auth(*args):
        raise AuthRequired()
    adapter._read_card_recovering=auth
    values=[]
    with pytest.raises(AuthRequired):
        for batch in read_observed(adapter,budget):
            values.append(batch)
    problem,=[p for v in values for p in v.card_problems]
    assert problem['result']=='stopped' and problem['identity']=='unavailable'
    assert not any(v.observations or v.checked for v in values)


def test_repeated_partial_refresh_and_restart_export(page,tmp_path):
    from max_logistics_collector.refresh_presentation import result_lines
    workspace=prepare_workspace(tmp_path/'saved')
    class Source:
        scope=SCOPE
        @contextmanager
        def open(self,*args):
            yield (decode(encode(b)) for b in read_observed(adapter,budget))
    for number in range(2):
        adapter,budget=reader(page,tmp_path/f'reader-{number}',('GROUP-A2',))
        result=execute(workspace,Source(),PERIOD)
        assert result.status=='incomplete' and not result.checked and result.read_errors==1
        # The bounded writer may commit before its acknowledgement arrives.
        # Check durable export after restart below, rather than the receipt.
        assert any('1' in line for line in result_lines(result) if 'Не удалось прочитать сообщений' in line)
        assert result.message_counts.get('inserted',0)==(3 if number==0 else 0)
        from max_logistics_collector.flight_corrections import CorrectionSession
        with CorrectionSession(workspace) as session:
            if number==0:
                chosen=session.projection().accepted[0]
                session.exclude(chosen,'Synthetic manual decision',str(uuid4()))
                decisions=session.store.flight_decision_snapshot()
            else:
                assert session.store.flight_decision_snapshot()==decisions
    script="""from max_logistics_collector.support_export import export_bytes
from pathlib import Path
import sys
sys.stdout.buffer.write(export_bytes(Path(sys.argv[1])))
"""
    exported=subprocess.check_output([sys.executable,'-B','-c',script,str(workspace)])
    with ZipFile(BytesIO(exported)) as z:
        items=z.read('operations.jsonl')
    assert b'PRIVATE-CAPTION' not in items and b'GROUP-A2' not in items
    rows=[json.loads(v) for v in items.splitlines()]
    assert len(rows)==2
    assert all(v['card_problems'][0]['result']=='skipped' and v['read_errors']==1 for v in rows)



def test_missing_identity_does_not_invent_count(page,tmp_path):
    workspace=prepare_workspace(tmp_path/'saved')
    adapter,budget=reader(page,tmp_path/'reader',())
    page.locator('[data-id="GROUP-A2"] .media').evaluate(
        'n=>n.outerHTML="<div class=attaches><div>Unrecognized attachment</div></div>"')
    class Source:
        scope=SCOPE
        @contextmanager
        def open(self,*args):
            yield read_observed(adapter,budget)
    result=execute(workspace,Source(),PERIOD)
    assert result.status=='incomplete' and result.skipped_cards and result.read_errors is None
    assert not result.checked and result.card_problems[0]['identity']=='unavailable'




@pytest.mark.parametrize('change',['unsupported_child','duplicate_clock'])
def test_local_failure_during_confirmation_preserves_next_card(page,tmp_path,change):
    adapter,budget=reader(page,tmp_path,())
    original=adapter._copy_key
    changes=[]
    def copy(node):
        key=original(node)
        if key.source_message_id=='GROUP-A2' and not changes:
            changes.append(True)
            if change=='unsupported_child':
                node.evaluate('n=>n.querySelector(".bubbleContent").insertAdjacentHTML("afterbegin","<div class=unknown>Unconfirmed</div>")')
            else:
                node.evaluate('n=>{const meta=n.querySelector(".bubbleContent > .meta"); meta.after(meta.cloneNode(true));}')
        return key
    adapter._copy_key=copy
    values=list(read_observed(adapter,budget))
    problem,=[p for value in values for p in value.card_problems]
    assert problem['stage']=='confirm_card' and problem['result']=='skipped'
    assert 'GROUP-A3' in {o.key.source_message_id for v in values for o in v.observations}
    assert not any(v.checked for v in values)


@pytest.mark.parametrize('same_key',[True,False])
def test_unreadable_card_can_anchor_overlap_without_proving_coverage(page,tmp_path,same_key):
    adapter,budget=reader(page,tmp_path,('GROUP-A2',))
    page.evaluate('''() => {
        const item=i=>document.querySelector('.item[data-index="'+i+'"]');
        window.syntheticOlder=[item(98),item(100)];
        window.syntheticOlder.forEach(n=>n.remove());
        item(99).dataset.index='100';
    }''')
    moves=[]
    def scroll(*args,**kwargs):
        assert not moves
        moves.append(True)
        page.evaluate('''() => {
            const item=i=>document.querySelector('.item[data-index="'+i+'"]');
            [102,103,104].forEach(i=>item(i).remove());
            const day=item(100);
            day.dataset.index='99';
            day.before(window.syntheticOlder[0]);
            day.after(window.syntheticOlder[1]);
        }''')
    adapter._scroll_window=scroll
    original=adapter._copy_key
    copied_in_second_window=[]
    def copy(node):
        key=original(node)
        if key.source_message_id=='GROUP-A2' and moves:
            copied_in_second_window.append(key)
            if not same_key:
                from dataclasses import replace
                return replace(key,source_message_id='REPLACEMENT-A2')
        return key
    adapter._copy_key=copy
    if not same_key:
        from max_logistics_collector.storage import RequestedPeriod
        adapter.period=RequestedPeriod('2026-11-13T10:00+03:00','2026-11-13T10:30+03:00')
        page.locator('[data-id="GROUP-A2"] .meta .text').evaluate('n=>n.textContent="10:30"')
        values=[]
        with pytest.raises(UIUnsafe,match='card_read_target_unconfirmed'):
            for batch in read_observed(adapter,budget):
                values.append(batch)
        assert copied_in_second_window
        problem,=[p for v in values for p in v.card_problems]
        assert problem['result']=='stopped' and problem['reason']=='card_read_target_unconfirmed'
        assert not any(v.checked for v in values)
        return
    values=list(read_observed(adapter,budget))
    assert copied_in_second_window
    assert len(moves)==1
    assert sum(len(v.card_problems) for v in values)==1
    assert {'GROUP-A1','GROUP-A3','GROUP-B1'}<={o.key.source_message_id for v in values for o in v.observations}
    assert not any(v.checked or v.checkpoint for v in values)


def test_unreadable_card_outside_hours_does_not_count_as_requested_gap(page,tmp_path):
    adapter,budget=reader(page,tmp_path,('GROUP-A1',))
    page.locator('[data-id="GROUP-A1"] .meta--text > .text').evaluate('n=>n.textContent="09:59"')
    values=list(read_observed(adapter,budget))
    assert any(v.checked for v in values)
    assert not any(v.card_problems for v in values)




def test_recycled_node_is_never_reported_as_pre_copy_identity(page,tmp_path):
    adapter,budget=reader(page,tmp_path,())
    original=adapter._copy_key
    copied=[]
    def copy(node):
        key=original(node)
        copied.append(key.source_message_id)
        if key.source_message_id=='GROUP-A2':
            node.evaluate('n=>{n.dataset.id="RECYCLED"; n.querySelector(".bubbleContent").insertAdjacentHTML("afterbegin","<div class=unknown>Replacement</div>");}')
        return key
    adapter._copy_key=copy
    values=list(read_observed(adapter,budget))
    problem,=[p for value in values for p in value.card_problems]
    assert 'RECYCLED' in copied
    assert problem['stage']=='read_card' and problem['identity']=='confirmed'
    assert not any(v.checked for v in values)
    assert 'GROUP-A3' in {o.key.source_message_id for v in values for o in v.observations}


@pytest.mark.parametrize('fault',['hidden_clock','bad_meta','unconfirmed_identity'])
def test_outside_skip_needs_owned_visible_clock_and_identity(page,tmp_path,fault):
    adapter,budget=reader(page,tmp_path,('GROUP-A1',))
    clock=page.locator('[data-id="GROUP-A1"] .meta--text > .text')
    clock.evaluate('n=>n.textContent="09:59"')
    if fault=='hidden_clock':
        clock.evaluate('n=>n.style.display="none"')
    elif fault=='bad_meta':
        clock.evaluate('n=>n.parentElement.append(document.createElement("i"))')
    else:
        page.locator('[data-id="GROUP-A1"] .bubbleContent > .text').evaluate('n=>n.remove()')
    values=list(read_observed(adapter,budget))
    problem,=[p for batch in values for p in batch.card_problems]
    assert problem['result']=='skipped'
    if fault=='unconfirmed_identity':
        assert problem['identity']=='unavailable'
    else:
        assert problem['local_time'] is None
    assert not any(batch.checked or batch.checkpoint for batch in values)


@pytest.mark.parametrize('resume',[False,True])
def test_readable_own_text_next_to_opaque_attachment_can_anchor_boundary(page,tmp_path,resume):
    from tests.test_observed_history_dom import empty_day_setup
    checkpoint=None
    if resume:
        adapter,budget=empty_day_setup(page,tmp_path/'baseline')
        values=list(read_observed(adapter,budget))
        checkpoint=next(v.checkpoint for v in reversed(values) if v.checkpoint)
    adapter,budget=empty_day_setup(page,tmp_path/'opaque')
    page.locator('[data-id="GROUP-A1"] .bubbleContent, [data-id="GROUP-B1"] .bubbleContent').evaluate_all(
        'ns=>ns.forEach(n=>n.insertAdjacentHTML("afterbegin","<div class=attaches><section>Opaque fixture</section></div>"))')
    values=list(read_observed(adapter,budget,checkpoint=checkpoint))
    assert any(v.checked for v in values)
    assert not any(v.observations or v.card_problems for v in values)


def test_empty_visible_placeholder_next_to_opaque_attachment_is_not_a_read(page,tmp_path):
    adapter,budget=reader(page,tmp_path,())
    page.locator('[data-id="GROUP-A1"] .bubbleContent > .text').evaluate(
        'n=>{n.style.minHeight="20px"; n.textContent=" "; '
        'n.insertAdjacentHTML("beforebegin","<div class=attaches><section>Unknown attachment</section></div>")}')
    values=list(read_observed(adapter,budget))
    problem,=[p for batch in values for p in batch.card_problems]
    assert problem['reason']=='own_body_content_unconfirmed'
    read={o.key.source_message_id for batch in values for o in batch.observations}
    assert 'GROUP-A1' not in read and 'GROUP-B1' in read
    assert not any(batch.checked or batch.checkpoint for batch in values)

@pytest.mark.parametrize('change', ['preview','album','album_text','album_replacement','album_other_attribute','text','replacement'])
def test_lazy_preview_rescan_keeps_full_confirmation(page,tmp_path,change):
    from dataclasses import asdict
    from max_logistics_collector.experiment import ExperimentError
    from max_logistics_collector.storage import MessageKey

    adapter,budget=reader(page,tmp_path,())
    targets=('GROUP-A1','GROUP-A2','GROUP-A3','GROUP-B1')
    for target in targets:
        page.locator(f'[data-id="{target}"]').evaluate("""n=>{
            n.dataset.fixtureKey=n.dataset.id;
            n.removeAttribute('data-id');
            const b=n.querySelector('.bubbleContent');
            for(const child of [...b.children]) if(child.matches('.media,.text'))child.remove();
            b.insertAdjacentHTML('afterbegin','<div class="text">Synthetic original</div>'+
                '<div class="media"><div class="grid"><button class="tile">'+
                '<!--before--><div class="image-placeholder" style="width: 10px"><!--pending--></div> '+
                '</button></div></div>');
        }""")
        if change.startswith('album'):
            page.locator(f'[data-fixture-key="{target}"] .grid').evaluate(
                'grid=>grid.append(grid.firstElementChild.cloneNode(true),grid.firstElementChild.cloneNode(true))')
    traces=[];changed=set();observed=[]
    adapter._event=lambda stage,**kw:traces.append((stage,kw))
    def copy(node):
        value=node.evaluate("n=>n.dataset.fixtureKey || n.dataset.id")
        key=MessageKey(source_message_id=node.get_attribute("data-id") or value,**asdict(adapter.scope))
        if value in targets and value not in changed:
            changed.add(value)
            node.evaluate("""(n,kind)=>{
                for(const tile of n.querySelectorAll('.tile')){
                    const width=kind.startsWith('album')?'20px':'10px';
                    tile.innerHTML='<!--loaded--><div class="image-placeholder" style="width: '+width+'">'+
                      '<!--preview--><img class="image" src="data:,fixture" loading="lazy"><!--end--></div> ';
                }
                if(kind.endsWith('text'))n.querySelector('.bubbleContent > .text').textContent='Synthetic changed';
                if(kind.endsWith('replacement'))n.dataset.id='REPLACEMENT-'+n.dataset.fixtureKey;
                if(kind==='album_other_attribute')n.querySelector('.tile:last-child .image-placeholder').setAttribute('data-changed','other');
            }""",change)
            if change == 'album':
                return MessageKey(source_message_id='DISCARDED-'+value,**asdict(adapter.scope))
        return key
    adapter._copy_key=copy
    def run():
        for batch in read_observed(adapter,budget):
            observed.append(batch)
    if change in ('preview','album'):
        run()
        assert len(changed)==4
        assert any(v.checked for v in observed)
        assert {o.key.source_message_id for b in observed for o in b.observations}==set(targets)
        assert sum(1 for b in observed for _ in b.observations)==4
        assert all('DISCARDED-' not in str(b.checkpoint) for b in observed)
        assert all(o.text.value=='Synthetic original' for b in observed for o in b.observations)
        assert sum(stage=='read_window_rescan' and v['reason']=='media_preview_materialized' for stage,v in traces)==4
    else:
        with pytest.raises(ExperimentError,match='window_changed_during_reading'):
            run()
        assert not any(v.checked or v.checkpoint for v in observed)
        assert all(v.get('reason')!='media_preview_materialized' for stage,v in traces if stage=='read_window_rescan')
        assert sum(stage=='read_window_rescan' for stage,_ in traces)==3
        if change.endswith('replacement'):
            assert all(o.key.source_message_id.startswith('REPLACEMENT-')
                       for b in observed for o in b.observations)
        elif change.endswith('text'):
            assert all(o.text.value=='Synthetic changed' for b in observed for o in b.observations)


def test_preview_classifier_keeps_full_marker_with_trusted_types(page,tmp_path):
    from datetime import date
    from max_logistics_collector.card_failures import CardFailures

    adapter,_=reader(page,tmp_path,())
    target=page.locator('[data-id="GROUP-A2"]')
    target.evaluate("""n=>{
        n.removeAttribute('data-id'); n.dataset.testCard='trusted-types';
        n.querySelector('.bubbleContent').insertAdjacentHTML('afterbegin',
          '<div class=media><div class=grid><button class=tile><div class=image-placeholder></div></button></div></div>');
        const policy=document.createElement('meta');
        policy.httpEquiv='Content-Security-Policy';
        policy.content="require-trusted-types-for 'script'; trusted-types 'none'";
        document.head.append(policy);
    }""")
    assert page.evaluate("""() => {
        try {document.createElement('template').innerHTML='<span></span>'; return false;}
        catch (error) {return error.name==='TypeError';}
    }""")
    node=page.locator('[data-test-card="trusted-types"]').element_handle()
    failures=CardFailures(adapter,adapter.period)
    try:
        day=date(2026,11,13)
        before=failures.start(node,day)
        node.evaluate("""n=>{
            const image=document.createElement('img');
            image.className='image'; image.src='data:,fixture';
            n.querySelector('.image-placeholder').append(image);
        }""")
        after=failures.start(node,day,confirming=before['id'])
        assert not after['preview_materialized']
        assert after['id']!=before['id'] and after['instance']==before['instance']
        assert not before['reusable'] and not after['reusable']
    finally:
        node.dispose()


# Topology projected from five DOM snapshots. All labels, values and URLs are synthetic.
FILE_PREVIEW = """
<div class="attaches"><button class="container">
  <div class="fileIcon preview"><div class="image-placeholder">
    <img src="data:,fixture" alt="1311GOJMOI2">
  </div></div>
  <div class="title">1311GOJMOI2.txt</div><div class="info info--interactive">1311GOJMOI2</div>
</button></div>"""
QUOTE_AUTHOR = '<span class="author"><span class="name"><span class="text">Example</span></span></span>'
QUOTED_FILE = ('<div class="attach"><svg aria-hidden="true"><use href="#fixture"></use></svg>'
               '<span>1311GOJMOI2.txt</span></div>')
QUOTED_EMOJI = ('<span class="text">1311GOJMOI2 '
                '<span class="emoji" data-lexical-emoji="&#128578;"><div class="image-placeholder">'
                '<img src="data:,fixture" alt="1311GOJMOI2"></div></span></span>')


def quoted(fragment):
    return '<div class="link"><button class="mark">'+QUOTE_AUTHOR+fragment+'</button></div>'


@pytest.mark.parametrize(('fragment','own','error'), [
    (FILE_PREVIEW, None, None),
    (FILE_PREVIEW, '1411MOITJM2', None),
    (FILE_PREVIEW.replace('</button>', '<span>unidentified caption</span></button>'), None,
     'unsupported_attachment_structure'),
    (FILE_PREVIEW + 'unidentified direct text', None, 'own_text_outside_supported_slot'),
    (quoted(QUOTED_FILE), '1411MOITJM2', None),
    (quoted(QUOTED_FILE), 'ordinary report', None),
    (quoted(QUOTED_FILE), None, 'unsupported_quote_structure'),
    (quoted(QUOTED_FILE), 'hidden', 'unsupported_quote_structure'),
    (quoted(QUOTED_FILE), 'placeholder', 'own_body_content_unconfirmed'),
    (quoted(QUOTED_FILE.replace('</span>', '<b>unexpected</b></span>')), '1411MOITJM2',
     'unsupported_quote_structure'),
    (quoted(QUOTED_EMOJI), '1411MOITJM2', None),
    (quoted(QUOTED_EMOJI), 'ordinary report', None),
    (quoted(QUOTED_EMOJI), None, 'unsupported_quote_structure'),
    (quoted(QUOTED_EMOJI), 'hidden', 'unsupported_quote_structure'),
    (quoted(QUOTED_EMOJI), 'placeholder', 'own_body_content_unconfirmed'),
    (quoted(QUOTED_EMOJI.replace('</div>', '<button>unexpected</button></div>')), '1411MOITJM2',
     'unsupported_quote_structure'),
])
def test_observed_file_and_quote_preview_own_slot(page, fragment, own, error):
    from datetime import date
    from max_logistics_collector.flight_candidates import parse_candidates

    caption = '' if own is None else f'<span class="text">{own}</span>'
    if own == 'hidden':
        caption = '<span class="text" style="display:none">1411MOITJM2</span>'
    if own == 'placeholder':
        caption = '<span class="text" style="display:block;min-height:20px"> </span>'
    page.set_content('<div class="messageWrapper"><div class="bubble"><div class="bubbleContent">'+
                     fragment+caption+'</div></div></div>')
    node = page.locator('.messageWrapper').element_handle()
    try:
        if error:
            with pytest.raises(UIFieldUnavailable, match=error):
                own_reading(node, allow_opaque_attachment=True)
        else:
            text, shape = own_reading(node, allow_opaque_attachment=True)
            assert text == (own or '') and shape['text_count'] == int(own is not None)
            candidates = parse_candidates(text, date(2026, 11, 13))
            assert [candidate.raw for candidate in candidates] == (['1411MOITJM2'] if own=='1411MOITJM2' else [])
    finally:
        node.dispose()


def test_observed_previews_keep_coverage_and_unknown_branch_keeps_gap(page, tmp_path):
    adapter, budget = reader(page, tmp_path, ())
    cases = {'GROUP-A1': FILE_PREVIEW, 'GROUP-A2': quoted(QUOTED_FILE)+'<span class="text">1411MOITJM2</span>',
             'GROUP-A3': quoted(QUOTED_EMOJI)+'<span class="text">ordinary report</span>'}

    def install(adapter):
        from dataclasses import asdict
        from max_logistics_collector.storage import MessageKey

        # Isolate the window proof from native menu positioning. The adjacent
        # attachment test uses the real owned-menu and clipboard route.
        adapter._copy_key = lambda node: MessageKey(
            source_message_id=node.get_attribute('data-id'), **asdict(adapter.scope))
        for message, content in cases.items():
            page.locator(f'[data-id="{message}"] .bubbleContent').evaluate("""(body, content)=>{
                body.querySelectorAll(':scope > .text, :scope > .media').forEach(n=>n.remove());
                body.insertAdjacentHTML('afterbegin',content);
            }""", content)

    install(adapter)
    batches = list(read_observed(adapter, budget))
    observations = [o for b in batches for o in b.observations]
    texts = {o.key.source_message_id: o.text.value for o in observations}
    assert len(texts) == len(observations)
    assert all(texts[key] == expected for key, expected in
               [('GROUP-A1',''), ('GROUP-A2','1411MOITJM2'), ('GROUP-A3','ordinary report')])
    assert any(batch.checked for batch in batches) and not any(batch.card_problems for batch in batches)

    adapter, budget = reader(page, tmp_path/'unknown', ('GROUP-A2',))
    install(adapter)
    batches = list(read_observed(adapter, budget))
    assert any(p['reason']=='unrecognized_body_child' for batch in batches for p in batch.card_problems)
    assert not any(batch.checked or batch.checkpoint for batch in batches)

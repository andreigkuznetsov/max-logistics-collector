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
        assert result.technical_journal_saved
        assert any('1' in line for line in result_lines(result) if 'Не удалось прочитать сообщений' in line)
        assert result.message_counts.get('inserted',0)==(3 if number==0 else 0)
        from max_logistics_collector.flight_corrections import CorrectionSession
        with CorrectionSession(workspace) as session:
            if number==0:
                chosen=next(row for row in session.projection().accepted if row.key[-1]=='GROUP-A1')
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
    assert all(v['card_problems'][0]['result']=='skipped' and v['read_errors']==1 for v in rows)



def test_missing_identity_does_not_invent_count(page,tmp_path):
    from max_logistics_collector.ui_recovery import UIExhausted
    workspace=prepare_workspace(tmp_path/'saved')
    adapter,budget=reader(page,tmp_path/'reader',('GROUP-A2',))
    original=adapter._copy_key
    def copy(node):
        if node.get_attribute('data-id')=='GROUP-A2':
            raise UIExhausted('copy_link',3,UIFieldUnavailable('synthetic_no_identity'))
        return original(node)
    adapter._copy_key=copy
    class Source:
        scope=SCOPE
        @contextmanager
        def open(self,*args):
            yield read_observed(adapter,budget)
    result=execute(workspace,Source(),PERIOD)
    assert result.status=='incomplete' and result.skipped_cards and result.read_errors is None
    assert not result.checked and result.card_problems[0]['identity']=='unavailable'

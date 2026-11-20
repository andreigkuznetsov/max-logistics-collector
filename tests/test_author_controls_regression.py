"""Run110-derived controls topology and synthetic scroll/detachment safety."""
from dataclasses import replace
import pytest
from tests.test_copy_dialog import owned_menu,copy_source
from tests.test_ui_recovery import setup,scenario,local
from max_logistics_collector.ui_recovery import UIUnsafe,UITargetLost


def clipped_controls(adapter):
    # Observed controls were above the history viewport while the tall media
    # card remained connected/partly visible. Keep the existing native DOM.
    adapter.page.evaluate("""()=>{
        const root=document.querySelector('.history .scrollListScrollable');
        root.style.height='240px';root.style.overflow='auto';
        const card=root.querySelectorAll('.messageWrapper')[1];
        card.style.height='800px';card.style.position='relative';
        const controls=card.querySelector('.messageControls');
        controls.style.position='absolute';controls.style.top='0';controls.style.right='0';
    }""")


def test_prepare_controls_before_irreversible_native_api(setup,monkeypatch):
    from playwright.sync_api import Locator,TimeoutError
    with local(setup,recovery=True) as (a,*rest):
        owned_menu(a);clipped_controls(a);original=Locator.click;native_hover=Locator.hover;prepared=[]
        def hover(locator,*args,**kwargs):
            result=native_hover(locator,*args,**kwargs)
            if '.messageControls' in str(locator):locator.evaluate('n=>n.__nativePrepared=true')
            return result
        monkeypatch.setattr(Locator,'hover',hover)
        def click(locator,*args,**kwargs):
            controls=locator.evaluate('n=>!!n.closest(".messageControls")')
            if controls:
                hovered=locator.evaluate('n=>n.__nativePrepared===true')
                prepared.append(hovered)
                if not hovered:
                    # Observed run110: controls detach during click auto-scroll;
                    # no completed trusted input may be inferred from a timeout.
                    locator.evaluate('n=>n.remove()')
                    raise TimeoutError('synthetic controls detached during scroll')
            return original(locator,*args,**kwargs)
        monkeypatch.setattr(Locator,'click',click)
        assert copy_source(a).source_message_id=='SOURCE'
        assert prepared==[True]
        assert a.page.evaluate('window.sourceInputs')==1


@pytest.mark.parametrize('changed',[False,True])
def test_controls_preflight_detachment_never_replays_uncertain_click(setup,monkeypatch,changed):
    from playwright.sync_api import Locator,Error
    with local(setup,recovery=True) as (a,*rest):
        owned_menu(a);clipped_controls(a);original=Locator.hover;preflights=[]
        def hover(locator,*args,**kwargs):
            if '.messageControls' in str(locator):
                preflights.append(1)
                if len(preflights)==1:
                    locator.evaluate("""(n,changed)=>{
                        const card=n.closest('.messageWrapper');
                        if(changed){card.replaceWith(card.cloneNode(true));return;}
                        const parent=n.parentElement;n.remove();parent.append(n);
                    }""",changed)
                    raise Error('synthetic controls detached before any click invocation')
            return original(locator,*args,**kwargs)
        monkeypatch.setattr(Locator,'hover',hover)
        if changed:
            with pytest.raises(UITargetLost):copy_source(a)
            assert a.page.evaluate('window.sourceInputs')==0
        else:
            assert copy_source(a).source_message_id=='SOURCE'
            assert a.page.evaluate('window.sourceInputs')==1
            assert len(preflights)==2


def test_static_native_reason_is_specific_private_and_nonretryable():
    from max_logistics_collector.refresh_process import outcome
    from max_logistics_collector.support_details import project
    from max_logistics_collector.refresh_presentation import stop_text
    from max_logistics_collector.message_refresh import RefreshResult
    code='copy_native_input_state_unconfirmed'
    assert outcome(UIUnsafe(code))==dict(auth=False,retryable=False,code=code)
    projected=project(dict(stop_reason=code,stop_stage='author_enrichment'),{'checked_intervals':0})
    assert projected['stop_reason']==code
    result=RefreshResult('incomplete',None,stop_reason=code,stop_stage='author_enrichment')
    text=stop_text(result)
    assert 'автора' in text and 'повтор' in text and 'завершение чтения' not in text
    assert outcome(UIUnsafe('PRIVATE_MESSAGE token=SECRET'))['code']=='UIUnsafe'


def test_native_unsafe_reason_survives_supervisor_journal_and_ui(tmp_path):
    from tests.test_refresh_process import source,fault,attempts,PERIOD
    from max_logistics_collector.synthetic_demo import prepare_workspace
    from max_logistics_collector.message_refresh import execute
    from max_logistics_collector.refresh_presentation import result_lines
    from max_logistics_collector.support_export import read
    import json
    s=source(tmp_path,fault('support_native_input_unconfirmed'))
    workspace=prepare_workspace(tmp_path/'data');result=execute(workspace,s,PERIOD)
    assert result.status=='incomplete' and not result.checked
    assert result.stop_reason=='copy_native_input_state_unconfirmed'
    assert result.stop_stage=='author_enrichment' and len(attempts(s))==1
    lines=result_lines(result)
    assert any('автора' in line and 'повтор' in line for line in lines)
    records,missing=read(workspace);assert not missing
    assert records[-1]['stop_reason']==result.stop_reason
    assert records[-1]['attempts'][0]['reason']==result.stop_reason
    assert records[-1]['attempts'][0]['recovery_scheduled'] is False


@pytest.mark.parametrize('stage,reason',[('save_messages','operation_exception'),('backup','final_backup_failed')])
def test_later_owner_failure_is_not_replaced_by_worker_context(stage,reason):
    from max_logistics_collector.message_refresh import RefreshResult
    from max_logistics_collector.support_details import failure_context
    result=RefreshResult('incomplete',None,stop_stage=stage,stop_reason=reason)
    assert failure_context(result,[dict(stage='author_enrichment',reason='copy_native_input_state_unconfirmed')])==(stage,None)

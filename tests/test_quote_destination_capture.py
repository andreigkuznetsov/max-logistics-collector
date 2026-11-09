"""Transient observed highlight, real-shaped sanitized DOM; never MAX."""
from dataclasses import replace
import pytest
from tests.test_copy_dialog import setup,scenario,local
from tests.test_ui_recovery import install
from max_logistics_collector.history_reply import confirm_relation
from max_logistics_collector.storage import MessageKey

KEY=MessageKey('max','max_link','TEST-CHAT','REPLY')


def test_marker_expires_during_diagnostics_but_captured_card_still_confirms(setup):
    with local(setup,recovery=True) as (a,*rest):
        install(a);a.contract=replace(a.contract,timeout_ms=30000);records={}
        def save(name,value):
            records[name]=value
            if name=='navigation-target.json':
                assert value['count']==1 and len(value['matches'])==1
                a.page.evaluate("()=>document.querySelectorAll('.bubble--highlighted').forEach(n=>n.classList.remove('bubble--highlighted'))")
                # Fail the old second resolution promptly; no production timeout change.
                a.page.set_default_timeout(200)
        result=confirm_relation(a,KEY,'Reply own body',guard=lambda:None,save=save)
        assert result['state']=='confirmed' and result['source'].source_message_id=='SOURCE'
        assert records['navigation-target.json']['count']==1
        assert a.page.locator('.bubble--highlighted').count()==0
        assert a.page.evaluate('window.quoteClicks')==1


@pytest.mark.parametrize('mode',['replaced','removed'])
def test_destination_replaced_after_capture_never_substitutes_neighbour(setup,monkeypatch,mode):
    with local(setup,recovery=True) as (a,*rest):
        install(a);a.contract=replace(a.contract,timeout_ms=30000);copies=[];native=a._copy_key;captured=[]
        def copy(node):
            if captured:copies.append(1)
            return native(node)
        monkeypatch.setattr(a,'_copy_key',copy)
        def save(name,value):
            if name=='navigation-target.json':
                captured.append(True)
                a.page.evaluate("mode=>{const n=document.querySelector('.bubble--highlighted').closest('.messageWrapper');if(mode==='replaced')n.replaceWith(n.cloneNode(true));else n.remove();}",mode)
        with pytest.raises(Exception,match='reply_navigation_target_lost'):
            confirm_relation(a,KEY,'Reply own body',guard=lambda:None,save=save)
        assert captured==[True] and copies==[] and a.page.evaluate('window.quoteClicks')==1


@pytest.mark.parametrize('count',[0,2])
def test_capture_cardinality_change_is_unfinished_without_destination_copy(setup,monkeypatch,count):
    from playwright.sync_api import Locator
    with local(setup,recovery=True) as (a,*rest):
        install(a);a.contract=replace(a.contract,timeout_ms=30000);native=Locator.element_handles;changed=[];records={}
        def handles(locator,*args,**kwargs):
            if 'bubble--highlighted' in locator._impl_obj._selector and not changed:
                changed.append(True)
                a.page.evaluate("count=>{const cards=[...document.querySelectorAll('.history .messageWrapper')];for(const n of document.querySelectorAll('.bubble--highlighted'))n.classList.remove('bubble--highlighted');if(count===2)for(const c of cards.slice(1))c.querySelector('.bubble').classList.add('bubble--highlighted');}",count)
            return native(locator,*args,**kwargs)
        monkeypatch.setattr(Locator,'element_handles',handles)
        result=confirm_relation(a,KEY,'Reply own body',guard=lambda:None,save=records.__setitem__)
        assert result['state']=='unresolved' and result['source'] is None
        assert changed and records['navigation-target.json']['count']==count
        assert a.page.evaluate('window.quoteClicks')==1


def test_failed_diagnostic_save_does_not_accept_destination(setup):
    with local(setup,recovery=True) as (a,*rest):
        install(a);a.contract=replace(a.contract,timeout_ms=30000)
        def save(name,value):
            if name=='navigation-target.json':raise OSError('synthetic destination evidence disk failure')
        with pytest.raises(OSError,match='destination evidence disk failure'):
            confirm_relation(a,KEY,'Reply own body',guard=lambda:None,save=save)
        assert a.page.evaluate('window.quoteClicks')==1


@pytest.mark.parametrize('mode',['moved','additional'])
def test_new_marker_on_another_card_cannot_change_destination(setup,mode):
    with local(setup,recovery=True) as (a,*rest):
        install(a);a.contract=replace(a.contract,timeout_ms=30000)
        def save(name,value):
            if name=='navigation-target.json':
                a.page.evaluate("mode=>{if(mode==='moved')document.querySelectorAll('.bubble--highlighted').forEach(n=>n.classList.remove('bubble--highlighted'));document.querySelectorAll('.history .messageWrapper')[2].querySelector('.bubble').classList.add('bubble--highlighted');}",mode)
        with pytest.raises(Exception,match='reply_navigation_target_lost'):
            confirm_relation(a,KEY,'Reply own body',guard=lambda:None,save=save)
        assert a.page.evaluate('window.quoteClicks')==1

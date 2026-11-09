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


@pytest.mark.parametrize('save_fails',[True,False])
def test_selected_handle_cleanup_preserves_failure_or_stops_before_commit(setup,monkeypatch,save_fails):
    from playwright.sync_api import ElementHandle,Locator
    from max_logistics_collector.ui_recovery import UIUnsafe
    with local(setup,recovery=True) as (a,*rest):
        install(a);a.contract=replace(a.contract,timeout_ms=30000)
        active=[];disposed=[];selected=[];native=ElementHandle.dispose;native_handles=Locator.element_handles;original=OSError('original destination persistence')
        def handles(locator,*args,**kwargs):
            found=native_handles(locator,*args,**kwargs)
            if 'bubble--highlighted' in locator._impl_obj._selector and len(found)==1:selected[:]=found
            return found
        monkeypatch.setattr(Locator,'element_handles',handles)
        def dispose(item):
            result=native(item)
            if active and selected and item is selected[0] and not disposed:
                disposed.append(True);raise RuntimeError('selected destination dispose failure')
            return result
        monkeypatch.setattr(ElementHandle,'dispose',dispose)
        def save(name,value):
            if name=='navigation-target.json':
                active.append(True)
                if save_fails:raise original
        if save_fails:
            with pytest.raises(OSError) as caught:
                confirm_relation(a,KEY,'Reply own body',guard=lambda:None,save=save)
            assert caught.value is original
            assert any('reply_relation_handle_cleanup_failed' in n for n in original.__notes__)
        else:
            with pytest.raises(UIUnsafe,match='reply_relation_handle_cleanup_unconfirmed'):
                confirm_relation(a,KEY,'Reply own body',guard=lambda:None,save=save)
        assert disposed==[True] and a.page.evaluate('window.quoteClicks')==1

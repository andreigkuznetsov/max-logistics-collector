"""Observed geometry regression; local fulfilled HTML, no real MAX or profile."""
from pathlib import Path
from types import SimpleNamespace
import time
import pytest
from tests.test_refresh_diagnostic import page
from max_logistics_collector.chat_navigation import ChatNavigator
from max_logistics_collector.experiment import ExperimentError
from max_logistics_collector.storage import MessageKey

HTML = (Path(__file__).parent/'fixtures/navigation_tall_tail.html').read_text(encoding='utf8')

def navigator(page):
    page.set_viewport_size(dict(width=1280,height=720));page.set_content(HTML)
    copied=[]
    def copy(node):
        # Independent final geometry assertion before any identity can be returned.
        bounds=node.bounding_box();root=page.locator('.history').bounding_box()
        assert bounds['y']>=root['y'] and bounds['y']+bounds['height']<=root['y']+root['height']
        copied.append(node.get_attribute('data-id'))
        return MessageKey('max','max_link','SYNTHETIC',copied[-1])
    adapter=SimpleNamespace(page=page,expected_title='SYNTHETIC',contract=SimpleNamespace(
        timeline='.history',message='.messageWrapper',chat_title='#title'),
        _timeline=lambda:page.locator('.history'),_copy_key=copy)
    return ChatNavigator(adapter,deadline=time.monotonic()+10),copied

def test_tall_tail_positions_nearest_fit_card_before_identity(page):
    nav,copied=navigator(page)
    assert page.locator('.tail').bounding_box()['height']>600
    result=nav._confirm()
    assert result['confirmed'] and copied==['SAFE']
    assert result['confirmation_scrolls']==1

def test_no_fit_card_keeps_full_visibility_guard_and_never_copies(page):
    nav,copied=navigator(page)
    page.locator('.small').evaluate("n=>n.style.height='700px'")
    with pytest.raises(ExperimentError,match='navigation_no_fully_visible_card'):nav._confirm()
    assert not copied

def test_visible_card_does_not_scroll(page):
    nav,copied=navigator(page);page.locator('.history').evaluate('n=>n.scrollTop=0')
    result=nav._confirm()
    assert result['confirmed'] and copied==['SAFE']
    assert result.get('confirmation_scrolls',0)==0


def test_positioning_is_bounded_and_never_copies_a_clipped_card(page, monkeypatch):
    nav,copied=navigator(page);attempts=[]
    monkeypatch.setattr(nav,'_position_confirmation_card',lambda node:attempts.append(True))
    with pytest.raises(ExperimentError,match='navigation_no_fully_visible_card'):nav._confirm()
    assert len(attempts)==2 and not copied


def test_title_change_during_positioning_refuses_identity(page, monkeypatch):
    nav,copied=navigator(page);position=nav._position_confirmation_card
    def changed(node):
        position(node);page.locator('#title').evaluate("n=>n.textContent='OTHER'")
    monkeypatch.setattr(nav,'_position_confirmation_card',changed)
    with pytest.raises(ExperimentError,match='navigation_title_changed'):nav._confirm()
    assert not copied


def test_bounded_runtime_charges_positioning_to_shared_scroll_budget(page,tmp_path):
    from tests.test_refresh_diagnostic import html,adapter,Limits
    from max_logistics_collector.refresh_diagnostic import select_chat
    page.set_viewport_size(dict(width=1280,height=720));page.set_content(html())
    page.evaluate('''()=>{
        const root=document.querySelector('.history');root.style.cssText='position:fixed;top:120px;bottom:0;height:auto;width:809px;overflow:auto';
        const cards=root.querySelectorAll('.messageWrapper');cards[0].style.height='162px';
        cards[1].style.height='611.546875px';cards[1].style.marginBottom='83.25px';root.scrollTop=root.scrollHeight;
    }''')
    a,b=adapter(page,tmp_path,Limits(seconds=15));deadline=b.deadline
    result=select_chat(a,b,a.diagnostics)
    assert result['confirmed'] and b.scrolls==1 and b.copies==1
    assert b.deadline==deadline

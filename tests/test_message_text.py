"""Anonymized real emoji shape and synthetic edits; no MAX or user data."""
from pathlib import Path
import pytest
from max_logistics_collector.message_text import read_message_text
from max_logistics_collector.experiment import ExperimentError

@pytest.fixture
def page():
 from playwright.sync_api import sync_playwright
 with sync_playwright() as p:
  browser=p.chromium.launch(headless=True);page=browser.new_page()
  page.route('**/*',lambda route:route.abort())
  yield page
  browser.close()

def markup(name):return (Path(__file__).parent/'fixtures'/('message-emoji-'+name+'.html')).read_text(encoding='utf-8')

def test_saved_before_after_raw_difference_and_one_semantic_value(page):
 raw=[];semantic=[]
 for state in ('before','after'):
  page.set_content('<style>.text{white-space:pre-wrap}</style>'+markup(state))
  node=page.locator('.text').element_handle()
  try:raw.append(node.inner_text());semantic.append(read_message_text(node))
  finally:node.dispose()
 assert raw==['Anonymous caption','Anonymous caption '], 'old innerText path reproduces defect'
 assert semantic==['Anonymous caption😀','Anonymous caption😀']

@pytest.mark.parametrize('body,expected',[
 ('  First  <span data-lexical-emoji="😀"><i>ignored</i> </span>  last  ','  First  😀  last  '),
 ('A\n\n<span data-lexical-emoji="😀"> </span>\n B\n','A\n\n😀\n B\n'),
 ('A<br><span data-lexical-emoji="😀"> </span><br><br>B','A\n😀\n\nB'),
 ('<b>before</b> <span data-lexical-emoji="👩🏽‍💻">wrong</span><a> after</a>','before 👩🏽‍💻 after'),
 ('<span data-lexical-emoji="😀"><span data-lexical-emoji="">ignored</span> </span><span data-lexical-emoji="😃"> </span>','😀😃'),
 ('<div>first😀</div><div>last<span data-lexical-emoji="😃"> </span></div>','first😀\nlast😃'),
 ('<p>first<span data-lexical-emoji="😀"> </span></p><p>last</p>','first😀\n\nlast'),
 ('  Plain\n text  ','  Plain\n text  '),
])
def test_author_whitespace_hard_breaks_order_and_sequences(page,body,expected):
 page.set_content('<span class=text style="white-space:pre-wrap">'+body+'</span>')
 node=page.locator('.text').element_handle()
 try:assert read_message_text(node)==expected
 finally:node.dispose()

@pytest.mark.parametrize('edit',['text','emoji','outside_space'])
def test_real_change_remains_visible(page,edit):
 page.set_content(markup('after'));node=page.locator('.text').element_handle()
 try:
  before=read_message_text(node)
  node.evaluate("""(n,edit)=>{if(edit==='text')[...n.childNodes].find(x=>x.nodeType===3&&x.nodeValue).nodeValue+='!';
   else if(edit==='emoji')n.querySelector('[data-lexical-emoji]').setAttribute('data-lexical-emoji','😃');
   else n.append(document.createTextNode(' '));}""",edit)
  assert read_message_text(node)!=before
 finally:node.dispose()

def test_empty_descriptor_fails_without_guessing_img_alt(page):
 page.set_content('<span class=text>X<span data-lexical-emoji=""><img alt="😀"> </span></span>')
 node=page.locator('.text').element_handle()
 try:
  with pytest.raises(ExperimentError,match='message_emoji_value_unconfirmed') as caught:read_message_text(node)
  assert 'count' in caught.value.__notes__[0] and 'data-lexical-emoji' in caught.value.__notes__[0]
 finally:node.dispose()

def test_reply_quote_uses_same_emoji_semantics_and_retains_raw_evidence(page):
 from max_logistics_collector.reply_ui import read_reply,DEFAULT_SETTINGS
 html=(Path(__file__).parent/'reply-composer-open.html').read_text(encoding='utf-8')
 page.set_content(html)
 panel=page.locator(DEFAULT_SETTINGS['composer']).locator(DEFAULT_SETTINGS['panel'])
 panel.locator(':scope > .content').evaluate('(n,h)=>n.innerHTML=h',markup('after'))
 value=read_reply(page,DEFAULT_SETTINGS,'Anonymous caption😀')
 assert value['quote_matches'] and value['quote_semantic']=='Anonymous caption😀'
 assert value['quote_raw']=='Anonymous caption '

"""Read-only composer evidence for the one-off reply-panel experiment."""

DEFAULT_SETTINGS={
    'composer':'[data-testid="composer"]',
    'editor':'[role="textbox"][data-lexical-editor="true"]',
    'panel':'.action:has(> .title):has(> button.close use[href="#icon_cross"])',
    'close':'button.close:has(use[href="#icon_cross"])',
}

EDITOR_JS=r'''s=>{
 const visible=n=>{const r=n.getBoundingClientRect(),c=getComputedStyle(n);return r.width>0&&r.height>0&&c.visibility!=='hidden'&&c.display!=='none';};
 const candidates='[contenteditable],[role="textbox"],[data-lexical-editor],textarea';
 const roots=[...document.querySelectorAll(s.composer||'[data-testid="composer"]')].filter(visible);
 const root=roots.length===1?roots[0]:null;
 const globals=[...document.querySelectorAll(candidates)].filter(visible);
 const editable=n=>n.isContentEditable || (n.tagName==='TEXTAREA'&&!n.disabled&&!n.readOnly);
 const chosen=root?[...root.querySelectorAll(s.editor||candidates)].filter(n=>visible(n)&&editable(n)):[];
 const inside=root?[...root.querySelectorAll(candidates)].filter(n=>visible(n)&&editable(n)):[];
 const describe=n=>({tag:n.tagName,classes:[...n.classList],role:n.getAttribute('role'),
   contenteditable:n.getAttribute('contenteditable'),isContentEditable:n.isContentEditable,
   aria_placeholder:n.getAttribute('aria-placeholder'),lexical:n.getAttribute('data-lexical-editor'),
   raw_text:n.textContent,raw_value:n.tagName==='TEXTAREA'?n.value:null,rendered_text:n.innerText,
   empty_structure:[...n.querySelectorAll('*')].every(e=>['P','DIV','BR'].includes(e.tagName)
     && e.getAttribute('contenteditable')!=='false'&&!e.hasAttribute('data-lexical-decorator')),
   html:n.outerHTML.slice(0,16000),visible:true});
 const editor=inside.length===1?inside[0]:null;
 const replyLeaves=root?[...root.querySelectorAll('*')].filter(n=>visible(n)&&[...n.childNodes].some(c=>c.nodeType===3&&/Ответ для/.test(c.textContent))):[];
 const replyBranches=root?[...new Set(replyLeaves.map(n=>{let p=n;
    while(p.parentElement&&p.parentElement!==root&&!p.parentElement.contains(editor))p=p.parentElement;
    return p;}))]:[];
 const inReply=n=>replyBranches.some(p=>p===n||p.contains(n));
 const activeReply=replyLeaves.length>0;
 const files=[...document.querySelectorAll('input[type=file]')].reduce((sum,n)=>sum+n.files.length,0);
 const media=root?[...root.querySelectorAll('img,video,audio,canvas,[data-attachment],[class*="filePreview" i],[class*="attachment" i]')]
   .filter(n=>!inReply(n)):[];
 const inputBranch=root&&editor?[...root.children].find(n=>n.contains(editor)):null;
 const extraBranches=[];
 if(root&&editor){
  for(let current=editor;current&&current!==root;current=current.parentElement){
   const parent=current.parentElement;if(!parent)break;
   for(const sibling of parent.children){
    if(sibling===current||inReply(sibling)||!visible(sibling))continue;
    const placeholder=sibling.classList.contains('placeholder')&&sibling.textContent.trim()===(editor.getAttribute('aria-placeholder')||'');
    const toolbar=sibling.classList.contains('btn')&&sibling.querySelector('button')&&sibling.textContent.trim()===''&&
       [...sibling.querySelectorAll('*')].every(n=>['DIV','BUTTON','svg','path','use','SVG','PATH','USE'].includes(n.tagName)||(n.tagName==='INPUT'&&n.type==='file'));
    const decoration=sibling.textContent===''&&[sibling,...sibling.querySelectorAll('*')].every(n=>['DIV','SPAN'].includes(n.tagName));
    if(!placeholder&&!toolbar&&!decoration)extraBranches.push(sibling);
   }
  }
 }
 const foreignDialogs=[...document.querySelectorAll('[role="dialog"]')].filter(n=>visible(n)&&(!root||!root.contains(n)));
 const globalEditors=globals.filter(editable);
 return {roots:roots.length,selected:chosen.length,editable_count:inside.length,
  global_editor_count:globalEditors.length,editors:inside.map(describe),global_editors:globalEditors.map(describe),
  files,media:media.length,extra_branches:extraBranches.map(n=>({tag:n.tagName,classes:[...n.classList],html:n.outerHTML.slice(0,16000)})),
  foreign_dialogs:foreignDialogs.length,activeReply,reply:activeReply,
  panel:s.panel&&root?[...root.querySelectorAll(s.panel)].filter(visible).length:null,
  composer_html:root?root.outerHTML.slice(0,60000):null,
  candidates:globals.slice(0,12).map(n=>({...describe(n),parents:(()=>{let p=n.parentElement;const a=[];
     for(let i=0;p&&i<7;i++,p=p.parentElement){a.push({tag:p.tagName,classes:[...p.classList],html:p.outerHTML.slice(0,22000)});if(p===root)break;}return a;})()})),
  reply_candidates:replyLeaves.slice(0,8).map(n=>({text:n.innerText,html:n.outerHTML,
      parents:[n.parentElement,n.parentElement?.parentElement,n.parentElement?.parentElement?.parentElement]
       .filter(Boolean).map(p=>({tag:p.tagName,classes:[...p.classList],html:p.outerHTML.slice(0,22000)}))}))};
}'''

def assert_no_user_input(state):
    # textContent ignores layout-only newlines from <p><br></p>. Any actual text,
    # including a user space or zero-width character, remains a draft.
    for editor in state['global_editors']:
        if editor['raw_text'] or editor['raw_value'] or not editor['empty_structure']:
            raise RuntimeError('user_editor_content_present_do_not_touch')
    if state['files'] or state['media']:
        raise RuntimeError('user_attachment_present_do_not_touch')
    if state['foreign_dialogs']:
        raise RuntimeError('foreign_dialog_unconfirmed_do_not_touch')
    if state['extra_branches']:
        raise RuntimeError('composer_extra_content_unconfirmed_do_not_touch')

def assert_editor(state):
    """Recognized editable composer is required even while our reply is open."""
    assert_no_user_input(state)
    if state['roots']!=1 or state['selected']!=1 or state['editable_count']!=1:
        raise RuntimeError('composer_editor_not_unique_or_unconfirmed')


def assert_empty(state,*,configured=True):
    assert_no_user_input(state)
    if state['activeReply']:raise RuntimeError('user_reply_draft_present_do_not_touch')
    if configured:assert_editor(state)

def ready(state):
    try:assert_empty(state)
    except RuntimeError:return False
    return True

def read_quote_text(quote):
    from .message_text import read_message_text
    element=quote.element_handle()
    try:return read_message_text(element,plain='textContent')
    finally:element.dispose()


def read_reply(page,settings,expected_text=None):
    import re
    candidates=page.locator(settings['composer'])
    roots=[candidates.nth(i) for i in range(candidates.count()) if candidates.nth(i).is_visible()]
    if len(roots)!=1:raise RuntimeError('reply_composer_not_unique')
    candidates=roots[0].locator(settings['panel'])
    visible=[candidates.nth(i) for i in range(candidates.count()) if candidates.nth(i).is_visible()]
    if len(visible)!=1:raise RuntimeError('reply_panel_not_unique')
    panels=visible[0]
    title=panels.locator(':scope > .title');quote=panels.locator(':scope > .content')
    cross=panels.locator(settings['close'])
    if title.count()!=1 or quote.count()!=1 or cross.count()!=1 or not cross.is_visible():
        raise RuntimeError('reply_fields_or_cross_not_unique')
    raw_title=title.inner_text();match=re.fullmatch(r'Ответ для\s+(.+)',raw_title.strip())
    if not match or not match[1].strip():raise RuntimeError('reply_name_unconfirmed')
    raw_quote=quote.text_content() or ''
    semantic_quote=read_quote_text(quote)
    if expected_text is not None and semantic_quote.strip()!=expected_text.strip():
        raise RuntimeError('reply_quote_mismatch')
    return {'name':match[1].strip(),'title_raw':raw_title,'quote_raw':raw_quote,'quote_rendered':quote.inner_text(),
            'quote_semantic':semantic_quote,
            'quote_matches':expected_text is None or semantic_quote.strip()==expected_text.strip(),
            'panel_html':panels.evaluate('n=>n.outerHTML'),
            'panel_attributes':panels.evaluate('n=>Object.fromEntries([...n.attributes].map(a=>[a.name,a.value]))'),
            'panel_links':panels.locator('a[href]').evaluate_all('ns=>ns.map(n=>n.getAttribute("href"))'),
            'cross_unique_inside_panel':True,'cross_aria_label':cross.get_attribute('aria-label')}

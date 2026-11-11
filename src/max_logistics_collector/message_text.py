"""Own-message text with the observed Lexical emoji widget represented once."""
import json
from .experiment import ExperimentError


MESSAGE_TEXT_JS=r"""(root,plain)=>{
 if(!root.hasAttribute('data-lexical-emoji')&&!root.querySelector('[data-lexical-emoji]'))return {text:root[plain]};
 const invalid=[];
 const tokens=[];
 const read=n=>{
   if(n.nodeType===Node.TEXT_NODE){tokens.push(n.nodeValue);return;}
   if(n.nodeType!==Node.ELEMENT_NODE)return;
   if(n.hasAttribute('data-lexical-emoji')){
     const value=n.getAttribute('data-lexical-emoji');
     if(!value)invalid.push(n);
     tokens.push(value||'');return;
   }
   if(n.tagName==='BR'){tokens.push('\n');return;}
   const block=n!==root&&['block','list-item','flex','grid','flow-root','table-row'].includes(getComputedStyle(n).display);
   const breaks=n.tagName==='P'?2:1;
   if(block)tokens.push({breaks});
   for(const child of n.childNodes)read(child);
   if(block)tokens.push({breaks});
 };
 read(root);
 let text='',pending=0;
 for(const token of tokens){
   if(typeof token!=='string'){pending=Math.max(pending,token.breaks);continue;}
   if(!token.length)continue;
   // Required block boundaries are separate from literal author whitespace.
   // Never remove a text-node character or a hard BR to collapse boundaries.
   if(text&&pending){const present=text.match(/\n*$/)[0].length+token.match(/^\n*/)[0].length;
     text+='\n'.repeat(Math.max(0,pending-present));}
   text+=token;pending=0;
 }
 if(invalid.length)return {error:'message_emoji_value_unconfirmed',selector:'[data-lexical-emoji]',count:invalid.length,
   matches:invalid.slice(0,3).map(n=>({attributes:Object.fromEntries([...n.attributes].map(a=>[a.name,a.value])),html:n.outerHTML.slice(0,1000)}))};
 return {text};
}"""


def read_message_text(node, *, plain='innerText'):
    """No live DOM edits, trim, Unicode normalization or widget-child fallback.

    MAX's observed pre-wrap markup carries author whitespace in text nodes and
    hard breaks. Emoji descriptors replace their entire technical subtree.
    The existing rendered-text behavior is retained for fields without widgets.
    """
    if plain not in ('innerText','textContent'):raise ValueError('unsupported_plain_text_representation')
    result=node.evaluate(MESSAGE_TEXT_JS,plain)
    if result.get('error'):
        error=ExperimentError(result['error'])
        error.add_note('message_text_evidence: '+json.dumps(result,ensure_ascii=True))
        raise error
    if not isinstance(result.get('text'),str):
        raise ExperimentError('message_text_unconfirmed')
    return result['text']

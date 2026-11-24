"""Author evidence on the existing adapter; no Store, guessed names or quote authors."""
from dataclasses import dataclass

from .experiment import ExperimentError
from .storage import AuthorReading
from .reply_author import OWN_HEADER_JS


@dataclass(frozen=True)
class GroupAuthorContract:
    """Only the existing sequence proof; no avatar/profile input is enabled."""
    group_sequence: str
    group_item: str
    group_card: str
    group_first: str
    group_last: str

    def __post_init__(self):
        if any(not isinstance(v,str) or not v.strip() for v in self.__dict__.values()):
            raise ExperimentError('incomplete_author_group_contract')


@dataclass(frozen=True)
class AuthorContract:
    avatar:str
    profile:str
    profile_name:str
    profile_close:str
    unavailable:str|None=None
    group:str|None=None
    group_first:str|None=None
    group_last:str|None=None
    verify_headers:bool=False
    group_sequence:str|None=None
    group_item:str|None=None
    group_card:str|None=None

    def __post_init__(self):
        if type(self.verify_headers) is not bool:raise ExperimentError('invalid_author_contract')
        for name in ('avatar','profile','profile_name','profile_close'):
            if not isinstance(getattr(self,name),str) or not getattr(self,name).strip():
                raise ExperimentError('invalid_author_contract')
        if self.unavailable is not None and (not isinstance(self.unavailable,str) or not self.unavailable.strip()):
            raise ExperimentError('invalid_author_contract')
        if self.group_sequence is not None:
            if self.group is not None:raise ExperimentError('conflicting_author_group_modes')
            if not all(isinstance(x,str) and x.strip() for x in
                (self.group_sequence,self.group_item,self.group_card,self.group_first,self.group_last)):
                raise ExperimentError('incomplete_author_group_contract')
            if not self.verify_headers:raise ExperimentError('sequence_group_requires_profile_verification')
        else:
            if self.group_item is not None or self.group_card is not None:raise ExperimentError('incomplete_author_group_contract')
            group=[self.group,self.group_first,self.group_last]
            if any(x is not None for x in group) and not all(isinstance(x,str) and x.strip() for x in group):
                raise ExperimentError('incomplete_author_group_contract')


def one(root,selector,*,optional=False,reason='author_element_not_unique'):
    """Native CSS descendants, fixed handle. No locator-engine scope escape."""
    result=root.evaluate_handle('''(n,s)=>{const found=n.querySelectorAll(s);
        return {count:found.length,node:found.length===1?found[0]:null};}''',selector)
    count_handle=result.get_property('count')
    try:count=count_handle.json_value()
    finally:count_handle.dispose()
    node_handle=result.get_property('node')
    node=node_handle.as_element()
    result.dispose()
    if count!=1:
        node_handle.dispose()
        if optional and count==0:return None
        raise ExperimentError(reason)
    return node


_SEQUENCE_OWNER_JS='''(target,c)=>{
    const ownHeader='''+OWN_HEADER_JS+''';
    const fail=reason=>({owner:null,reason});
    const root=target.closest(c.root),item=target.closest(c.item);
    if(!target.isConnected)return fail('group_target_detached');
    if(!root || !item || item.parentElement!==root)return fail('group_sequence_not_confirmed');
    const cardOf=p=>{
        if(!p || p.parentElement!==root || !p.matches(c.item))return null;
        const cards=[...p.querySelectorAll(c.card)];
        const days=[...p.querySelectorAll(c.day)];
        // Observed first item of a day contains its separator BEFORE the first
        // card. A separator inside a continuation or after a card is a break.
        if(days.length && (days.length!==1 || cards.length!==1 || !cards[0].matches(c.first) ||
                !(days[0].compareDocumentPosition(cards[0]) & Node.DOCUMENT_POSITION_FOLLOWING)))return null;
        return cards.length===1 && cards[0].closest(c.item)===p && cards[0].matches(c.message)?cards[0]:null;
    };
    let start=item,owner=null;
    for(let count=0;count<100;count++){
        const card=cardOf(start);if(!card)return fail('group_item_not_confirmed');
        if(card.matches(c.first)){owner=card;break;}
        const previous=start.previousElementSibling,previousCard=cardOf(previous);
        if(!previousCard || previousCard.matches(c.last))return fail('group_beginning_not_loaded');
        start=previous;
    }
    if(!owner)return fail('group_beginning_not_loaded');
    if(owner===target)return fail('group_owner_header_unavailable');
    if(c.owner && owner!==c.owner)return fail('group_owner_changed');
    const members=[];let previousIndex=null,ended=false;
    for(let p=start,count=0;p && count<100;p=p.nextElementSibling,count++){
        const card=cardOf(p),raw=p.getAttribute('data-index');
        if(!card)return fail('group_item_not_confirmed');
        if(members.length && card.matches(c.first))return fail('group_end_not_loaded');
        if(!/^[0-9]+$/.test(raw||''))return fail('group_index_not_confirmed');
        const index=Number(raw);
        if(!Number.isSafeInteger(index) || (previousIndex!==null && index!==previousIndex+1))return fail('group_index_gap');
        const reading=c.own_header?ownHeader(card):null;
        const headers=!reading && c.author?[...card.querySelectorAll(c.author)]:[];
        if(reading && (reading.reason==='own_body_not_unique' || reading.count>1 ||
                (c.name && reading.name && reading.name!==c.name.trim())))return fail('group_header_conflict');
        if(headers.length>1 || (c.name && headers.some(h=>h.innerText.trim() && h.innerText.trim()!==c.name.trim())))return fail('group_header_conflict');
        previousIndex=index;members.push(card);
        if(card.matches(c.last)){ended=true;break;}
    }
    if(!ended)return fail('group_end_not_loaded');
    return members.length>1 && members.includes(target)?{owner,reason:null}:fail('group_target_not_in_group');
}'''


class AuthorResolver:
    def __init__(self,adapter,contract,pass_number,*,known_authors=None):
        self.a=adapter;self.c=contract;self.pass_number=pass_number
        self.known_authors=known_authors if known_authors is not None else {}
        self.group_unknown_reason=None

    def record(self,key,origin=None,reason=None):
        self.a.author_outcomes[(self.pass_number,key)]={'origin':origin,'unknown_reason':reason}
        self.a._event('author_result',pass_number=self.pass_number,
            source_message_id=key.source_message_id,origin=origin,unknown_reason=reason)

    def find(self,key,fingerprint,*,complete=False):
        """A fingerprint only narrows candidates; a fresh FULL link proves identity.

        Scan all matching candidates to detect duplicate renderings of the key.
        Never substitute the former ordinal or a retained handle after profile UI.
        """
        a=self.a;c=a.contract;a._budget()
        root=a._timeline().element_handle()
        try:nodes=root.query_selector_all(f'{c.day}, {c.message}')
        finally:root.dispose()
        selected=[];day=None;cards=0;success=False
        try:
            if len(nodes)>200:raise ExperimentError('author_lookup_node_limit')
            for node in nodes:
                a._budget()
                if not node.evaluate('n=>n.isConnected'):raise ExperimentError('author_lookup_dom_changed')
                if node.evaluate('(n,s)=>n.matches(s)',c.day):
                    from .max_browser import parse_day
                    day=parse_day(node.inner_text(),a.clock().astimezone(a.offset),c.calendar_year)
                    continue
                cards+=1
                if cards>100:raise ExperimentError('author_lookup_card_limit')
                if day is None:raise ExperimentError('day_separator_required')
                fields=a._fields(node,day=day)
                before=(fields[0],fields[2],day)
                if not complete and before!=fingerprint:continue
                candidate=a._copy_key(node)
                after=a._fields(node,day=day)
                if (after[0],after[2],a._day_for(node))!=before:
                    raise ExperimentError('author_target_changed_during_lookup')
                if candidate==key:selected.append((node,after))
            if len(selected)!=1:
                raise ExperimentError('author_target_ambiguous' if selected else 'author_target_lost')
            current=selected[0][1]
            if (current[0],current[2],a._day_for(selected[0][0]))!=fingerprint:
                raise ExperimentError('author_target_changed_after_profile')
            if not selected[0][0].evaluate('n=>n.isConnected'):raise ExperimentError('author_target_lost')
            success=True
            return selected[0]
        finally:
            keep=selected[0][0] if success else None
            for node in nodes:
                if node is not keep:node.dispose()

    def _group_name(self,node,key,fingerprint):
        a=self.a;c=self.c
        if c.group_sequence is not None:return self._sequence_group_name(node,key,fingerprint)
        if c.group is None:return None
        group=node.evaluate_handle('(n,s)=>n.closest(s)',c.group)
        element=group.as_element()
        if element is None:group.dispose();return None
        owner=None
        try:
            proof=element.evaluate_handle('''(g,c)=>{
                const cards=[...g.querySelectorAll(c.message)].filter(n=>n.closest(c.group)===g);
                const valid=cards.length>1 && cards.every(n=>n.parentElement===g) &&
                    cards.filter(n=>n.matches(c.first)).length===1 && cards[0].matches(c.first) &&
                    cards.filter(n=>n.matches(c.last)).length===1 && cards.at(-1).matches(c.last) &&
                    !g.querySelector(c.day);
                return valid?cards[0]:null;
            }''',{'message':a.contract.message,'group':c.group,'first':c.group_first,
                  'last':c.group_last,'day':a.contract.day})
            owner=proof.as_element()
            if owner is None:proof.dispose();return None
            if owner.evaluate('(n,target)=>n===target',node):return None
            if a._day_for(owner)!=a._day_for(node):return None
            # Every explicit own header in the group must agree. Quote headers
            # are excluded by the calibrated own-header selector.
            names=element.evaluate('''(g,c)=>[...g.querySelectorAll(c.message)].map(n=>{
                const h=[...n.querySelectorAll(c.author)];
                return h.length>1?null:h.length===1?h[0].innerText:'';
            })''',{'message':a.contract.message,'author':a.contract.author}) if a.contract.author else []
            if any(name is None for name in names):raise ExperimentError('author_group_header_ambiguous')
            nonempty=[name for name in names if name.strip()]
            if not nonempty or len(set(nonempty))!=1:return None
            name=a._fields(owner)[1]
            if not name or not name.strip():return None
            owner_key=a._copy_key(owner)
            if not owner.evaluate('n=>n.isConnected') or not node.evaluate('n=>n.isConnected'):
                raise ExperimentError('author_group_changed')
            current=a._fields(node)
            if (current[0],current[2],a._day_for(node))!=fingerprint or a._fields(owner)[1]!=name:
                raise ExperimentError('author_group_changed')
            if not node.evaluate('(n,g)=>n.closest(g.selector)===g.element',{'selector':c.group,'element':element}):
                raise ExperimentError('author_group_changed')
            valid=element.evaluate('''(g,c)=>{
                const cards=[...g.querySelectorAll(c.message)].filter(n=>n.closest(c.group)===g);
                if(!g.isConnected || cards.length<2 || cards[0]!==c.owner || !cards.includes(c.target) ||
                    !cards.every(n=>n.parentElement===g) || c.owner.closest(c.group)!==g ||
                    c.target.closest(c.group)!==g || g.querySelector(c.day) ||
                    cards.filter(n=>n.matches(c.first)).length!==1 || !cards[0].matches(c.first) ||
                    cards.filter(n=>n.matches(c.last)).length!==1 || !cards.at(-1).matches(c.last))return false;
                return cards.every(n=>{const h=[...n.querySelectorAll(c.author)];
                    return h.length<=1 && (!h.length || !h[0].innerText.trim() || h[0].innerText===c.name);});
            }''',{'message':a.contract.message,'group':c.group,'first':c.group_first,'last':c.group_last,
                  'day':a.contract.day,'author':a.contract.author,'owner':owner,'target':node,'name':name})
            if not valid or a._day_for(owner)!=fingerprint[2]:raise ExperimentError('author_group_changed')
            a._event('author_group_evidence',pass_number=self.pass_number,
                source_message_id=key.source_message_id,owner_source_message_id=owner_key.source_message_id)
            return name
        finally:
            if owner is not None:owner.dispose()
            group.dispose()

    def _sequence_group_name(self,node,key,fingerprint):
        """Explicit UI bounds + complete adjacent slots; identities come from links."""
        a=self.a;c=self.c;a._budget();self.group_unknown_reason='group_sequence_not_confirmed'
        options={'root':c.group_sequence,'item':c.group_item,'card':c.group_card,
            'message':a.contract.message,'day':a.contract.day,'first':c.group_first,
            'last':c.group_last,'author':a.contract.author,'own_header':isinstance(c,GroupAuthorContract),'owner':None,'name':None}
        proof=node.evaluate_handle(_SEQUENCE_OWNER_JS,options)
        owner_handle=proof.get_property('owner');owner=owner_handle.as_element()
        if owner is None:
            self.group_unknown_reason=proof.evaluate('p=>p.reason')
            owner_handle.dispose();proof.dispose();return None
        try:
            owner_day=a._day_for(owner)
            if owner_day!=a._day_for(node):
                self.group_unknown_reason='group_day_context_not_confirmed';return None
            failures=getattr(a,'card_failures',None)
            if failures is not None and failures.start(owner,owner_day)['id'] in failures.skipped:
                self.group_unknown_reason='group_owner_author_not_confirmed_in_pass';return None
            owner_fields=a._fields(owner,day=owner_day)
            owner_fingerprint=(owner_fields[0],owner_fields[2],owner_day)
            owner_key=a._copy_key(owner)
            if owner_key==key:raise ExperimentError('author_group_target_ambiguous')
            evidence=self.known_authors.get(owner_key)
            if evidence is None or evidence[0].origin not in ('profile','message_header','reply_panel'):
                self.group_unknown_reason='group_owner_author_not_confirmed_in_pass';return None
            if evidence[1]!=owner_fingerprint:raise ExperimentError('author_group_owner_changed')
            name=evidence[0].name
            if (not owner.evaluate('n=>n.isConnected') or not node.evaluate('n=>n.isConnected')
                    or a._fields(owner)!=owner_fields or a._day_for(owner)!=owner_day):
                raise ExperimentError('author_group_changed')
            current=a._fields(node)
            if (current[0],current[2],a._day_for(node))!=fingerprint:raise ExperimentError('author_group_changed')
            # Owner-copy can move/recycle virtual cards too. A connected node
            # with equal body/time is not the target's identity (see #73).
            if a._copy_key(node)!=key:raise ExperimentError('author_group_target_changed')
            current=a._fields(node)
            if ((current[0],current[2],a._day_for(node))!=fingerprint or
                    not owner.evaluate('n=>n.isConnected') or a._fields(owner)!=owner_fields or a._day_for(owner)!=owner_day):
                raise ExperimentError('author_group_changed')
            options.update(owner=owner,name=name)
            after=node.evaluate_handle(_SEQUENCE_OWNER_JS,options)
            after_owner=after.get_property('owner')
            try:
                if after_owner.as_element() is None:raise ExperimentError('author_group_changed')
            finally:after_owner.dispose();after.dispose()
            a._event('author_sequence_group_evidence',pass_number=self.pass_number,
                source_message_id=key.source_message_id,owner_source_message_id=owner_key.source_message_id,
                owner_origin=evidence[0].origin)
            self.group_unknown_reason=None
            return name
        finally:owner_handle.dispose();proof.dispose()

    def resolve_group(self,node,key,fingerprint,own_author):
        """The reader has just copied this target and confirmed its fields/day."""
        if own_author is not None:
            self.record(key,'message_header');return own_author
        inherited=self._group_name(node,key,fingerprint)
        if inherited:
            self.record(key,'group_continuation');return AuthorReading(inherited,'group_continuation')
        self.record(key,reason=self.group_unknown_reason or 'group_sequence_not_confirmed')
        return None

    def _profile_root(self):
        self.a._budget()
        self.a.page.locator(self.c.profile).wait_for(state='visible',timeout=self.a._budget())
        body=self.a.page.locator('body').element_handle()
        try:return one(body,self.c.profile,reason='author_profile_not_unique')
        finally:body.dispose()

    def resolve(self,key,fingerprint):
        a=self.a;node,fields=self.find(key,fingerprint)
        avatar=None;profile=None;name=None;reason=None
        try:
            if fields[1] and fields[1].strip() and not self.c.verify_headers:
                self.record(key,'message_header');return AuthorReading(fields[1],'message_header')
            avatar=one(node,self.c.avatar,optional=True,reason='author_avatar_not_unique')
            if avatar is None or not avatar.is_visible():
                inherited=self._group_name(node,key,fingerprint)
                if inherited:
                    self.record(key,'group_continuation');return AuthorReading(inherited,'group_continuation')
                self.record(key,reason=self.group_unknown_reason or 'no_visible_own_avatar_and_group_unconfirmed');return None
            body=a.page.locator('body').element_handle()
            try:old=one(body,self.c.profile,optional=True,reason='author_profile_not_unique')
            finally:body.dispose()
            if old is not None:
                try:
                    if old.is_visible():raise ExperimentError('author_profile_already_open')
                finally:old.dispose()
            if a.author_profile_opens>=50:raise ExperimentError('author_profile_limit')
            a.author_profile_opens+=1
            a._event('author_profile_open',source_message_id=key.source_message_id,pass_number=self.pass_number)
            # The fixed trigger must still belong to this freshly link-proven card.
            if not node.evaluate('(n,v)=>n.isConnected && n.contains(v)',avatar):
                raise ExperimentError('author_avatar_target_changed')
            current=a._fields(node)
            if (current[0],current[2],a._day_for(node))!=fingerprint:
                raise ExperimentError('author_avatar_target_changed')
            # Exactly one input, never retry an uncertain open.
            avatar.click(timeout=a._budget())
        finally:
            if avatar is not None:avatar.dispose()
            node.dispose()
        # No old message/trigger handle is retained across profile rendering.
        try:
            profile=self._profile_root()
            a._event('author_profile_visible',source_message_id=key.source_message_id)
            unavailable=one(profile,self.c.unavailable,optional=True) if self.c.unavailable else None
            if unavailable is not None:
                try:
                    if unavailable.is_visible():reason='profile_unavailable_confirmed'
                finally:unavailable.dispose()
            if reason is None:
                a.page.locator(self.c.profile).locator(self.c.profile_name).wait_for(state='visible',timeout=a._budget())
                own=one(profile,self.c.profile_name,reason='author_profile_name_not_unique')
                try:name=own.inner_text()
                finally:own.dispose()
                if not name.strip():raise ExperimentError('author_profile_name_empty')
                a._event('author_profile_name_read',source_message_id=key.source_message_id)
            a._event('author_profile_evidence',source_message_id=key.source_message_id,pass_number=self.pass_number,
                own_header_raw=fields[1],profile_name_raw=name,unavailable_reason=reason)
            close=one(profile,self.c.profile_close,reason='author_profile_close_not_unique')
            try:
                a._event('author_profile_close',source_message_id=key.source_message_id)
                close.click(timeout=a._budget())
            finally:close.dispose()
        finally:
            if profile is not None:profile.dispose()
        a.page.locator(self.c.profile).wait_for(state='hidden',timeout=a._budget())
        a._event('author_refind_after_profile',source_message_id=key.source_message_id)
        if a.expected_title:
            title=a.page.locator(a.contract.chat_title)
            if title.count()!=1 or title.inner_text()!=a.expected_title:
                raise ExperimentError('author_chat_not_restored')
        restored,after=self.find(key,fingerprint,complete=True)
        try:
            if name and any(header and header.strip() and header.strip()!=name.strip() for header in (fields[1],after[1])):
                raise ExperimentError('author_profile_header_conflict')
        finally:restored.dispose()
        if reason:self.record(key,reason=reason);return None
        origin='message_header' if fields[1] and fields[1].strip() and after[1] and after[1].strip() else 'profile'
        self.record(key,origin)
        if origin=='message_header':a._event('author_header_profile_verified',source_message_id=key.source_message_id,pass_number=self.pass_number)
        return AuthorReading(after[1] if origin=='message_header' else name,origin)


def profile_structure(adapter,directory,known_name=None,*,avatar_selector=None):
    """Private post-chat-confirmation calibration; no input/auth values or HTML."""
    adapter._budget()
    page=adapter.page
    passwords=page.locator('input[type="tel"],input[type="password"],input[autocomplete="one-time-code"],iframe[src*="captcha"],iframe[title*="captcha" i]')
    if any(passwords.nth(i).is_visible() for i in range(passwords.count())):
        raise ExperimentError('author_setup_auth_required')
    import re
    login=page.get_by_role('button',name=re.compile(r'^(Войти|Войти по номеру телефона)$'))
    if any(login.nth(i).is_visible() for i in range(login.count())):
        raise ExperimentError('author_setup_auth_required')
    data=page.evaluate('''()=>[...document.querySelectorAll('*')].slice(0,5000)
        .filter(n=>n.getClientRects().length && (n.children.length===0 || ['BUTTON','H1','H2','H3','SECTION','ASIDE'].includes(n.tagName)))
        .slice(0,600).map(n=>{const r=n.getBoundingClientRect();return {tag:n.tagName,
            classes:[...n.classList],role:n.getAttribute('role'),text_length:(n.innerText||'').length,
            parent:n.parentElement?{tag:n.parentElement.tagName,classes:[...n.parentElement.classList]}:null,
            icon:n.tagName.toLowerCase()==='use' && /^#[a-zA-Z0-9_-]+$/.test(n.getAttribute('href')||'')?n.getAttribute('href'):null,
            rect:{x:r.x,y:r.y,width:r.width,height:r.height}}})''')
    matches=[]
    if known_name:
        matches=page.get_by_text(known_name,exact=True).evaluate_all('''nodes=>nodes.slice(0,8).map(n=>{
            const chain=[];for(let i=0;n && i<8;i++,n=n.parentElement)
                chain.push({tag:n.tagName,classes:[...n.classList],role:n.getAttribute('role')});return chain;})''')
    groups=page.evaluate('''c=>{const root=document.querySelector(c.timeline);if(!root)return [];
        const cards=[...root.querySelectorAll(c.message)].slice(0,100);
        return [...new Set(cards.map(n=>n.parentElement))].slice(0,100).map(g=>{
            const members=[...g.querySelectorAll(c.message)];const names=members.map(n=>c.author?[...n.querySelectorAll(c.author)].map(x=>x.innerText):[]);
            const nonempty=names.flat().filter(x=>x.trim());return {tag:g.tagName,classes:[...g.classList],role:g.getAttribute('role'),
                cards:members.length,direct:members.every(n=>n.parentElement===g),
                member_classes:members.map(n=>[...n.classList]),own_header_counts:names.map(x=>x.length),
                nonempty_own_headers:nonempty.length,distinct_nonempty_own_names:new Set(nonempty).size};});}''',
        {'timeline':adapter.contract.timeline,'message':adapter.contract.message,'author':adapter.contract.author})
    anchors=page.evaluate('''()=>[...document.querySelectorAll('h1,h2,h3,button:has(use[href="#icon_arrow_left"])')]
        .filter(n=>n.getClientRects().length).slice(0,40).map(n=>{
            const anchor=n;const chain=[];
            for(let depth=0;n && depth<12;depth++,n=n.parentElement)
                chain.push({tag:n.tagName,classes:[...n.classList],role:n.getAttribute('role')});
            const r=anchor.getBoundingClientRect();return {kind:anchor.tagName==='BUTTON'?'back_button':'heading',
                text_length:(anchor.innerText||'').length,rect:{x:r.x,y:r.y,width:r.width,height:r.height},chain};})''')
    candidates=page.evaluate('''c=>{
        if(!c.avatar)return [];
        const root=document.querySelector(c.timeline);if(!root)return [];
        const describe=n=>{const chain=[];let e=n;for(let i=0;e&&i<8;i++,e=e.parentElement){
            chain.push({tag:e.tagName,classes:[...e.classList],role:e.getAttribute('role')});
            if(e.matches(c.message))break;}return {raw:n.innerText,chain};};
        return [...root.querySelectorAll(c.message)].slice(0,100).map((n,index)=>({index,
            attributes:[...n.attributes].filter(a=>['id','role'].includes(a.name)||a.name.startsWith('data-')).slice(0,20).map(a=>({name:a.name,value:a.value.slice(0,256)})),
            configured_headers:c.author?[...n.querySelectorAll(c.author)].slice(0,4).map(describe):[],
            avatar_triggers:c.avatar?[...n.querySelectorAll(c.avatar)].slice(0,4).map(describe):[],
            message_ancestors:(()=>{const chain=[];for(let e=n,i=0;e&&i<4;i++,e=e.parentElement)
                chain.push({tag:e.tagName,classes:[...e.classList],attributes:[...e.attributes].filter(a=>['id','role'].includes(a.name)||a.name.startsWith('data-')).slice(0,16).map(a=>({name:a.name,value:a.value.slice(0,256)}))});return chain;})()
        }));}''',{'timeline':adapter.contract.timeline,'message':adapter.contract.message,
                 'author':adapter.contract.author,'avatar':avatar_selector})
    import json
    (directory/'profile-structure.json').write_text(json.dumps({'elements':data,'known_name_match_chains':matches,'group_candidates':groups,'structural_anchors':anchors,'author_candidates':candidates},indent=2),encoding='utf-8')
    page.screenshot(path=str(directory/'profile-setup.png'),timeout=adapter._budget())


def begin_profile_setup(adapter,directory,avatar_selector):
    """Open ONE own avatar for calibration, discard every message handle before return."""
    a=adapter;a._budget();root=a._timeline().element_handle()
    try:nodes=root.query_selector_all(a.contract.message)
    finally:root.dispose()
    context=None;avatar=None
    try:
        if len(nodes)>100:raise ExperimentError('author_setup_card_limit')
        for node in nodes:
            a._budget();day=a._day_for(node);fields=a._fields(node,day=day)
            _,local=a._message_time(node,day,fields[2])
            from datetime import UTC
            instant=local.replace(tzinfo=a.offset).astimezone(UTC)
            if not a.period.requested_from<=instant<a.period.requested_to:continue
            avatar=one(node,avatar_selector,optional=True,reason='author_avatar_not_unique')
            if avatar is None:continue
            if not avatar.is_visible():avatar.dispose();avatar=None;continue
            avatar.dispose();avatar=None
            key=a._copy_key(node)
            if a._fields(node)!=fields or a._day_for(node)!=day:raise ExperimentError('author_setup_target_changed')
            avatar=one(node,avatar_selector,reason='author_avatar_not_unique')
            context=(key,(fields[0],fields[2],day),fields[1] if fields[1] and fields[1].strip() else None)
            a._event('author_setup_profile_open',source_message_id=key.source_message_id)
            avatar.click(timeout=a._budget())
            break
    finally:
        if avatar is not None:avatar.dispose()
        for node in nodes:node.dispose()
    if context is None:raise ExperimentError('author_setup_no_own_avatar')
    a.page.wait_for_timeout(min(300,a._budget()))
    profile_structure(a,directory,context[2])
    return context


def finish_profile_setup(adapter,directory,contract,context):
    a=adapter;resolver=AuthorResolver(a,contract,0)
    profile=resolver._profile_root()
    try:
        name_node=one(profile,contract.profile_name,reason='author_profile_name_not_unique')
        try:name=name_node.inner_text()
        finally:name_node.dispose()
        if not name.strip():raise ExperimentError('author_profile_name_empty')
        if context[2] and context[2].strip()!=name.strip():raise ExperimentError('author_setup_name_conflict')
        close=one(profile,contract.profile_close,reason='author_profile_close_not_unique')
        try:close.click(timeout=a._budget())
        finally:close.dispose()
    finally:profile.dispose()
    a.page.locator(contract.profile).wait_for(state='hidden',timeout=a._budget())
    restored,fields=resolver.find(context[0],context[1],complete=True)
    restored.dispose()
    a._event('author_setup_return_identity_confirmed',source_message_id=context[0].source_message_id)
    return {'profile_name_nonempty':True,'own_header_agrees':bool(context[2]),'return_identity_confirmed':True}

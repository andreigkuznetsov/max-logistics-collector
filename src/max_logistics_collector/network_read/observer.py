"""Bounded passive observer. This module has no protocol sender or replay API."""
import base64
from dataclasses import dataclass, replace
from datetime import datetime,timedelta,timezone

import re
import time
from urllib.parse import urlsplit

from ..chat_history_dom import TIMELINE
from .wire import Binary, frame, numbers
from .chain_rules import stitch_states
from .contact_cache import read_cached_names

ZONE=timezone(timedelta(hours=3))
BEGIN=datetime(2026,11,23,0,0,tzinfo=ZONE)
END=datetime(2026,11,26,5,18,tzinfo=ZONE)
START_MS=int(BEGIN.timestamp())*1000
END_MS=int(END.timestamp())*1000
HOST='https://web.max.ru'
# Confirmed manually in the web client while loading older chat history.
TRUSTED_WSS_ORIGINS = frozenset({('api.oneme.ru', 443)})
ORIGIN_REFUSALS = frozenset({
    'network_page_origin_unconfirmed', 'network_wss_origin_unconfirmed',
    'network_wss_origin_unconfigured',
})


def origin(url, scheme):
    try:
        parts = urlsplit(url)
        if parts.scheme == scheme and parts.hostname and parts.username is None and parts.password is None:
            return parts.hostname, 443 if parts.port is None else parts.port
    except ValueError:
        return None
    return None

LIMIT=240
MAX_STEPS=30
CONTACT_WINDOW_MS=1250

def integer(value):
    if type(value) is int:
        return value
    if isinstance(value,Binary) and value.extension==1:
        return numbers(value).get('nested_msgpack_integer')
    return None

def token(value):
    return base64.urlsafe_b64encode(value.to_bytes(8,'big')).decode('ascii').rstrip('=')

@dataclass(frozen=True)
class Message:
    mid:int
    stamp:int
    text:str
    sender:int
    link:str
    preview_id:int|None
    attachment_types:tuple[str,...]
    independent:str
    name:str|None=None
    name_source:str|None=None
    forwarded_text:str|None=None

def parse(row):
    if not isinstance(row,dict):
        raise ValueError('history_record_shape')
    if row.get('status') in ('REMOVED','DELAYED'):
        raise ValueError('network_record_unavailable')
    mid,stamp,sender=(integer(row.get(k)) for k in ('id','time','sender'))
    text=row.get('text')
    if mid is None or not 0<=mid<2**64 or stamp is None or not 1500000000000<=stamp<=2100000000000:
        raise ValueError('network_identity_unconfirmed')
    if type(text) is not str or sender is None:
        raise ValueError('network_record_unreadable')
    attachments=row.get('attaches')
    if not isinstance(attachments,list):
        raise ValueError('network_attachment_envelope')
    result=[]
    for a in attachments:
        kind=a.get('_type',a.get('type')) if isinstance(a,dict) else None
        result.append(kind if type(kind) is str and re.fullmatch('[A-Z][A-Z0-9_]{1,23}',kind) else 'UNKNOWN')
    link=row.get('link')
    preview_id=None
    forwarded_text=None
    if link is None:
        relation='none'
    elif isinstance(link,dict) and isinstance(link.get('message'),dict):
        relation={'FORWARD':'forward','REPLY':'quote','QUOTE':'quote'}.get(link.get('type'),'unknown')
        preview_id=integer(link['message'].get('id'))
        caption=link['message'].get('text')
        if relation=='forward' and text=='' and isinstance(caption,str) and caption.strip():
            forwarded_text=caption
    else:
        relation='unknown'
    local=datetime.fromtimestamp(stamp//1000,ZONE)
    unresolved=(local.date()==datetime(2026,11,23).date() and (local.hour,local.minute)==(9,34)
                and not text and result==['CONTROL'] and relation=='none')
    return Message(mid,stamp,text,sender,relation,preview_id,tuple(result),
                   '0934_independent_identity_unconfirmed' if unresolved else 'not_reviewed',
                   forwarded_text=forwarded_text)

class PassiveContacts:
    """Join only contacts supplied by paired responses on the history socket."""
    def __init__(self, chat=None):
        self.chat=chat
        self.login={}
        self.login_requests=set()
        self.relogged=set()
        self.login_end={}
        self.login_responses=set()
        self.login_evidence={}
        self.unknown=set()
        self.pending={}
        self.names={}
        self.seen_requests=set()
        self.ambiguous=set()

    def receive(self,socket,side,data):
        code=int.from_bytes(data[4:6],'big')
        if code not in (19,32):
            return False
        key=(socket,code,int.from_bytes(data[2:4],'big'))
        if socket in self.relogged:
            return True
        if side=='out':
            if code==19:
                if socket in self.login_requests:
                    self.invalidate_socket(socket)
                    return True
                self.login_requests.add(socket)
            if key in self.seen_requests:
                self.pending.pop(key,None)
                return True
            if len(self.seen_requests)>=512:
                return True
            self.seen_requests.add(key)
            if code==19:
                # Capture only the header of a login request. Never decode its body.
                requested=None
            else:
                _,_,body=frame(data)
                values=body.get('contactIds') if isinstance(body,dict) else None
                if not isinstance(values,list) or len(values)>512:
                    return True
                requested={integer(value) for value in values}
            self.pending[key]=requested
            return True
        if code==19:
            self.login_responses.add(socket)
        if key not in self.pending:
            return True
        requested=self.pending.pop(key)
        _,fmt,body=frame(data,binary_keys=code==19)
        if code==19:
            self.login_evidence[socket]={'decoded':isinstance(body,dict)}
            if isinstance(body,dict):
                self.accept_login(socket,body)
        rows=body.get('contacts') if isinstance(body,dict) else None
        if not isinstance(rows,list):
            return True
        for row in rows:
            if not isinstance(row,dict):
                continue
            sender=integer(row.get('id'))
            if not sender or sender<0 or (requested is not None and sender not in requested):
                continue
            ident=(socket,sender)
            if ident in self.ambiguous:
                continue
            name=self.display_name(row)
            if not name:
                self.unknown.add(ident)
                self.names.pop(ident,None)
                continue
            previous=self.names.get(ident)
            if previous and previous[0]!=name:
                self.names.pop(ident)
                self.ambiguous.add(ident)
            elif ident not in self.unknown:
                self.names[ident]=(name,f'max_contact_{code}')
        return True

    def invalidate_socket(self,socket):
        self.relogged.add(socket)
        self.login.pop(socket,None)
        self.login_end.pop(socket,None)
        self.pending={key:value for key,value in self.pending.items() if key[0]!=socket}
        self.names={key:value for key,value in self.names.items() if key[0]!=socket}
        self.ambiguous={key for key in self.ambiguous if key[0]!=socket}
        self.unknown={key for key in self.unknown if key[0]!=socket}

    def accept_login(self,socket,body):
        profile=body.get('profile')
        viewer=profile.get('contact') if isinstance(profile,dict) else None
        viewer_id=integer(viewer.get('id')) if isinstance(viewer,dict) else None
        self.login[socket]=viewer_id if viewer_id and viewer_id>0 else None
        if viewer_id and viewer_id>0 and (name:=self.display_name(viewer)):
            self.names[socket,viewer_id]=(name,'max_contact_19')
        server_time=integer(body.get('time'))
        chats=body.get('chats')
        diagnostic=self.login_evidence[socket]
        diagnostic['server_time']=server_time
        diagnostic['chat_list']=isinstance(chats,list)
        candidates=[row for row in chats if isinstance(row,dict) and integer(row.get('id'))==self.chat] if isinstance(chats,list) else []
        diagnostic['chat_matches']=len(candidates)
        if not self.login[socket] or not server_time:
            return
        if len(candidates)==1:
            last=candidates[0].get('lastMessage')
            diagnostic['last_usable_shape']=isinstance(last,dict) and last.get('status') not in ('REMOVED','DELAYED')
            if diagnostic['last_usable_shape']:
                mid,stamp=integer(last.get('id')),integer(last.get('time'))
                diagnostic.update(last_id_parsed=mid is not None,last_time_parsed=stamp is not None,
                                  last_time_after_server=stamp is not None and stamp>server_time)
                if mid is not None and stamp is not None and stamp<=server_time:
                    self.login_end[socket]=(mid,stamp,server_time)

    def unresolved(self,socket,pages,start_ms,end_ms):
        return {m.sender for page in pages for m in page if start_ms<=m.stamp<end_ms and m.sender>0
                and (socket,m.sender) not in self.names and (socket,m.sender) not in self.ambiguous
                and (socket,m.sender) not in self.unknown}

    def add_cached(self,socket,rows,requested):
        for sender,row in rows.items():
            key=(socket,sender)
            if (sender in requested and key not in self.names and key not in self.ambiguous
                    and key not in self.unknown and row.get('id')==str(sender)
                    and (name:=self.display_name(row))):
                self.names[key]=(name,'max_contact_browser_cache')

    @staticmethod
    def display_name(row):
        if row.get('status') not in (None,'ACTIVE') or row.get('accountStatus',0)!=0:
            return None
        names=row.get('names')
        if not isinstance(names,list) or any(not isinstance(n,dict) for n in names):
            return None
        flags=0 if row.get('flags') is None else integer(row['flags'])
        if flags is None:
            return None
        selected=names[:1] if flags & 512 else [n for n in names if n.get('type')=='ONEME']
        if len(selected)!=1:
            return None
        first,last=[selected[0].get(field,'') for field in ('firstName','lastName')]
        if not isinstance(first,str) or not isinstance(last,str):
            return None
        if not first.strip() or first.strip()=='...' or len(first)+len(last)>256:
            return None
        return ' '.join(v for v in (first.strip(),last.strip()) if v)

    def enrich(self,socket,pages):
        for page in pages:
            for i,message in enumerate(page):
                metadata=self.names.get((socket,message.sender))
                if metadata:
                    page[i]=replace(message,name=metadata[0],name_source=metadata[1])


class PassiveFrames:
    def __init__(self,chat,*,start_ms=START_MS,end_ms=END_MS):
        self.chat=int(chat)
        self.start_ms=start_ms
        self.end_ms=end_ms
        self.contacts=PassiveContacts(self.chat)
        self.active=False
        self.pending={}
        self.pages=[]
        self.records_by_id={}
        self.quarantined_ids=set()
        self.fault=None
        self.socket_count=0
        self.target_socket=None
        self.steps=0
        self.closed=set()
        self.changed=set()
        self.update_codes={}
        self.chat_pending={}
        self.chat_seen=set()
        self.chat_target_requests=set()
        self.chat_metadata={}
        self.chat_metadata_conflicts=set()
        self.chat_metadata_limited=set()
        self.cache_error=False
        self.origin_fault = None
        self.expected_url = None

    def confirm_page(self, url, trusted_page):
        if trusted_page is None or origin(url, 'https') != trusted_page:
            self.origin_fault = self.origin_fault or 'network_page_origin_unconfirmed'
        elif self.expected_url is not None and url != self.expected_url:
            self.origin_fault = self.origin_fault or 'network_chat_not_confirmed'
        return self.origin_fault is None

    def attach(self, page, trusted_page, trusted_wss):
        def navigated(frame):
            if frame == page.main_frame:
                self.confirm_page(frame.url, trusted_page)

        def socket(ws):
            if not self.confirm_page(page.url, trusted_page):
                return
            if origin(ws.url, 'wss') not in trusted_wss:
                self.origin_fault = 'network_wss_origin_unconfirmed'
                return
            self.socket_count+=1
            socket_id=self.socket_count

            def receive(side, data):
                if self.confirm_page(page.url, trusted_page):
                    self.receive(socket_id, side, data)

            ws.on('close',lambda *_:self.closed.add(socket_id))
            ws.on('framesent',lambda data:receive('out',data))
            ws.on('framereceived',lambda data:receive('in',data))

        page.on('framenavigated', navigated)
        page.on('websocket', socket)

    def receive(self,socket,side,data):
        if not isinstance(data,bytes) or len(data)<10:
            return
        if self.contacts.receive(socket,side,data):
            if socket==self.target_socket and socket in self.contacts.relogged:
                self.fault=self.fault or 'network_reconnected'
                self.pending={key:value for key,value in self.pending.items() if key[0]!=socket}
            return
        code=int.from_bytes(data[4:6],'big')
        if code==48:
            self.receive_chat_metadata(socket,side,data)
            return
        if code in (128,130) and side=='in':
            # Any unclassified update on this socket invalidates the login witness.
            _,_,body=frame(data)
            changed=integer(body.get('chatId')) if isinstance(body,dict) else None
            if changed in (None,self.chat):
                self.changed.add(socket)
                self.update_codes.setdefault(socket,code)
        if not self.active or self.fault or code!=49:
            return
        head,fmt,body=frame(data)
        if head is None or not isinstance(body,dict):
            self.fault='network_frame_decode_error'
            return
        key=(socket,head['seq'])
        if side=='out':
            if key in self.pending:
                self.fault='network_sequence_ambiguous'
                return
            chat=integer(body.get('chatId'))
            cursor=integer(body.get('from'))
            if chat==self.chat and socket in self.contacts.relogged:
                self.fault='network_reconnected'
                return
            if chat is None or cursor is None or len(self.pending)>=16:
                self.fault='network_request_unconfirmed'
                return
            if chat==self.chat:
                if self.target_socket is not None and self.target_socket!=socket:
                    self.fault='network_reconnected'
                    return
                self.target_socket=socket
            self.pending[key]=(chat,cursor,time.monotonic())
            return
        request=self.pending.pop(key,None)
        if request is None or time.monotonic()-request[2]>15:
            self.fault='network_response_unpaired'
        elif request[0]==self.chat:
            if 'chatId' in body and integer(body['chatId'])!=request[0]:
                self.fault='network_response_chat_mismatch'
                return
            records=body.get('messages')
            try:
                if not isinstance(records,list) or not records or len(records)>100:
                    raise ValueError('network_message_list')
                messages=[parse(r) for r in records]
                keys=[x.mid for x in messages]
                if len(set(keys))!=len(keys):
                    raise ValueError('duplicate_in_page')
                pairs=[(x.mid,x.stamp) for x in messages]
                if pairs!=sorted(pairs,key=lambda x:x[1]):
                    raise ValueError('network_page_order')
                disputes = {m.mid for m in messages if m.mid in self.records_by_id
                            and record_identity(m) != record_identity(self.records_by_id[m.mid])}
                if disputes:
                    self.quarantined_ids.update(disputes)
                    self.fault='network_overlap_conflict'
                    return
                if self.pages:
                    previous=[(x.mid,x.stamp) for x in self.pages[-1]]
                    state=stitch_states(previous,pairs,request[1],True)['state']
                    if state!='confirmed_contact':
                        self.fault={'equal_time_ambiguous':'network_equal_time_boundary',
                                    'no_progress':'network_no_progress'}.get(state,'network_boundary_unconfirmed')
                        return
                self.pages.append(messages)
                self.records_by_id.update((m.mid,m) for m in messages)
            except (ValueError,TypeError,OverflowError,OSError):
                self.fault='network_page_unconfirmed'

    def receive_chat_metadata(self,socket,side,data):
        """Use only a fresh reply to a chat lookup sent by the web client."""
        key=(socket,int.from_bytes(data[2:4],'big'))
        if side=='out':
            if key in self.chat_seen:
                self.chat_pending.pop(key,None)
                if key in self.chat_target_requests:
                    self.chat_metadata_conflicts.add(socket)
                return
            if len(self.chat_seen)>=128:
                self.chat_metadata_limited.add(socket)
                return
            self.chat_seen.add(key)
            if time.time()*1000<self.end_ms:
                return
            _,_,body=frame(data)
            ids=body.get('chatIds') if isinstance(body,dict) else None
            if isinstance(ids,list) and 0<len(ids)<=128 and [integer(i) for i in ids].count(self.chat)==1:
                self.chat_pending[key]=time.monotonic()
                self.chat_target_requests.add(key)
            return
        requested=self.chat_pending.pop(key,None)
        if requested is None:
            if key in self.chat_target_requests:
                self.chat_metadata_conflicts.add(socket)
            return
        if time.monotonic()-requested>15:
            self.chat_metadata_conflicts.add(socket)
            return
        _,_,body=frame(data,binary_keys=True)
        if not isinstance(body,dict):
            self.chat_metadata_conflicts.add(socket)
            return
        single=body.get('chat')
        rows=body.get('chats',[]) if single is None else [single]
        if not isinstance(rows,list) or (single is not None and body.get('chats')):
            self.chat_metadata_conflicts.add(socket)
            return
        target=[r for r in rows if isinstance(r,dict) and integer(r.get('id'))==self.chat]
        if len(target)!=1:
            self.chat_metadata_conflicts.add(socket)
            return
        last=target[0].get('lastMessage')
        if not isinstance(last,dict) or last.get('status') in ('REMOVED','DELAYED'):
            self.chat_metadata_conflicts.add(socket)
            return
        ident=(integer(last.get('id')),integer(last.get('time')))
        if None in ident:
            self.chat_metadata_conflicts.add(socket)
            return
        previous=self.chat_metadata.setdefault(socket,ident)
        if previous!=ident:
            self.chat_metadata_conflicts.add(socket)


def record_identity(message):
    # Transport URLs are deliberately absent. Use stable content and reference fields only.
    return (message.text, message.sender, message.stamp, message.link, message.preview_id,
            message.attachment_types, message.forwarded_text)


def finish_observation(net, fault=None):
    if fault or net.fault:
        return fault or net.fault
    if any(entry[0]==net.chat for entry in net.pending.values()):
        return 'network_request_unanswered'
    if not net.pages:
        return 'network_no_history_pages'
    if net.target_socket in net.closed or net.target_socket in net.contacts.relogged:
        return 'network_reconnected'
    if net.pages[0][-1].stamp < net.end_ms and not live_end(net):
        return 'network_upper_boundary_not_observed'
    if net.pages[-1][0].stamp >= net.start_ms:
        return 'network_lower_boundary_not_observed'
    return None


def live_end(net):
    socket=net.target_socket
    witness=net.contacts.login_end.get(socket)
    if not witness or socket in net.changed or socket in net.closed or socket in net.contacts.relogged or not net.pages:
        return False
    mid,stamp,server_time=witness
    newest=net.pages[0][-1]
    # Equality with the fresh, paired model's lastMessage, on the same socket.
    expected=(mid,stamp)
    metadata=net.chat_metadata.get(socket)
    if (newest.mid,newest.stamp)!=expected or socket in net.chat_metadata_conflicts or (metadata is not None and metadata!=expected):
        return False
    if server_time>=net.end_ms:
        return True
    return metadata==expected and socket not in net.chat_metadata_limited and not any(key[0]==socket for key in net.chat_pending)


def upper_diagnostic(net):
    socket=net.target_socket
    login=net.contacts.login_evidence.get(socket,{})
    witness=net.contacts.login_end.get(socket)
    newest=net.pages[0][-1] if net.pages else None
    server=login.get('server_time')
    details={
        'upper_login_seen':int(socket in net.contacts.login_responses),
        'upper_login_decoded':int(login.get('decoded',False)),
        'upper_other_login_responses':len(net.contacts.login_responses-{socket}),
        'upper_viewer_confirmed':int(bool(net.contacts.login.get(socket))),
        'upper_target_rows':login.get('chat_matches',0),
        'upper_last_usable_shape':int(login.get('last_usable_shape',False)),
        'upper_last_id_parsed':int(login.get('last_id_parsed',False)),
        'upper_last_time_parsed':int(login.get('last_time_parsed',False)),
        'upper_last_time_after_server':int(login.get('last_time_after_server',False)),
        'upper_witness_registered':int(bool(witness)),
        'upper_update_code':net.update_codes.get(socket,0),
        'upper_chat_reply_confirmed':int(socket in net.chat_metadata),
        'upper_chat_reply_limit':int(socket in net.chat_metadata_limited),
        'upper_chat_reply_conflict':int(socket in net.chat_metadata_conflicts or bool(witness and
            socket in net.chat_metadata and net.chat_metadata[socket]!=witness[:2])),
        'upper_socket_closed':int(socket in net.closed),
        'upper_relogged':int(socket in net.contacts.relogged),
        'upper_id_matches':int(bool(witness and newest and newest.mid==witness[0])),
        'upper_time_matches':int(bool(witness and newest and newest.stamp==witness[1])),
    }
    if newest:
        details['upper_first_end_delta_ms']=int(newest.stamp-net.end_ms)
    if server is not None:
        details['upper_login_end_delta_ms']=int(server-net.end_ms)
    return details


def network_details(net):
    selected={m.mid:m for page in net.pages for m in page
              if net.start_ms<=m.stamp<net.end_ms and m.mid not in net.quarantined_ids}
    return dict(pages=len(net.pages),scrolls=net.steps,author_named=sum(bool(m.name) for m in selected.values()),
                author_browser_cache=sum(m.name_source=='max_contact_browser_cache' for m in selected.values()),
                author_eligible=sum(bool(m.sender) for m in selected.values()),author_cache_error=int(net.cache_error),
                upper_live_witness=int(live_end(net)),**upper_diagnostic(net))


class BrowserFailures(tuple):
    def __new__(cls, primary=None, cleanup=(), *, quarantined_ids=()):
        value=super().__new__(cls, ((primary,) if primary else ()) + cleanup)
        value.primary=primary
        value.cleanup=cleanup
        value.quarantined_ids=frozenset(quarantined_ids)
        return value


def close_context(net, context, run):
    fault = None
    primary = None
    cleanup = ()
    try:
        fault = run(context)
    except Exception as error:
        fault = net.fault or 'network_browser_interrupted'
        primary = error
    fault = net.origin_fault or finish_observation(net, fault)
    net.active = False
    if not net.origin_fault:
        net.contacts.enrich(net.target_socket,net.pages)
    details = {} if net.origin_fault else network_details(net)
    try:
        context.close()
    except Exception as error:
        if fault:
            cleanup = (error,)
        else:
            fault = 'network_context_close_failed'
            primary = error
    if net.origin_fault:
        return (), net.origin_fault, net.steps, BrowserFailures(primary, cleanup), {}
    issues=BrowserFailures(primary,cleanup,quarantined_ids=net.quarantined_ids)
    return net.pages, fault, net.steps, issues, details


def history_ready(page, headings, title, confirmed):
    if not confirmed():
        return False
    titles = [text.strip() for text in headings.all_inner_texts()]
    return confirmed() and titles == [title] and page.locator(TIMELINE).count() == 1 and confirmed()


def watch(runtime,profile,chat,title,cancel,progress,*,period=None,url=None,step_limit=MAX_STEPS,
          trusted_page=origin(HOST, 'https'), trusted_wss=TRUSTED_WSS_ORIGINS):
    if not trusted_wss:
        return (), 'network_wss_origin_unconfigured', 0
    if not url or not trusted_page or origin(url, 'https') != trusted_page:
        return (), 'network_page_origin_unconfirmed', 0
    # Поддерживается только проверенный прямой адрес чата, без ссылки на сообщение.
    if not re.fullmatch(r'-?[0-9]+', str(chat)) or urlsplit(url).path != '/' + str(chat) or '?' in url or '#' in url:
        return (), 'network_chat_not_confirmed', 0
    from playwright.sync_api import sync_playwright
    from max_logistics_collector.private_diagnostics import _AUTH_UI_JS
    import os
    os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(runtime/'browsers')
    bounds={} if period is None else {'start_ms':period.requested_from.timestamp()*1000,
                                      'end_ms':period.requested_to.timestamp()*1000}
    net=PassiveFrames(chat,**bounds)
    net.expected_url=url
    started=time.monotonic()
    deadline=started+LIMIT

    def browse(ctx):
        page=ctx.pages[0] if ctx.pages else ctx.new_page()
        net.attach(page, trusted_page, trusted_wss)
        page.set_default_timeout(2100)
        # Первый запрос истории может прийти до DOMContentLoaded.
        net.active=True
        response=page.goto(url,wait_until='domcontentloaded',timeout=14000)
        if response is not None and not response.ok:
            return 'network_chat_not_confirmed'
        def confirmed():
            return net.confirm_page(page.url, trusted_page)

        if not confirmed():
            return net.origin_fault
        headings=page.locator('span.title .name .text,span.title .name > .text')
        def target():
            return history_ready(page, headings, title, confirmed)

        def authorization_required():
            return confirmed() and page.evaluate(_AUTH_UI_JS)
        while not cancel.is_set() and time.monotonic()<deadline-15:
            if net.origin_fault or net.fault:
                return net.origin_fault or net.fault
            if authorization_required():
                return 'authorization_required'
            if target() and net.pages:
                break
            pending=[entry for entry in net.pending.values() if entry[0]==net.chat]
            if pending and time.monotonic()-min(entry[2] for entry in pending)>=15:
                return 'network_request_unanswered'
            page.wait_for_timeout(300)
        else:
            return net.origin_fault or net.fault or 'network_chat_not_confirmed'
        # Let the initial request settle before asking the UI for older history.
        page.wait_for_timeout(600)
        while not net.origin_fault and not cancel.is_set() and time.monotonic()<deadline and not net.fault:
            if not target():
                return 'authorization_required' if authorization_required() else 'network_chat_lost'
            pending=[entry for entry in net.pending.values() if entry[0]==net.chat]
            if pending:
                if time.monotonic()-min(entry[2] for entry in pending)>=15:
                    return 'network_request_unanswered'
                page.wait_for_timeout(150)
                continue
            if net.pages and net.pages[-1][0].stamp<net.start_ms:
                break
            if net.steps>=min(MAX_STEPS,step_limit):
                break
            box=page.locator(TIMELINE).bounding_box()
            if not box:
                return 'network_timeline_missing'
            progress({'stage':f'Сетевое наблюдение · порций {len(net.pages)} · прокруток {net.steps+1}'})
            if not confirmed():
                return net.origin_fault
            page.mouse.move(box['x']+box['width']*.50,box['y']+box['height']*.40)
            if cancel.is_set() or time.monotonic()>=deadline or not confirmed():
                break
            net.steps+=1
            page.mouse.wheel(0,-max(1250,int(box['height']*2.0)))
            for _ in range(8):
                if net.origin_fault or cancel.is_set() or time.monotonic()>=deadline:
                    break
                page.wait_for_timeout(150)
        if net.origin_fault:
            return net.origin_fault
        socket=net.target_socket
        def unresolved():
            return net.contacts.unresolved(socket,net.pages,net.start_ms,net.end_ms)
        if not cancel.is_set() and unresolved() and not net.fault:
            stop=min(deadline,time.monotonic()+CONTACT_WINDOW_MS/1000)
            while not net.origin_fault and not cancel.is_set() and unresolved() and socket not in net.closed and socket not in net.contacts.relogged:
                wait_ms=min(125,int((stop-time.monotonic())*1000))
                if wait_ms<=0:
                    break
                page.wait_for_timeout(wait_ms)
            many=unresolved()
            viewer=net.contacts.login.get(socket)
            if not net.origin_fault and viewer and many and not cancel.is_set() and target() and socket not in net.closed:
                available_ms=min(1000,int((deadline-time.monotonic())*1000))
                if available_ms>0:
                    try:
                        order=sorted(many)[:256]
                        raw=read_cached_names(page,viewer,order,timeout_ms=available_ms)
                        if (not net.origin_fault and not cancel.is_set() and socket not in net.closed and target()
                                and net.contacts.login.get(socket)==viewer and time.monotonic()<deadline):
                            net.contacts.add_cached(socket,raw,set(order))
                    except Exception:
                        # Optional enrichment fails closed.
                        net.cache_error=True
        if not confirmed():
            return net.origin_fault
        if not cancel.is_set() and not target():
            return 'authorization_required' if authorization_required() else 'network_chat_lost'
        return None

    def verified_browse(ctx):
        # Ранние кадры остаются предварительными до проверки страницы и чата.
        # Даже при исключении не отдаём их в обработчик частичных результатов.
        admitted = False
        try:
            reason = browse(ctx)
            # При ошибке стыка уже подтверждённые порции остаются доступны.
            # Спорные сообщения исключает источник по quarantined_ids.
            safe_partial = net.fault in (None, 'network_overlap_conflict', 'network_no_progress',
                                         'network_equal_time_boundary', 'network_boundary_unconfirmed')
            admitted = safe_partial and not (reason or net.origin_fault or cancel.is_set())
            return reason
        finally:
            if not admitted:
                net.pages.clear()

    outcome=None
    try:
        with sync_playwright() as p:
            context=p.chromium.launch_persistent_context(str(profile),channel='chromium',
                headless=True,accept_downloads=False,timeout=15000,viewport={'width':1440,'height':1030})
            outcome=close_context(net,context,verified_browse)
    except Exception as error:
        if outcome is None:
            issues=BrowserFailures(error,quarantined_ids=net.quarantined_ids)
            return net.pages, net.fault or 'network_browser_interrupted', net.steps, issues, network_details(net)
        pages,fault,steps,issues,details=outcome
        if fault:
            issues=BrowserFailures(issues.primary,(*issues.cleanup,error),quarantined_ids=issues.quarantined_ids)
        else:
            issues=BrowserFailures(error,quarantined_ids=issues.quarantined_ids)
        return pages, fault or 'network_context_close_failed', steps, issues, details
    return outcome

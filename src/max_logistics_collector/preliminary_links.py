"""Private preliminary records; UUIDs here are journal handles, never message IDs."""
from dataclasses import asdict
from datetime import datetime,UTC
from pathlib import Path
from uuid import uuid4
import json

from .experiment import ExperimentError
from .private_files import check_private
from .history_probe import _outside
from .period_trial import _json
from .storage import MessageKey,MessageObservation,TextReading,AuthorReading,MessageTimeReading
from .reply_ui import EDITOR_JS,DEFAULT_SETTINGS,assert_empty
from .history_reply_probe import require_authenticated


class PreliminaryJournal:
    def __init__(self,path):
        self.path=_outside(path);check_private(self.path.parent)
        if self.path.exists():
            check_private(self.path)
            self.data=json.loads(self.path.read_text(encoding='utf-8'))
            if self.data.get('format')!=1:raise ExperimentError('preliminary_format')
        else:
            self.data={'format':1,'records':{}};self.flush()

    def bind(self,store):
        identity=store.storage_identity()
        previous=self.data.get('storage_identity')
        if previous is None:
            if self.data['records']:raise ExperimentError('unbound_preliminary_journal')
            self.data['storage_identity']=identity;self.flush()
        elif previous!=identity:raise ExperimentError('preliminary_storage_identity_mismatch')

    def assert_store(self,store):
        if self.data.get('storage_identity')!=store.storage_identity():
            raise ExperimentError('preliminary_storage_identity_mismatch')

    def flush(self):
        _json(self.path,self.data)

    def add(self,token,*,scope,fields,reading,observed_at,reason):
        records=self.data['records']
        if token not in records:
            records[token]={'journal_id':token,'scope':asdict(scope),'state':'pending',
                'observed_at':observed_at.isoformat(),'text':asdict(fields[0]),
                'author':asdict(AuthorReading(fields[1],'message_header')) if fields[1] else None,
                'message_time':asdict(reading) if reading is not None else None,'failures':[]}
        records[token]['failures'].append(reason);self.flush()

    def promote(self,token,key,store,run_id):
        self.assert_store(store)
        record=self.data['records'][token]
        if asdict(key)|record['scope']!=asdict(key):
            raise ExperimentError('preliminary_scope_mismatch')
        if record['state']=='resolved':
            if record['key']!=asdict(key):raise ExperimentError('preliminary_identity_conflict')
            return
        if record.get('key') is not None and record['key']!=asdict(key):
            raise ExperimentError('preliminary_identity_conflict')
        # Persist exact intent before Store input. Public observe is idempotent
        # for this original run/event/payload, including after a closed run.
        record.update(state='promoting',key=asdict(key))
        record.setdefault('confirmed_at',datetime.now(UTC).isoformat())
        record.setdefault('run_id',run_id);self.flush()
        observation=MessageObservation(key,record['confirmed_at'],TextReading(**record['text']),
            AuthorReading(**record['author']) if record['author'] else None,
            MessageTimeReading(**record['message_time']) if record['message_time'] else None)
        store.observe(record['run_id'],'preliminary-'+token,observation)
        record['state']='resolved'
        try:self.flush()
        except BaseException:
            record['state']='promoting';raise

    def pending(self):
        return {k:v for k,v in self.data['records'].items() if v['state']!='resolved'}


class PreliminaryLinks:
    """Only exact live-node addressed retries; no text/time reacquisition."""
    def __init__(self,adapter,journal,store,run_id,*,save=lambda progress:None):
        self.adapter=adapter;self.journal=journal;self.store=store;self.run_id=run_id;self.save=save
        journal.bind(store)
        self.owner=str(uuid4());self.bindings={};self.anchor=None;self.closed=False
        self.progress={'cards_viewed':0,'confirmed_messages':0,'preliminary_records':len(journal.pending()),'processing_errors':0}
        self.viewed=set();self.confirmed=set();self.quarantined=set()

    def token(self,node,*,create=False):
        return node.evaluate("""(n,c)=>{
          const k='__collectorPreliminary_'+c.owner;
          if(!window[k])window[k]=new WeakMap();
          let id=window[k].get(n);
          if(!id&&c.create){id=c.token;window[k].set(n,id);}
          return id||null;
        }""",{'owner':self.owner,'create':create,'token':str(uuid4())})

    def publish(self):
        self.progress['preliminary_records']=len(self.journal.pending());self.save(dict(self.progress))

    def view(self,node):
        token=self.token(node,create=True)
        if token not in self.viewed:
            self.viewed.add(token);self.progress['cards_viewed']+=1;self.publish()
        return token not in self.journal.pending()

    def quarantine_new_nodes(self,original_nodes):
        # Physical membership only; never identify a replacement by text/ordinal.
        current=self.adapter._timeline().locator(self.adapter.contract.message).element_handles()
        try:
            for node in current:
                if not node.evaluate('(n,old)=>old.includes(n)',original_nodes):
                    self.quarantined.add(self.token(node,create=True))
        finally:
            for node in current:node.dispose()

    def before_link(self,node,fields,reading):
        if not self.adapter.recovery_enabled:return True
        require_authenticated(self.adapter.page)
        token=self.token(node,create=True)
        if token not in self.quarantined:return True
        self.journal.add(token,scope=self.adapter.scope,fields=fields,reading=reading,
            observed_at=self.adapter.clock(),reason={'stage':'target_lost_quarantine',
                'type':'UnidentifiedReplacement','call_log':'New physical node appeared during target loss; no input attempted'})
        self.progress['processing_errors']+=1;self.publish();return False


    def failed_fields(self,node,error,*,day_raw=None):
        fields=getattr(error,'available_fields',None) or (TextReading('absent'),None,None)
        token=self.token(node,create=True)
        self.journal.add(token,scope=self.adapter.scope,fields=fields,reading=None,
            observed_at=self.adapter.clock(),reason={'stage':'read_card','type':type(error).__name__,'call_log':str(error),
              'attempts':getattr(error,'attempts',0)})
        record=self.journal.data['records'][token]
        record.update(day_raw=day_raw,raw_clock=fields[2],retry_reason='field_reading_requires_recheck')
        self.journal.flush()
        self.progress['processing_errors']+=1;self.publish()
        self.guard(node)

    def unsupported(self,node,evidence):
        token=self.token(node,create=True)
        if token in self.journal.data['records']:return
        self.view(node)
        self.journal.add(token,scope=self.adapter.scope,fields=(TextReading('absent'),None,None),reading=None,
            observed_at=self.adapter.clock(),reason={'stage':'unsupported_card','type':'UnclassifiedCard',
             'call_log':'DOM structure is not confirmed; no extraction input attempted','dom':evidence})
        self.progress['processing_errors']+=1;self.publish()

    def copied(self,node,key):
        # Called only after existing fresh-link and exact-card checks succeed.
        if self.anchor:self.anchor[0].dispose()
        held=node.evaluate_handle('n=>n').as_element();self.anchor=(held,key)
        if not self.adapter.recovery_enabled and self.token(node) is not None:
            self.confirmed.add(key);self.progress['confirmed_messages']=len(self.confirmed);self.publish()

    def accepted(self,node,key):
        if not self.adapter.recovery_enabled:return
        self.confirmed.add(key);self.progress['confirmed_messages']=len(self.confirmed);self.publish()

    def safe_ui(self,node):
        a=self.adapter;a._budget();require_authenticated(a.page)
        assert_empty(a.page.evaluate(EDITOR_JS,DEFAULT_SETTINGS))
        title=a.page.locator(a.contract.chat_title)
        if title.count()!=1 or title.inner_text()!=a.expected_title:
            raise ExperimentError('preliminary_chat_lost')
        if node is not None and not node.evaluate('(n,s)=>n.isConnected&&document.querySelector(s)?.contains(n)',a.contract.timeline):
            raise ExperimentError('preliminary_target_lost')
        # No dismissal input: an uncertain open menu or popover stops the run.
        unsafe=a.page.locator('[role="menu"],[role="menuitem"],[role="dialog"]')
        if any(unsafe.nth(i).is_visible() for i in range(unsafe.count())):
            raise ExperimentError('preliminary_input_state_unknown')
        item=a.page.get_by_text('\u0421\u043a\u043e\u043f\u0438\u0440\u043e\u0432\u0430\u0442\u044c \u0441\u0441\u044b\u043b\u043a\u0443 \u043d\u0430 \u0441\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u0435',exact=True)
        if any(item.nth(i).is_visible() for i in range(item.count())):
            raise ExperimentError('preliminary_input_state_unknown')

    def guard(self,node):
        live=node if node is not None and node.evaluate('n=>n.isConnected') else None
        self.safe_ui(live)
        if self.anchor is None:raise ExperimentError('preliminary_chat_identity_unavailable')
        anchor,key=self.anchor
        if not anchor.evaluate('n=>n.isConnected'):raise ExperimentError('preliminary_chat_identity_unavailable')
        # Same exact known card, fresh full chat ID; not a collection replay.
        held=anchor.evaluate_handle('n=>n').as_element()
        try:
            fresh=self.adapter._copy_key(held)
            if fresh!=key:raise ExperimentError('preliminary_chat_identity_changed')
        finally:held.dispose()
        self.safe_ui(live)

    def failed(self,node,fields,reading,error):
        from playwright.sync_api import TimeoutError as BrowserTimeout
        stage=getattr(error,'copy_failure_stage',None)
        eligible=(isinstance(error,BrowserTimeout) and stage in ('controls_visible','copy_action_visible'))
        from .ui_recovery import UIExhausted,restore_after_error
        eligible=eligible or (self.adapter.recovery_enabled and isinstance(error,UIExhausted) and error.operation.startswith('copy_link'))
        eligible=eligible or (type(error) is ExperimentError and str(error)=='menu_rerender_limit' and stage=='controls_visible')
        self.progress['processing_errors']+=1
        if not eligible:
            self.publish();return False
        token=self.token(node,create=True)
        # Save available evidence before UI recovery; even an unsafe state must
        # not erase the preliminary payload. Journal I/O failures are global.
        self.journal.add(token,scope=self.adapter.scope,fields=fields,reading=reading,
            observed_at=self.adapter.clock(),reason={'stage':stage,'type':type(error).__name__,'call_log':str(error)})
        self.publish()
        if self.adapter.recovery_enabled:restore_after_error(self.adapter,error)
        self.guard(node)
        if node.evaluate('n=>n.isConnected') and token not in self.bindings:self.bindings[token]=node.evaluate_handle('n=>n').as_element()
        return True

    def retry(self,token):
        self.journal.assert_store(self.store)
        record=self.journal.data['records'][token]
        if record['state']=='resolved':return MessageKey(**record['key'])
        if record['state']=='promoting':
            key=MessageKey(**record['key']);self.journal.promote(token,key,self.store,self.run_id());self.publish();return key
        if record.get('message_time') is None:
            record['retry_reason']='unconfirmed_fields_require_new_evidence';self.journal.flush();return None
        node=self.bindings.get(token)
        if node is None or not node.evaluate('n=>n.isConnected'):
            record['retry_reason']='live_identity_binding_unavailable';self.journal.flush();return None
        self.guard(node)
        day=self.adapter._day_for(node)
        fields=self.adapter._fields(node,day=day)
        reading,_=self.adapter._message_time(node,day,fields[2])
        if (asdict(fields[0])!=record['text'] or asdict(reading)!=record['message_time']
                or fields[1]!=(record['author']['name'] if record['author'] else None)):
            record['retry_reason']='bound_card_content_changed';self.journal.flush();return None
        try:key=self.adapter._copy_key(node)
        except Exception as error:
            if not self.failed(node,fields,reading,error):raise
            return None
        if self.adapter._fields(node,day=day)!=fields or self.adapter._day_for(node)!=day:
            raise ExperimentError('message_changed_during_link_copy')
        self.journal.promote(token,key,self.store,self.run_id());self.accepted(node,key);self.publish();return key

    def close(self):
        if self.closed:return
        for node in self.bindings.values():node.dispose()
        if self.anchor:self.anchor[0].dispose()
        self.bindings.clear();self.anchor=None;self.closed=True

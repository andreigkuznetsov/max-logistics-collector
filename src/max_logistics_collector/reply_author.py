"""Bounded author enrichment of already identified messages; never opens profiles."""
from dataclasses import dataclass,asdict
import sys,time
from uuid import uuid4
from .experiment import ExperimentError
from .reply_ui import DEFAULT_SETTINGS, EDITOR_JS, assert_empty, assert_editor, read_reply, read_quote_text
from .storage import AuthorReading
from .private_diagnostics import _AUTH_UI_JS
from .message_text import read_message_text


OWN_HEADER_JS='''n=>{
  const bodies=[...n.querySelectorAll('.bubble > .bubbleContent')].filter(b=>!b.parentElement.closest('.bubbleContent'));
  if(bodies.length!==1)return {name:null,reason:'own_body_not_unique',count:bodies.length};
  const headers=[...bodies[0].querySelectorAll(':scope > .header')];
  const names=headers.flatMap(h=>[...h.querySelectorAll('.name')].filter(x=>!x.parentElement.closest('.name')));
  return {name:names.length===1?names[0].innerText.trim():null,count:names.length,
    reason:names.length>1?'own_header_ambiguous':'own_header_absent',
    matches:names.slice(0,8).map(x=>({html:x.outerHTML.slice(0,2000)}))};}'''


@dataclass(frozen=True)
class AuthorResult:
    author: AuthorReading | None
    unknown_reason: str | None = None
    target_confirmed: bool = True


class ReplyAuthorResolver:
    def __init__(self, adapter, *, save=lambda name, value: None):
        self.a=adapter; self.page=adapter.page; self.save=save
        self.settings=dict(DEFAULT_SETTINGS); self.inputs=0

    def chat(self):
        if getattr(self.a,'recovery_enabled',False):
            from .history_reply_probe import require_authenticated
            require_authenticated(self.page)
        self.a._timeline()
        if not self.a.expected_title or not self.a.contract.chat_title:
            raise ExperimentError('reply_chat_contract_required')
        # Reply's own title may share the header's structural class names.
        # A composer title is never the open chat header.
        title=self.page.locator(self.a.contract.chat_title).and_(
            self.page.locator(':not([data-testid="composer"] *)'))
        if title.count()!=1 or not title.is_visible() or title.inner_text()!=self.a.expected_title:
            self.save('chat-guard-failure.json',{'selector':self.a.contract.chat_title,
                'excluded':'[data-testid="composer"] descendants','count':title.count(),
                'matches':title.evaluate_all('ns=>ns.slice(0,8).map(n=>({attributes:Object.fromEntries([...n.attributes].map(a=>[a.name,a.value])),html:n.outerHTML.slice(0,3000)}))')})
            raise ExperimentError('reply_target_chat_changed')

    def safe(self):
        self.chat()
        state=self.page.evaluate(EDITOR_JS,self.settings)
        assert_empty(state)
        return state

    def active(self):
        self.chat()
        state=self.page.evaluate(EDITOR_JS,self.settings)
        assert_editor(state)
        if state['panel']!=1 or not state['activeReply']:
            raise ExperimentError('reply_panel_state_unconfirmed')
        return state

    def evidence(self, stage, root, selector):
        from .copy_evidence import FRAGMENT_JS
        value=root.evaluate('''(n,s)=>{'''+FRAGMENT_JS+'''const a=[...n.querySelectorAll(s)];return {
          selector:s,count:a.length,matches:a.slice(0,8).map(e=>({tag:e.tagName,
          attributes:Object.fromEntries([...e.attributes].map(a=>[a.name,a.value])),
          html:e.outerHTML.slice(0,4000)})),context:a.length?null:fragment(n,4000)};}''',selector)
        self.save(stage+'.json',value)
        return value

    def text(self,node):
        elements=node.query_selector_all(self.a.contract.text)
        try:
            if len(elements)!=1:
                self.evidence('text-failure',node,self.a.contract.text)
                raise ExperimentError('author_text_not_unique')
            return read_message_text(elements[0])
        finally:
            for element in elements:element.dispose()

    def expected_text(self,node,text):
        if text is not None:return self.text(node)
        elements=node.query_selector_all(self.a.contract.text)
        try:
            if elements:raise ExperimentError('author_target_changed')
            return None
        finally:
            for element in elements:element.dispose()

    def current_text(self,node):
        """Own text of an identified live card, never a quote or stored value."""
        elements=node.query_selector_all(self.a.contract.text)
        try:
            if len(elements)>1:
                self.evidence('text-failure',node,self.a.contract.text)
                raise ExperimentError('author_text_not_unique')
            return read_message_text(elements[0]) if elements else None
        finally:
            for element in elements:element.dispose()

    def _lookup_clock(self,node):
        day=self.a._day_for(node)
        raw=self.a._clock_text(node,day=day)
        _,local=self.a._message_time(node,day,raw)
        return day,raw,local

    def _textless_candidates(self,nodes,minute,*,include_text=False):
        snapshots={}
        for node in nodes:
            elements=node.query_selector_all(self.a.contract.text)
            try:
                if elements and not include_text:continue
            finally:
                for element in elements:element.dispose()
            try:
                day=self.a._day_for(node)
                if day!=minute.date():continue
                snapshot=self._lookup_clock(node)
            except ExperimentError as error:
                from .ui_recovery import UIExhausted
                try:
                    self.save('lookup-time-failure.json',{'rule':'reliable_day_and_own_minute',
                        'expected_ui_minute':minute.isoformat(),'error':str(error),
                        'clock':self.evidence('lookup-time-elements',node,self.a.contract.clock)})
                except BaseException as diagnostic_error:
                    error.add_note('lookup_time_diagnostic_failed: '+type(diagnostic_error).__name__)
                raise UIExhausted('message_lookup',0,error) from error
            if snapshot[2]==minute:snapshots[node]=snapshot
        return snapshots

    def _same_textless_card(self,node,snapshot):
        return self._same_lookup_card(node,snapshot,None)

    def _same_lookup_card(self,node,snapshot,text):
        from .ui_recovery import UITargetLost
        try:
            unchanged=(node.evaluate('n=>n.isConnected') and self.current_text(node)==text
                and self._lookup_clock(node)==snapshot)
        except ExperimentError as error:
            raise UITargetLost('message_lookup_target_changed',1,error) from error
        if not unchanged:
            raise UITargetLost('message_lookup_target_changed',1)

    def _same_time_candidates(self,timeline,snapshots,minute,*,include_text=False):
        from .ui_recovery import UIExhausted
        current=timeline.locator(self.a.contract.message).element_handles()
        try:
            fresh=self._textless_candidates(current,minute,include_text=include_text)
            if len(fresh)!=len(snapshots) or any(not node.evaluate(
                    '(n,others)=>n.isConnected&&others.filter(other=>other===n).length===1',list(fresh))
                    for node in snapshots):
                self.save('lookup-time-failure.json',{'rule':'same_physical_time_candidates',
                    'before_count':len(snapshots),'after_count':len(fresh),
                    'expected_ui_minute':minute.isoformat()})
                raise UIExhausted('message_lookup_changed_candidates',1)
        finally:
            for node in current:node.dispose()

    def find(self,key,text,*,allow_scroll=True,expected_time=None,match_saved_text=True,diagnostic_prefix=''):
        """Text narrows work only; each matching card must yield its full fresh key."""
        minute=None
        if type(match_saved_text) is not bool:raise ValueError('lookup_text_filter_boolean_required')
        if text is None or expected_time is not None or not match_saved_text:
            from .message_lookup_time import lookup_minute
            try:minute=lookup_minute(self.a,expected_time)
            except ExperimentError as error:
                try:
                    self.save('lookup-time-failure.json',{'rule':'saved_minute_and_confirmed_offsets',
                        'error':str(error),'cause':str(getattr(error,'cause',None)),
                        'ui_offset':str(self.a.offset)})
                except BaseException as diagnostic_error:
                    error.add_note('lookup_time_diagnostic_failed: '+type(diagnostic_error).__name__)
                raise
        while True:
            self.safe();self.a._budget()
            timeline=self.a._timeline();nodes=timeline.locator(self.a.contract.message).element_handles()
            selected=[];keep=None;self.lookup_key_checks=0;text_candidates=[];candidate_texts={}
            try:
                if len(nodes)>getattr(self.a,'card_limit',100):raise ExperimentError('author_card_limit')
                include_text=text is not None or not match_saved_text
                time_candidates=self._textless_candidates(nodes,minute,include_text=include_text) if minute else {}
                for node in nodes:
                    if minute is not None and node not in time_candidates:continue
                    live_text=self.current_text(node) if not match_saved_text else text
                    candidate_texts[node]=live_text
                    matches=node.query_selector_all(self.a.contract.text)
                    try:
                        if not match_saved_text:pass
                        elif text is None:
                            if matches:continue
                        elif not any(read_message_text(value)==text for value in matches):continue
                    finally:
                        for value in matches:value.dispose()
                    if match_saved_text and text is not None and self.text(node)!=text:continue
                    text_candidates.append(node.evaluate('n=>({attributes:Object.fromEntries([...n.attributes].map(a=>[a.name,a.value])),html:n.outerHTML.slice(0,3000)})') if len(text_candidates)<8 else None)
                    from .ui_recovery import budget_snapshot
                    started=time.monotonic();candidate_error=None
                    result={'candidate_token':uuid4().hex,'expected_key':asdict(key),'obtained_key':None,
                        'identity_checks_passed':False,'matches_expected':False,'budget_before':budget_snapshot(self.a)}
                    try:
                        if minute:self._same_lookup_card(node,time_candidates[node],live_text)
                        self.lookup_key_checks+=1
                        candidate=self.a._copy_key(node);result['obtained_key']=asdict(candidate)
                        if minute:self._same_lookup_card(node,time_candidates[node],live_text)
                        elif not node.evaluate('n=>n.isConnected') or self.expected_text(node,text)!=text:
                            raise ExperimentError('author_target_changed')
                        result.update(identity_checks_passed=True,matches_expected=candidate==key)
                        if candidate==key:selected.append(node)
                    except BaseException as error:candidate_error=error;raise
                    finally:
                        from .copy_evidence import error_chain
                        result.update(elapsed_s=time.monotonic()-started,budget_after=budget_snapshot(self.a),error_chain=error_chain(candidate_error))
                        try:self.save('lookup-candidate-'+result['candidate_token']+'.json',result)
                        except BaseException as diagnostic:
                            if candidate_error is None:raise
                            candidate_error.add_note('candidate_diagnostic_failed: '+type(diagnostic).__name__)
                self.save(diagnostic_prefix+'lookup.json',{'card_count':len(nodes),'matched_key_count':len(selected),
                    'match_saved_text':match_saved_text,
                    'expected_ui_minute':minute.isoformat() if minute else None,
                    'time_candidate_count':len(time_candidates) if minute else None,
                    'text_candidate_count':len(text_candidates),'text_candidates':text_candidates[:8],
                    'context':timeline.evaluate('n=>n.outerHTML.slice(0,4000)') if not selected else None,
                    'key':key.source_message_id,'matches':[n.evaluate('n=>({attributes:Object.fromEntries([...n.attributes].map(a=>[a.name,a.value])),html:n.outerHTML.slice(0,4000)})') for n in selected[:8]]})
                if len(selected)>1:
                    if getattr(self.a,'recovery_enabled',False):
                        from .ui_recovery import UITargetLost
                        raise UITargetLost('message_lookup_ambiguous',1)
                    raise ExperimentError('author_target_ambiguous')
                if selected:
                    if minute:
                        self.safe();self._same_time_candidates(timeline,time_candidates,minute,include_text=include_text)
                        self._same_lookup_card(selected[0],time_candidates[selected[0]],candidate_texts[selected[0]])
                    keep=selected[0];return keep
            finally:
                original=sys.exception()
                try:
                    for node in nodes:
                        if node is not keep:node.dispose()
                except BaseException as cleanup:
                    from .ui_recovery import recoverable,UIUnsafe
                    recovery=getattr(self.a,'recovery_enabled',False)
                    if original is not None and (not recovery or not recoverable(original)):
                        original.add_note('lookup_cleanup_failed: '+type(cleanup).__name__+': '+str(cleanup))
                    elif recovery:raise UIUnsafe('lookup_cleanup_unconfirmed') from cleanup
                    else:raise
            if not allow_scroll:
                if getattr(self.a,'recovery_enabled',False):
                    from .ui_recovery import UITargetLost,UIExhausted
                    if diagnostic_prefix:raise UITargetLost('message_lookup_target_changed',1)
                    raise UIExhausted('message_lookup',1)
                raise ExperimentError('author_target_changed')
            # Existing navigation/scroll machinery, bounded by the adapter's
            # shared wall and scroll budgets. No history-completeness inference.
            if getattr(self.a,'recovery_enabled',False):
                from .ui_recovery import UIExhausted
                try:self.a._scroll_window(timeline,newest=False)
                except UIExhausted as error:raise UIExhausted('message_lookup',error.attempts,error) from error
                continue
            before=timeline.inner_text();self.a._scroll(timeline,newest=False)
            self.page.wait_for_function('v=>document.querySelector(v.s)?.innerText!==v.before',
                arg={'s':self.a.contract.timeline,'before':before},timeout=self.a._budget())

    def own_header(self,node):
        # Nested .name wrappers count once; quote bubble headers never qualify.
        value=node.evaluate(OWN_HEADER_JS)
        self.save('own-header.json',value)
        return value['name'] or None

    def confirm_author_target(self,node,key,text,*,own_name=None,expected_time=None):
        """Re-enumerate and recopy after reading; text/DOM identity are not keys.

        Keep the old reference only as an identity witness. All fresh fields and
        input use the newly resolved handle, and no neighbour/replacement is
        accepted after the Reply boundary. Recheck diagnostics stay separate.
        """
        fresh=self.find(key,text,allow_scroll=False,diagnostic_prefix='author-recheck-',expected_time=expected_time)
        try:
            if not node.evaluate('(old,current)=>old.isConnected&&old===current',fresh):
                raise ExperimentError('author_target_changed')
            if own_name is not None and self.own_header(fresh)!=own_name:
                raise ExperimentError('author_target_changed')
            self.safe()
            self.a._budget()
            self.save('author-association.json',{'key':asdict(key),
                'fresh_full_key_reconfirmed':True,'same_physical_card':True,
                'own_header_reconfirmed':own_name is not None})
        finally:fresh.dispose()

    def resolve(self,key,text,*,force_panel=False,expected_time=None):
        if getattr(self.a,'recovery_enabled',False):return self._resolve_recovering(key,text,force_panel,expected_time)
        node=None;panel=None
        try:
            self.safe();node=self.find(key,text,expected_time=expected_time)
            name=self.own_header(node)
            if name:
                if not node.evaluate('n=>n.isConnected') or self.expected_text(node,text)!=text:
                    raise ExperimentError('author_target_changed')
                self.safe()
                self.confirm_author_target(node,key,text,own_name=name,expected_time=expected_time)
                return AuthorResult(AuthorReading(name,'message_header'))
            if text is None:
                self.safe()
                return AuthorResult(None,'own_text_absent_for_safe_reply_author_check')
            # Repeat identity immediately before native Reply input.
            if self.a._copy_key(node)!=key:raise ExperimentError('author_target_changed')
            self.safe()
            node.hover(timeout=self.a._budget())
            selector='.messageControls button[aria-label="Ответить"]:has(use[href="#icon_reply_fill"])'
            self.evidence('reply-button',node,selector)
            buttons=node.query_selector_all(selector)
            if len(buttons)!=1:
                for button in buttons:button.dispose()
                if not node.evaluate('n=>n.isConnected'):raise ExperimentError('author_target_lost')
                self.safe()
                return AuthorResult(None,'reply_button_absent' if not buttons else 'reply_button_ambiguous')
            button=buttons[0]
            try:
                if not node.evaluate('n=>n.isConnected') or self.text(node)!=text:
                    raise ExperimentError('author_target_changed')
                self.safe()  # Recheck after hover/evidence/field reads, before input.
                if self.inputs>=100:raise ExperimentError('author_reply_input_limit')
                self.inputs+=1
                # A click exception has an unknown outcome and is never retried.
                button.click(timeout=self.a._budget())
            finally:button.dispose()
            # Retain only an identity witness across the Reply/close boundary;
            # confirm_author_target re-enumerates before any new source input.
            panel=self.page.locator(self.settings['composer']).locator(self.settings['panel'])
            panel.wait_for(state='visible',timeout=self.a._budget())
            root=self.page.locator(self.settings['composer']).element_handle()
            try:self.evidence('reply-panel',root,self.settings['panel'])
            finally:root.dispose()
            self.active()
            try:
                reading=read_reply(self.page,self.settings,text)
            except RuntimeError as error:
                # Only a missing/empty name is recoverable. A wrong quote or
                # ambiguous panel is a loss of association and aborts the run.
                if str(error)!='reply_name_unconfirmed':raise
                quote=panel.locator(':scope > .content')
                if quote.count()!=1 or read_quote_text(quote).strip()!=text.strip():raise
                self.close(panel,expected_quote=text)
                self.confirm_author_target(node,key,text,expected_time=expected_time)
                return AuthorResult(None,'reply_name_absent')
            self.save('reply-reading.json',{'key':key.source_message_id,**reading})
            self.close(panel,expected_quote=text,expected_name=reading['name'])
            self.confirm_author_target(node,key,text,expected_time=expected_time)
            return AuthorResult(AuthorReading(reading['name'],'reply_panel'))
        except BaseException:
            # Capture before the outer browser owner closes. Never clean an
            # uncertain panel by guessing or replay an input after its failure.
            try:
                if not self.page.evaluate(_AUTH_UI_JS):
                    self.save('reply-failure-editor.json',self.page.evaluate(EDITOR_JS,self.settings))
                    root=self.page.locator('body').element_handle()
                    try:self.evidence('reply-failure-locators',root,self.settings['panel'])
                    finally:root.dispose()
            except BaseException as diagnostic_error:
                self.a._event('reply_diagnostic_unavailable',error_type=type(diagnostic_error).__name__)
            raise
        finally:
            if node is not None:node.dispose()

    def close(self,panel,*,expected_quote,expected_name=None,expected_panel=None):
        if getattr(self.a,'recovery_enabled',False):return self._close_recovering(panel,expected_quote=expected_quote,expected_name=expected_name,expected_panel=expected_panel)
        self.active()
        if panel.count()!=1:raise ExperimentError('reply_panel_not_unique')
        quote=panel.locator(':scope > .content')
        if quote.count()!=1 or read_quote_text(quote).strip()!=expected_quote.strip():
            raise ExperimentError('reply_panel_changed_before_close')
        if expected_name is not None:
            current=read_reply(self.page,self.settings,expected_quote)
            if current['name']!=expected_name:raise ExperimentError('reply_panel_changed_before_close')
        button=panel.locator(self.settings['close'])
        if button.count()!=1:raise ExperimentError('reply_close_not_unique')
        self.active()  # Read/identity checks above may have yielded to the UI.
        button.click(timeout=self.a._budget())
        panel.wait_for(state='hidden',timeout=self.a._budget())
        self.safe()


    def _resolve_recovering(self,key,text,force_panel=False,expected_time=None):
        from .ui_recovery import run_ui,UIExhausted,UIUnsafe,UITargetLost,UIFieldUnavailable
        node=None;owned=False;native_owned=False;input_evidence=None;panel_identity=None;identity_confirmed=False
        panel=self.page.locator(self.settings['composer']).locator(self.settings['panel'])
        def panel_probe(wait_ms=0):
            nonlocal native_owned,panel_identity
            if wait_ms:
                try:panel.wait_for(state='visible',timeout=max(1,wait_ms))
                except Exception as error:
                    from playwright.sync_api import TimeoutError
                    if not isinstance(error,TimeoutError):raise
            if not panel.count() or not panel.is_visible():return None
            if input_evidence is not None:native_owned=input_evidence.confirmed()
            if not owned or not native_owned:raise UIUnsafe('reply_panel_not_owned_native_input')
            current=panel.element_handle()
            if panel_identity is None:panel_identity=current
            else:
                try:
                    if not panel_identity.evaluate('(n,current)=>n.isConnected&&n===current',current):
                        raise UIUnsafe('reply_panel_identity_changed')
                finally:current.dispose()
            self.active()
            quote=panel.locator(':scope > .content')
            if quote.count()!=1 or read_quote_text(quote).strip()!=text.strip():
                raise UIUnsafe('reply_panel_association_lost')
            return True
        def confirm_final(own_name=None):
            nonlocal identity_confirmed
            identity_confirmed=False
            try:self.confirm_author_target(node,key,text,own_name=own_name,expected_time=expected_time)
            except ExperimentError as error:
                if str(error)!='author_target_changed':raise
                raise UITargetLost('author_target_changed',1,error) from error
            identity_confirmed=True
        try:
            self.safe();node=self.find(key,text,expected_time=expected_time);identity_confirmed=True
            header={}
            def read_header():header['name']=self.own_header(node)
            run_ui(self.a,'author_header',read_header,lambda wait:header if 'name' in header else None,lambda error:self.safe())
            name=header['name']
            if name and not force_panel:
                confirm_final(own_name=name)
                return AuthorResult(AuthorReading(name,'message_header'))
            if text is None:
                from .reply_causality import resolve_textless
                confirm_final()
                result=resolve_textless(self,key,node)
                if result.author is not None:confirm_final()
                return result
            if self.a._copy_key(node)!=key:raise UITargetLost('reply_target',1)
            from .ui_recovery import InputEvidence
            input_evidence=InputEvidence(node,'.messageControls button[aria-label]')
            def open_reply():
                nonlocal owned
                self.safe()
                if not node.evaluate('n=>n.isConnected') or self.text(node)!=text:
                    raise UITargetLost('reply_target',1)
                input_evidence.begin()
                node.hover(timeout=self.a._budget())
                selector='.messageControls button[aria-label="\u041e\u0442\u0432\u0435\u0442\u0438\u0442\u044c"]:has(use[href="#icon_reply_fill"])'
                self.evidence('reply-button',node,selector)
                buttons=node.query_selector_all(selector)
                try:
                    if len(buttons)!=1:raise UIFieldUnavailable('reply_button_not_unique')
                    timeout=self.a._budget();owned=True;self.inputs+=1
                    input_evidence.click(buttons[0],timeout=timeout)
                finally:
                    for button in buttons:button.dispose()
            def restore_open(error):
                if panel_probe() is None:
                    input_evidence.require_retry_safe();self.safe()
            run_ui(self.a,'reply_open',open_reply,panel_probe,restore_open)
            input_evidence.close();input_evidence=None
            # Retain only the identity witness until final full-key recheck.
            def name_probe(wait_ms=0):
                panel_probe()
                try:return read_reply(self.page,self.settings,text)
                except RuntimeError as error:
                    if str(error)!='reply_name_unconfirmed':raise UIUnsafe(str(error)) from error
                    # Match the original non-recovery path: an owned panel
                    # with the exact quote but no name yields unknown. Do
                    # not exhaust the deadline before closing our preview.
                    return {'name':None}
            reading=run_ui(self.a,'author_read',lambda:None,name_probe,lambda error:panel_probe())
            if reading['name'] is None:
                self.close(panel,expected_quote=text,expected_panel=panel_identity)
                owned=False
                confirm_final()
                return AuthorResult(None,'reply_name_absent')
            self.save('reply-reading.json',{'key':key.source_message_id,**reading})
            self.close(panel,expected_quote=text,expected_name=reading['name'],expected_panel=panel_identity)
            owned=False
            confirm_final()
            return AuthorResult(AuthorReading(reading['name'],'reply_panel'))
        except UIExhausted as error:
            # Keep text/link; only close a panel proven to be ours.
            if owned and panel.count() and panel.is_visible():
                panel_probe();self.close(panel,expected_quote=text,expected_panel=panel_identity)
            from .ui_recovery import restore_after_error
            restore_after_error(self.a,error)
            self.safe()
            self.save('author-unfinished.json',{'operation':error.operation,'attempts':error.attempts,'reason':str(error)})
            confirmed=identity_confirmed and not isinstance(error,UITargetLost) and not error.operation.startswith('copy_link')
            return AuthorResult(None,str(error),confirmed)
        finally:
            if input_evidence is not None:input_evidence.close()
            if panel_identity is not None:panel_identity.dispose()
            if node is not None:node.dispose()


    def _close_recovering(self,panel,*,expected_quote,expected_name=None,expected_panel=None):
        from .ui_recovery import run_ui,UIUnsafe,UIFieldUnavailable,UIExhausted,InputEvidence
        def probe(wait_ms=0):
            if wait_ms:
                try:panel.wait_for(state='hidden',timeout=max(1,wait_ms))
                except Exception as error:
                    from playwright.sync_api import TimeoutError
                    if not isinstance(error,TimeoutError):raise
            if not panel.count() or not panel.is_visible():
                self.safe();return True
            if expected_panel is not None:
                current=panel.element_handle()
                try:
                    if not expected_panel.evaluate('(n,current)=>n.isConnected&&n===current',current):
                        raise UIUnsafe('reply_panel_identity_changed')
                finally:current.dispose()
            self.active()
            quote=panel.locator(':scope > .content')
            if quote.count()!=1 or read_quote_text(quote).strip()!=expected_quote.strip():
                raise UIUnsafe('reply_panel_changed_before_close')
            if expected_name is not None and read_reply(self.page,self.settings,expected_quote)['name']!=expected_name:
                raise UIUnsafe('reply_panel_changed_before_close')
            return None
        if probe() is True:return True
        root=panel.element_handle();evidence=InputEvidence(root,self.settings['close'])
        def action():
            probe()
            if not root.evaluate('n=>n.isConnected'):raise UIUnsafe('reply_panel_replaced_during_close')
            button=panel.locator(self.settings['close'])
            if button.count()!=1:raise UIFieldUnavailable('reply_close_not_unique')
            evidence.begin();evidence.click(button,timeout=self.a._budget())
        def restore(error):
            if probe() is None:evidence.require_retry_safe()
        try:return run_ui(self.a,'reply_close',action,probe,restore)
        except UIExhausted as error:raise UIUnsafe('reply_close_recovery_exhausted') from error
        finally:evidence.close();root.dispose()

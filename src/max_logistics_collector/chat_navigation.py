"""Bounded UI navigation; identity is established by a fresh full-chat link.

No Store access. Reusable by later daily orchestration before it starts any run.
Selectors for the sidebar come from observed MAX structure, not message content.
"""
from dataclasses import dataclass
import re
import sys
import time
from uuid import uuid4
from urllib.parse import urlsplit, urlunsplit

from .experiment import ExperimentError
from .max_browser import message_key,validate_chat_url


@dataclass(frozen=True)
class NavigationContract:
    chat_buttons:str='.scrollListScrollable button.cell:has(h3.title)'
    row_title:str='h3.title'
    search:str=(
        'input[placeholder="Поиск"], input[placeholder="Поиск..."], '
        'input[placeholder="Поиск по чатам"], input[placeholder="Поиск…"], '
        'aside.aside .header .search input.field[placeholder="Найти"]'
    )


class ChatNavigator:
    def __init__(self,adapter,*,deadline,contract=None,save=lambda report:None,initial_transitions=0):
        self.adapter=adapter;self.page=adapter.page;self.deadline=deadline
        self._defer_saves=False;self._save_pending=False
        self.contract=contract or NavigationContract();self._save_callback=save
        self.save=self._save_report
        if type(initial_transitions) is not int or not 0<=initial_transitions<=4:
            raise ExperimentError('navigation_initial_transition_count')
        self.report={'navigation_id':str(uuid4()),'stage':'navigation','confirmed':False,'transitions':initial_transitions,
                     'startup_transitions':initial_transitions,'actions':[]}

    def _save_report(self,value):
        if self._defer_saves:
            self._save_pending=True;return
        # A later recovery may reuse a caller's legacy summary filename. Keep
        # the original lookup separately under this navigation's unique ID.
        directory=getattr(getattr(self.adapter,'diagnostics',None),'directory',None)
        if directory is not None:
            from pathlib import Path
            from .period_trial import _json
            _json(Path(directory)/('navigation-'+self.report['navigation_id']+'.json'),value)
        self._save_callback(value)

    def _remaining(self,cap=None):
        if getattr(self.adapter,'recovery_enabled',False):
            from .history_reply_probe import require_authenticated
            require_authenticated(self.page)
        left=int((self.deadline-time.monotonic())*1000)
        if left<=0:raise ExperimentError('navigation_deadline')
        if cap is None:cap=self.adapter.contract.timeout_ms if getattr(self.adapter,'recovery_enabled',False) else 1500
        value=min(cap,left)
        if getattr(self.adapter,'recovery_enabled',False):
            from .ui_recovery import limit_ms
            value=limit_ms(value)
        self.page.set_default_timeout(value);return value

    def _event(self,name):
        self.report['actions'].append(name);self.save(self.report)

    def _goto(self,url):
        self._remaining()
        if self.report['transitions']>=(3 if getattr(self.adapter,'recovery_enabled',False) else 4):raise ExperimentError('navigation_transition_limit')
        validate_chat_url(url)
        self.report['transitions']+=1;self._event('goto')
        from playwright.sync_api import Error as BrowserError,TimeoutError as BrowserTimeout
        try:
            response=self.page.goto(url,wait_until='domcontentloaded',timeout=self._remaining(30000 if getattr(self.adapter,'navigation_budget_s',30)>30 else 10000))
            self.report.setdefault('transport',[]).append({'requested_url':url,'final_url':self.page.url,'status':response.status if response is not None else None})
            self.save(self.report)
        except BrowserError as error:
            if self.page.is_closed():raise
            self.report.setdefault('navigation_errors',[]).append({'type':type(error).__name__,'call_log':str(error)})
            self._event('goto_failed')
            return  # Root/UI fallback still has to prove identity; no success claim.
        validate_chat_url(self.page.url)
        try:
            self.page.wait_for_function('s=>!!document.querySelector(s)',
                arg='.scrollListScrollable,input[type="password"],input[type="tel"],'+self.adapter.contract.chat_title,
                timeout=self._remaining(10000 if getattr(self.adapter,'navigation_budget_s',30)>30 else 3000))
        except BrowserTimeout:
            self._event('client_not_observed')  # Permitted fallback, not identity proof.

    def _target_title(self):
        self._remaining();selector=self.adapter.contract.chat_title
        if not selector:raise ExperimentError('chat_title_contract_required')
        nodes=self.page.locator(selector)
        if nodes.count()>1:raise ExperimentError('navigation_header_not_unique')
        return nodes.count()==1 and nodes.is_visible() and nodes.inner_text()==self.adapter.expected_title

    def _history_wait_safe(self):
        """Read-only preparation permits a not-yet-created history, never input."""
        from .history_reply_probe import require_authenticated
        from .reply_ui import EDITOR_JS,DEFAULT_SETTINGS,assert_empty
        require_authenticated(self.page)
        state=self.page.evaluate(EDITOR_JS,DEFAULT_SETTINGS)
        assert_empty(state,configured=bool(state['global_editor_count']))
        if not self._target_title():raise ExperimentError('navigation_target_title_missing')
        if self.page.locator(self.adapter.contract.timeline).count()>1:self.adapter._timeline()

    def _wait_message_history(self):
        from .private_diagnostics import _AUTH_UI_JS
        from .history_reply_probe import require_authenticated
        selector=self.adapter.contract.timeline;started=time.monotonic()
        record={'initial_count':None,'waited':False,'ready':False}
        self.report.setdefault('history_readiness',[]).append(record)
        try:
            record['initial_count']=self.page.locator(selector).count()
            if record['initial_count']==0:
                self._history_wait_safe()
                record['waited']=True
                self.page.wait_for_function('s=>document.querySelectorAll(s).length!==0||('+_AUTH_UI_JS+')()',
                    arg=selector,timeout=self._remaining())
            require_authenticated(self.page)
            self.adapter._timeline() # Same strict guard; two roots never become an allowed state.
            record['ready']=True
        finally:
            original=sys.exception();record['elapsed_s']=time.monotonic()-started
            try:
                record['final_count']=self.page.locator(selector).count()
                self.save(self.report)
            except BaseException as diagnostic_error:
                if original is None:raise
                from .diagnostic_file import observe_failed_open, remember_diagnostic_failure
                directory = getattr(getattr(self.adapter, 'diagnostics', None), 'directory', None)
                observe_failed_open(diagnostic_error, directory)
                remember_diagnostic_failure(original, diagnostic_error)

    def _position_confirmation_card(self, node):
        """One bounded positioning action; callers may charge their shared budget."""
        self._remaining()
        node.scroll_into_view_if_needed(timeout=self._remaining())
        self._remaining()

    def _confirm(self):
        if not self._target_title():raise ExperimentError('navigation_target_title_missing')
        self.adapter.deadline=self.deadline
        # Virtualization can replace nodes after positioning. Reacquire and
        # recheck the original full-visibility guard before any identity copy.
        for attempt in range(3):
            nodes=self.adapter._timeline().locator(self.adapter.contract.message).element_handles()
            selected=None;nearest=None;distance=float('inf')
            try:
                if len(nodes)>getattr(self.adapter,'card_limit',100):raise ExperimentError('navigation_card_limit')
                for node in nodes:
                    self._remaining()
                    geometry=node.evaluate('''(n,selector)=>{
                        const root=n.closest(selector);if(!n.isConnected||!root)return {visible:false,fit:false};
                        const r=n.getBoundingClientRect(),t=root.getBoundingClientRect();
                        const top=Math.max(0,t.top),bottom=Math.min(innerHeight,t.bottom);
                        const positive=r.width>0&&r.height>0;
                        return {visible:positive&&r.top>=top&&r.bottom<=bottom,
                            fit:positive&&r.height<=bottom-top,
                            distance:Math.max(top-r.bottom,r.top-bottom,0)};
                    }''',self.adapter.contract.timeline)
                    if geometry['visible']:
                        selected=node;break
                    if geometry['fit'] and geometry['distance']<distance:
                        nearest=node;distance=geometry['distance']
                if selected is not None:
                    key=self.adapter._copy_key(selected)
                    # Native copy retains its nonce, exact-card and full-chat ID guards.
                    if not self._target_title():raise ExperimentError('navigation_title_changed')
                    self.report.update(confirmed=True,stage='confirmed',fresh_message_id=key.source_message_id)
                    self._event('fresh_full_chat_link_confirmed');return self.report
                if nearest is None or attempt==2:raise ExperimentError('navigation_no_fully_visible_card')
                self.report['confirmation_scrolls']=self.report.get('confirmation_scrolls',0)+1
                self._position_confirmation_card(nearest)
                self._event('position_confirmation_card')
                if not self._target_title():raise ExperimentError('navigation_title_changed')
            finally:
                for node in nodes:node.dispose()

    def _rows(self):
        self._remaining()
        rows=self.page.locator(self.contract.chat_buttons);matches=[]
        if rows.count()>100:raise ExperimentError('navigation_row_limit')
        for i in range(rows.count()):
            self._remaining()
            row=rows.nth(i);titles=row.locator(self.contract.row_title)
            if row.is_visible() and titles.count()==1 and titles.inner_text()==self.adapter.expected_title:
                matches.append(row)
        if len(matches)>1:raise ExperimentError('navigation_ambiguous_title')
        return matches

    def auth_required(self):
        self._remaining();validate_chat_url(self.page.url)
        rows=self.page.locator(self.contract.chat_buttons)
        if any(rows.nth(i).is_visible() for i in range(min(rows.count(),100))):return False
        header=self.page.locator(self.adapter.contract.chat_title)
        if any(header.nth(i).is_visible() for i in range(min(header.count(),2))):return False
        auth=self.page.locator('input[type="password"], input[type="tel"]')
        buttons=self.page.get_by_role('button',name=re.compile(r'^(Войти|Войти по номеру телефона)$'))
        return (any(auth.nth(i).is_visible() for i in range(auth.count()))
                or any(buttons.nth(i).is_visible() for i in range(buttons.count())))

    def open(self,entry_link):
        self._remaining()
        if not self.adapter.expected_title:raise ExperimentError('navigation_title_required')
        if not self.adapter.contract.chat_title:raise ExperimentError('chat_title_contract_required')
        # Validate the supplied guide before any navigation/input.
        message_key(entry_link,self.adapter.contract.link_pattern,self.adapter.scope)
        self._goto(entry_link)
        if self._target_title():return self._confirm()
        # Reload the existing web client route to leave a profile/menu safely.
        self._goto('https://web.max.ru')
        if self._target_title():return self._confirm()
        return self.select_chat()

    def select_chat(self):
        """Select in the already loaded client; no reload or guessed entry URL."""
        self._remaining()
        if not self.adapter.expected_title:raise ExperimentError('navigation_title_required')
        if self._target_title():
            self._event('target_already_open')
            self._wait_message_history()
            self._event('target_history_ready')
            return self._confirm()
        if self.auth_required():
            raise ExperimentError('manual_auth_required')
        rows=self._rows()
        if not rows:
            fields=self.page.locator(self.contract.search)
            visible=[fields.nth(i) for i in range(fields.count()) if fields.nth(i).is_visible()]
            if len(visible)!=1:raise ExperimentError('navigation_search_not_unique_or_unavailable')
            if visible[0].get_attribute('type') not in (None,'text','search'):
                raise ExperimentError('navigation_search_field_unsafe')
            self._event('search_exact_title')
            if getattr(self.adapter,'recovery_enabled',False):
                from .ui_recovery import run_ui
                run_ui(self.adapter,'chat_search',lambda:visible[0].fill(self.adapter.expected_title,timeout=self._remaining()),
                    lambda wait:True if visible[0].input_value()==self.adapter.expected_title else None)
            else:visible[0].fill(self.adapter.expected_title,timeout=self._remaining())
            # A short observation interval is not evidence that all matches exist.
            self.page.wait_for_timeout(min(600,self._remaining()))
            rows=self._rows()
        if not rows:raise ExperimentError('navigation_target_unavailable')
        # Recheck immediately before input; never choose the first similar result.
        rows=self._rows()
        if len(rows)!=1:raise ExperimentError('navigation_target_changed')
        row=rows[0].element_handle()
        try:
            titles=row.query_selector_all(self.contract.row_title)
            try:
                if (not row.evaluate('n=>n.isConnected') or len(titles)!=1
                        or titles[0].inner_text()!=self.adapter.expected_title):
                    raise ExperimentError('navigation_target_changed')
            finally:
                for title in titles:title.dispose()
            self._event('open_unique_exact_title')
            prepare=getattr(self.adapter,'prepare_chat_row',None)
            if prepare is not None:prepare(row)
            if getattr(self.adapter,'recovery_enabled',False):
                from .ui_recovery import run_ui,InputEvidence,UITargetLost
                evidence=InputEvidence(row,self.contract.chat_buttons)
                def action():
                    if not row.evaluate('n=>n.isConnected'):raise UITargetLost('chat_row',1)
                    evidence.begin();evidence.click(row,timeout=self._remaining())
                def probe(wait_ms=0):
                    if wait_ms:
                        try:self.page.locator(self.adapter.contract.chat_title).wait_for(state='visible',timeout=max(1,wait_ms))
                        except Exception as error:
                            from playwright.sync_api import TimeoutError
                            if not isinstance(error,TimeoutError):raise
                    return True if self._target_title() else None
                try:run_ui(self.adapter,'chat_open',action,probe,lambda error:evidence.require_retry_safe())
                finally:evidence.close()
            else:row.click(timeout=self._remaining())
        finally:row.dispose()
        header=self.page.locator(self.adapter.contract.chat_title).filter(
            has_text=re.compile('^'+re.escape(self.adapter.expected_title)+'$'))
        header.wait_for(state='visible',timeout=self._remaining())
        self._event('target_header_visible')
        self._wait_message_history()
        self._event('target_history_ready')
        return self._confirm()

    def go_to_guide(self,link):
        """Optional second guide within the SAME preparation deadline/transition cap."""
        message_key(link,self.adapter.contract.link_pattern,self.adapter.scope)
        self._goto(link)
        return self._confirm()

    def open_message(self,link,text,*,expected_time=None,match_saved_text=True):
        """Resolve under the unchanged UI budget; persist captured proof afterward."""
        from contextlib import nullcontext
        from .ui_recovery import recoverable
        diag=getattr(self.adapter,'diagnostics',None)
        scope=diag.deferred_writes() if hasattr(diag,'deferred_writes') else nullcontext()
        previous=self._defer_saves;self._defer_saves=True;failure=None
        try:
            with scope:
                started=time.monotonic()
                try:return self._open_message(link,text,expected_time=expected_time,match_saved_text=match_saved_text)
                finally:self.report['lookup_action_elapsed_s']=time.monotonic()-started
        except BaseException as error:
            failure=error
            if str(error)=='diagnostic_persistence_unconfirmed':
                self.report.update(confirmed=False,message_confirmed=False,diagnostic_persistence_failed=True)
            raise
        finally:
            self._defer_saves=previous
            if not previous and self._save_pending:
                try:self._save_report(self.report);self._save_pending=False
                except BaseException as error:
                    self.report.update(confirmed=False,message_confirmed=False,diagnostic_persistence_failed=True)
                    from .diagnostic_file import diagnostic_stop, observe_failed_open, remember_diagnostic_failure
                    directory = getattr(diag, 'directory', None)
                    observe_failed_open(error, directory)
                    if failure is not None and not recoverable(failure):
                        remember_diagnostic_failure(failure, error)
                    else:
                        raise diagnostic_stop('navigation_diagnostics_unpersisted', failure, error) from error

    def _open_message(self,link,text,*,expected_time=None,match_saved_text=True):
        """Address one canonical key, never fall back to a latest-chat traversal.

        The observed client route is /c/[chatId]/[messageId]. Its existence or
        the page URL is not identity evidence: the selected DOM card must still
        produce its own fresh full key. Ordinary open() keeps its chat contract.
        """
        from .reply_author import ReplyAuthorResolver
        from .ui_recovery import run_ui,restore_after_error,UIExhausted,UITargetLost
        if type(match_saved_text) is not bool:raise ValueError('lookup_text_filter_boolean_required')
        expected=message_key(link,self.adapter.contract.link_pattern,self.adapter.scope)
        self.report['expected_message_id']=expected.source_message_id
        self.report['message_confirmed']=False
        parts=urlsplit(link)
        if parts.hostname=='max.ru':
            if not re.fullmatch(r'/c/[^/]+/[^/]+',parts.path) or parts.query or parts.fragment:
                raise ExperimentError('navigation_message_route_unsupported')
            link=urlunsplit(('https','web.max.ru',parts.path,'',''))
        self._goto(link)
        header=self.page.locator(self.adapter.contract.chat_title).filter(
            has_text=re.compile('^'+re.escape(self.adapter.expected_title)+'$'))
        header.wait_for(state='visible',timeout=self._remaining())
        if not self._target_title():raise ExperimentError('navigation_target_title_missing')
        self.adapter.deadline=self.deadline
        resolver=ReplyAuthorResolver(self.adapter,save=lambda name,value:self._lookup_evidence(name,value))
        found=None;previous=None;lookup_started=False
        def action():
            nonlocal found,previous,lookup_started
            lookup_started=False
            try:self._wait_message_history()
            except ExperimentError as error:
                if str(error)=='timeline_not_unique_or_not_logged_in' and getattr(error,'history_count',None)==0:
                    from .ui_recovery import UIFieldUnavailable
                    raise UIFieldUnavailable('history_not_ready_before_lookup') from error
                raise
            lookup_started=True
            try:
                options={'match_saved_text':False} if not match_saved_text else {}
                found=resolver.find(expected,text,allow_scroll=False,expected_time=expected_time,**options)
            except UIExhausted as error:
                if not isinstance(error,UITargetLost) and error.operation=='message_lookup':
                    try:previous=self.adapter._timeline().inner_html()
                    except Exception as capture_error:
                        error.add_note('lookup_context_capture_failed: '+type(capture_error).__name__)
                raise
        def probe(wait_ms=0):
            if found is not None:return found
            if wait_ms and previous is not None:
                from playwright.sync_api import TimeoutError
                try:self.page.wait_for_function('v=>document.querySelector(v.selector)?.innerHTML!==v.html',
                    arg={'selector':self.adapter.contract.timeline,'html':previous},timeout=self._remaining(max(1,int(wait_ms))))
                except TimeoutError:pass
            return None
        def restore(error):
            if not lookup_started:
                # The failed attempt only waited/read; no controls input exists
                # to replay or dismiss. Retry preparation within the SAME cap.
                self._history_wait_safe()
            else:
                restore_after_error(self.adapter,error);resolver.safe()
        try:
            run_ui(self.adapter,'message_lookup',action,probe,
                restore,deadline=self.deadline)
            resolver.safe()
            if not match_saved_text:
                if not found.evaluate('n=>n.isConnected'):raise UITargetLost('message_lookup_target_changed',1)
                self.report['current_own_text']=resolver.current_text(found)
            self.report.update(confirmed=True,message_confirmed=True,stage='message_confirmed',fresh_message_id=expected.source_message_id)
            self._event('fresh_exact_message_link_confirmed')
            return self.report
        except BaseException as error:
            self.report.update(stage='message_unconfirmed',error_type=type(error).__name__,error=str(error))
            try:self.save(self.report)
            except BaseException as diagnostic_error:
                from .diagnostic_file import observe_failed_open, remember_diagnostic_failure
                directory = getattr(getattr(self.adapter, 'diagnostics', None), 'directory', None)
                observe_failed_open(diagnostic_error, directory)
                remember_diagnostic_failure(error, diagnostic_error)
            raise
        finally:
            if found is not None:found.dispose()

    def _lookup_evidence(self,name,value):
        # Existing lookup diagnostics contain count/attributes/minimal DOM.
        if name.startswith('lookup-candidate-'):
            self.report.setdefault('candidate_results',[]).append(value)
        else:self.report['lookup']=value;self.report['lookup_stage']=name
        self.save(self.report)

"""Operation-local permission for MAX's observed controls/menu popover only."""
from .reply_ui import EDITOR_JS,DEFAULT_SETTINGS,assert_empty
from .reply_author import ReplyAuthorResolver
from .ui_recovery import UIUnsafe,UITargetLost,copy_recovery_budget

# One synchronous DOM snapshot: no await, DOM mutation or input dispatch.
COPY_EDITOR_JS="""a=>{
 const snapshot=("""+EDITOR_JS+""")(a.settings);
 const visible=n=>{if(!n||!n.isConnected)return false;const r=n.getBoundingClientRect(),s=getComputedStyle(n);return r.width>0&&r.height>0&&s.display!=='none'&&s.visibility!=='hidden';};
 const card=a.card,root=document.querySelector(a.timeline),input=a.input,b=a.binding;
 const pins=[...document.querySelectorAll('[data-e1-copy-target]')].filter(n=>n.getAttribute('data-e1-copy-target')===a.token);
 const scope=!!(card.isConnected&&root?.contains(card)&&pins.length===1&&pins[0]===card);
 let allowed=null,invalid=false;
 const allMenus=[...document.querySelectorAll('[role=menu]')].filter(visible);
 const external=[...document.querySelectorAll('[role=dialog]')].filter(n=>visible(n)&&!n.closest(a.settings.composer));
 if(scope&&external.length){
   const t=input.trigger;
   const native=!!(input.inputStarted&&input.inputCompleted&&t?.isConnected&&card.contains(t)&&a.selector&&t.matches(a.selector));
   const id=native?t.getAttribute('aria-controls'):null;
   const matches=id?[...document.querySelectorAll('[id]')].filter(n=>n.id===id):[];
   const d=matches.length===1?matches[0]:null;
   const menus=d?[...d.querySelectorAll('[role=menu]')].filter(visible):[];
   const valid=native&&t.getAttribute('aria-haspopup')==='dialog'&&t.getAttribute('aria-expanded')==='true'&&
     d&&external.includes(d)&&d.getAttribute('popover')==='manual'&&menus.length===1&&allMenus.length===1&&allMenus[0]===menus[0];
   if(valid){
     if(!b.dialog){b.dialog=d;b.menu=menus[0];b.trigger=t;}
     if(b.dialog===d&&b.menu===menus[0]&&b.trigger===t){allowed=d;}
     else invalid=true;
   }else if(b.dialog&&visible(b.dialog))invalid=true;
 }
 if(b.dialog&&visible(b.dialog)&&allowed!==b.dialog)invalid=true;
 if(allowed)snapshot.foreign_dialogs=external.filter(n=>n!==allowed).length;
 return {state:snapshot,scope,invalid,owned_visible:!!allowed};
}"""

class CopyDialogGuard:
    def __init__(self,adapter,card,token,input_state,selector):
        self.a=adapter;self.card=card;self.token=token;self.input=input_state;self.selector=selector;self.owned=False
        self.recovery=copy_recovery_budget(adapter);self.close_started=False
        self.binding=adapter.page.evaluate_handle('()=>({dialog:null,menu:null,trigger:null})')
    def safe(self):
        ReplyAuthorResolver(self.a).chat()
        result=self.a.page.evaluate(COPY_EDITOR_JS,{'settings':DEFAULT_SETTINGS,'card':self.card,
            'token':self.token,'input':self.input,'selector':self.selector,'binding':self.binding,
            'timeline':self.a.contract.timeline})
        if not result['scope']:raise UITargetLost('copy_link_target',1)
        if result['invalid']:raise UIUnsafe('copy_dialog_ownership_lost')
        assert_empty(result['state'])
        self.owned=result['owned_visible']
        return self.owned
    def item(self,locator):
        return locator.and_(self.a.page.get_by_role('menu').locator('*')) if self.owned else locator
    def reset(self):
        # A new trigger is permitted only after the previous popup is closed.
        if self.safe():raise UIUnsafe('copy_menu_must_close_before_new_input')
        self.binding.evaluate('b=>{b.dialog=null;b.menu=null;b.trigger=null;}')
        self.close_started=False
    def finish(self):
        failure=None
        try:return self._finish()
        except BaseException as error:failure=error;raise
        finally:
            from .copy_evidence import record
            record(self.a,'copy_recovery_result',self.card,selector=self.selector,
                token=self.token,error=failure,recovery={'owned_visible':self.owned,'close_started':self.close_started,
                    'remaining_ms':self.recovery.left*1000,'completed_without_error':failure is None})

    def _finish(self):
        from playwright.sync_api import Error
        # Keep the physical trigger/menu/card binding until recovery is verified.
        # An exhausted attempt slice cannot consume this separate shared pool.
        with self.recovery.use():
            if not self.safe():return
            if self.close_started:raise UIUnsafe('copy_owned_dialog_close_unconfirmed')
            self.a._event('copy_owned_recovery_start',remaining_ms=self.recovery.left*1000)
            try:
                # Keyboard.press has no timeout argument. Check the shared
                # recovery/session time immediately before native input.
                self.a._budget()
                if not self.safe():return
                self.a._budget();self.close_started=True
                self.a.page.keyboard.press('Escape')
                self.a.page.wait_for_function("""b=>{const n=b.dialog;if(!n?.isConnected)return true;
                    const r=n.getBoundingClientRect(),s=getComputedStyle(n);
                    return !r.width||!r.height||s.display==='none'||s.visibility==='hidden';}""",
                    arg=self.binding,timeout=self.a._budget())
            except Error as error:
                # Any native transport error can have an unknown result. A
                # proven closed dialog is accepted; otherwise stop, never replay.
                if self.safe():raise UIUnsafe('copy_owned_dialog_close_unconfirmed') from error
            if self.safe():raise UIUnsafe('copy_owned_dialog_close_unconfirmed')
            self.a._event('copy_owned_recovery_confirmed',empty_editor=True,chat_guard=True)
    def close(self):self.binding.dispose()

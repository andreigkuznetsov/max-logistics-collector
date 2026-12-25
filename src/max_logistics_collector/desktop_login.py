"""Explicit manual authentication, isolated from collection and private captures.

The parent owns the profile gate until every process in its Windows Job exits.
The child cannot start Playwright before admission to that Job.
"""
import ctypes
from ctypes import wintypes as w
import multiprocessing as mp
from pathlib import Path
import time


class LoginError(RuntimeError):
    pass


def login_settings(workspace, *, source=None):
    from .refresh_sources import load_source, MaxSource
    from .network_read.source import NetworkSource
    from .history_probe import workspace_path, load_probe_config
    if source is None:
        source=load_source(workspace)
    if not isinstance(source,(MaxSource,NetworkSource)):raise LoginError('login_source_not_max')
    root=workspace_path(source.root)
    cfg,contract,scope,offset=load_probe_config(root)
    if scope != source.scope:raise LoginError('login_profile_scope_changed')
    if not contract.chat_title:raise LoginError('login_chat_contract_required')
    return root,cfg,contract


def confirm_login(page,cfg,contract):
    # Existing guards/selectors only. No credential capture, navigation, input,
    # message extraction, or weakening of subsequent collection identity checks.
    from .history_reply_probe import require_authenticated
    from .max_browser import validate_chat_url
    validate_chat_url(page.url)
    require_authenticated(page)
    title=page.locator(contract.chat_title).and_(page.locator(':not([data-testid="composer"] *)'))
    from .chat_history_dom import login_timeline
    timeline=page.locator(login_timeline(contract.timeline))
    if (title.count()!=1 or not title.is_visible() or title.inner_text()!=cfg['chat_title']
            or timeline.count()!=1 or not timeline.is_visible()):
        raise LoginError('login_target_chat_unconfirmed')


def _worker(root,cfg,contract,go,finish,cancel,channel):
    if not go.wait(15):return
    from .max_browser import browser_session
    result='login_error'
    try:
        with browser_session(Path(root)/'browser-profile',cfg['chat_url']) as page:
            channel.send('opened')
            while not cancel.is_set():
                if page.is_closed():
                    result='window_closed';break
                if finish.is_set():
                    finish.clear()
                    try:confirm_login(page,cfg,contract)
                    except (LoginError,):
                        channel.send('not_confirmed')
                    except Exception as error:
                        from .history_reply_probe import AuthRequired
                        if not isinstance(error,AuthRequired):raise
                        channel.send('not_confirmed')
                    else:
                        result='confirmed';break
                try:
                    page.wait_for_timeout(100)
                except Exception:
                    if not page.is_closed():
                        raise
                    result='window_closed'
                    break
            else:result='cancelled'
        # Completion is sent only AFTER persistent context / driver cleanup.
        channel.send(result)
    except BaseException:
        # Playwright exceptions can include private URLs and credentials.
        channel.send('login_error')
    finally:channel.close()


def _active(k,handle):
    class Accounting(ctypes.Structure):
        _fields_=[('user',ctypes.c_int64),('kernel',ctypes.c_int64),
            ('period_user',ctypes.c_int64),('period_kernel',ctypes.c_int64),
            ('faults',w.DWORD),('total',w.DWORD),('active',w.DWORD),('terminated',w.DWORD)]
    fn=k.QueryInformationJobObject
    fn.argtypes=[w.HANDLE,ctypes.c_int,ctypes.c_void_p,w.DWORD,ctypes.c_void_p];fn.restype=w.BOOL
    value=Accounting()
    if not fn(handle,1,ctypes.byref(value),ctypes.sizeof(value),None):
        raise ctypes.WinError(ctypes.get_last_error())
    return value.active


class LoginProcess:
    """GUI-thread polling supervisor. Failure to prove cleanup retains the gate."""
    def __init__(self,workspace,*,worker=_worker,clock=time.monotonic,source=None):
        from .access import session_gate
        from .refresh_diagnostic import _job
        self.clock=clock;self.started=clock();self.stopping=None
        self.status='starting';self.result=None;self.done=False;self.admitted=False;self.checking=None
        self.process=None;self.job=None;self.pipe=None;self.gate=None
        root,cfg,contract=(login_settings(workspace,source=source) if source is not None
                           else login_settings(workspace))
        gate=session_gate(profile_dir=root,mode='maintenance',timeout=0)
        gate.__enter__();self.gate=gate
        try:
            self.k,self.job=_job()
            ctx=mp.get_context('spawn')
            self.go=ctx.Event();self.finish=ctx.Event();self.cancel=ctx.Event()
            self.pipe,child=ctx.Pipe(duplex=False)
            self.process=ctx.Process(target=worker,args=(str(root),cfg,contract,self.go,self.finish,self.cancel,child))
            self.process.start();child.close()
            if not self.k.AssignProcessToJobObject(self.job,self.process.sentinel):
                raise ctypes.WinError(ctypes.get_last_error())
            self.admitted=True;self.go.set()
        except BaseException:
            if self.admitted:
                # Even go.set() may fail after signalling. Keep the Job and gate
                # until polling confirms every possible descendant has exited.
                self.result='login_error';self.stopping=self.clock()
                self.cancel.set();return
            # The unadmitted child cannot open a browser. Reap before releasing.
            if self.process is not None and self.process.pid is not None:
                self.process.terminate();self.process.join(5)
                if self.process.is_alive():
                    # Retain self through the caller on this rare OS failure.
                    self.status='cleanup_unconfirmed';self.result='login_error';self.stopping=self.clock();return
            self._release();raise

    def request_finish(self):
        if self.stopping is None and self.checking is None and self.status in ('opened','not_confirmed'):
            self.checking=self.clock();self.status='checking';self.finish.set()

    def request_cancel(self):
        if self.stopping is None:
            self.cancel.set();self.stopping=self.clock();self.result='cancelled'

    def poll(self):
        if self.done:return
        if self.pipe:
            try:
                while self.pipe.poll():
                    code=self.pipe.recv()
                    if code in ('opened','not_confirmed'):self.status=code;self.checking=None
                    elif code in ('confirmed','cancelled','window_closed','login_error'):
                        if self.result is None:self.result=code
                        if self.stopping is None:self.stopping=self.clock()
            except (EOFError,OSError):pass
        now=self.clock()
        if self.stopping is None and (now-self.started>900 or (self.status=='starting' and now-self.started>45) or (self.checking is not None and now-self.checking>30)):
            self.request_cancel();self.result='timeout'
        if self.process is not None and self.process.pid is not None and not self.process.is_alive():
            self.process.join(0)
            if self.result is None:self.result='login_error'
            if self.stopping is None:self.stopping=now
        if self.stopping is not None:
            if now-self.stopping>=5 or not self.process.is_alive():
                if self.job:self.k.TerminateJobObject(self.job,1)
                elif self.process.is_alive():self.process.terminate()
            try:
                empty=_active(self.k,self.job)==0 if self.admitted else not self.process.is_alive()
            except OSError:
                self.status='cleanup_unconfirmed';return
            if empty and not self.process.is_alive():
                self.process.join(0);self._release();self.done=True;self.status=self.result
            elif now-self.stopping>10:self.status='cleanup_unconfirmed'

    def _release(self):
        if self.job:self.k.CloseHandle(self.job);self.job=None
        if self.pipe:self.pipe.close();self.pipe=None
        if self.process is not None and self.process.pid is not None:self.process.close()
        if self.gate:self.gate.__exit__(None,None,None);self.gate=None


TEXT={
 'starting':'Открывается браузер профиля этого хранилища…',
 'opened':'Войдите вручную в открытом браузере и откройте настроенный чат. Затем нажмите «Проверить и завершить вход».',
 'checking':'Проверяются авторизация и видимый заголовок…',
 'not_confirmed':'Не удалось подтвердить вход и совпадение видимого заголовка. Завершите вход, откройте нужный чат и повторите проверку.',
 'confirmed':'Вход подтверждён, видимый заголовок совпадает с настройкой. Браузер закрыт. Сетевой сбор проверит ID чата отдельно.',
 'cancelled':'Вход отменён. Браузер закрыт.',
 'window_closed':'Окно браузера закрыто. Вход не подтверждён; при необходимости повторите вход.',
 'login_error':'Не удалось завершить вход. Браузер закрыт. Проверьте доступность MAX и установленного браузера.',
 'timeout':'Истекло время входа. Браузер закрыт. Можно повторить вход.',
 'cleanup_unconfirmed':'Закрытие процессов входа не подтверждено. Сбор остаётся заблокирован. Ожидается завершение процессов.',
}


def login_dialog(parent,workspace,*,factory=LoginProcess,source=None):
    from PySide6.QtCore import QTimer,Qt
    from PySide6.QtWidgets import QDialog,QVBoxLayout,QLabel,QPushButton
    class Dialog(QDialog):
        def reject(self):
            if getattr(self,'job',None) is not None and not self.job.done:self.job.request_cancel()
            else:super().reject()
        def closeEvent(self,event):
            if getattr(self,'job',None) is not None and not self.job.done:
                self.job.request_cancel();event.ignore()
            else:super().closeEvent(event)
    d=Dialog(parent);d.setObjectName('maxLogin');d.setWindowTitle('Войти в MAX');d.resize(580,230)
    layout=QVBoxLayout(d);status=QLabel();status.setObjectName('loginStatus');status.setTextFormat(Qt.TextFormat.PlainText)
    status.setWordWrap(True);layout.addWidget(status)
    finish=QPushButton('Проверить и завершить вход');finish.setObjectName('finishMaxLogin');layout.addWidget(finish)
    cancel=QPushButton('Отменить вход');cancel.setObjectName('cancelMaxLogin');layout.addWidget(cancel)
    try:d.job=factory(workspace,source=source) if source is not None else factory(workspace)
    except Exception:
        status.setText('Не удалось открыть вход: профиль занят или его настройки недоступны. Сбор не запускался.')
        finish.setEnabled(False);cancel.setText('Закрыть');cancel.clicked.connect(d.reject);return d
    finish.clicked.connect(d.job.request_finish);cancel.clicked.connect(d.reject)
    timer=QTimer(d);timer.setInterval(100)
    def render():
        d.job.poll();status.setText(TEXT.get(d.job.status,TEXT['login_error']))
        finish.setEnabled(not d.job.done and d.job.stopping is None and d.job.status in ('opened','not_confirmed'))
        if d.job.done:timer.stop();cancel.setText('Закрыть')
    timer.timeout.connect(render);render();timer.start()
    return d

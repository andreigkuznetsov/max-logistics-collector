"""Local probe only: capture now, persist after the bounded copy operation."""
import io
import time
from contextlib import contextmanager
from max_logistics_collector.private_diagnostics import PrivateDiagnostics


class _Capture(io.StringIO):
    def __init__(self, owner, name):
        super().__init__(); self.owner=owner; self.name=name

    def __exit__(self, kind, value, trace):
        if kind is None:
            self.owner.pending.append((self.name, self.getvalue()))
        self.close()


class _MemoryFile:
    def __init__(self, owner, name):
        self.owner=owner; self.name=name

    def open(self, mode, encoding):
        if mode!='x' or encoding!='utf-8':
            raise RuntimeError('unexpected_diagnostic_write')
        return _Capture(self.owner,self.name)


class _MemoryDirectory:
    def __init__(self, owner): self.owner=owner
    def __truediv__(self, name): return _MemoryFile(self.owner,name)


class ReplyDiagnostics(PrivateDiagnostics):
    def __init__(self,directory):
        super().__init__(directory)
        self.pending=[]; self.events=[]; self._copy_active=False; self._defer_depth=0

    @property
    def copy_active(self):return self._copy_active or self._defer_depth>0

    @copy_active.setter
    def copy_active(self,value):self._copy_active=value

    @contextmanager
    def deferred_writes(self):
        """Capture now; persist after the entire bounded lookup, before return."""
        self._defer_depth+=1;failure=None
        try:yield
        except BaseException as error:failure=error;raise
        finally:
            self._defer_depth-=1
            if self._defer_depth==0:
                try:self.flush()
                except BaseException as error:
                    from .ui_recovery import recoverable
                    from .diagnostic_file import diagnostic_stop, remember_diagnostic_failure
                    if failure is not None and not recoverable(failure):
                        remember_diagnostic_failure(failure, error)
                    else:
                        raise diagnostic_stop('diagnostic_persistence_unconfirmed', failure, error) from error

    def event(self, stage, **details):
        if self.copy_active:
            self.events.append({'monotonic':time.monotonic(),'stage':stage,**details})
        else:
            super().event(stage,**details)

    def copy_state(self,*args,**kwargs):
        if not self.copy_active:
            return super().copy_state(*args,**kwargs)
        actual=self.directory
        try:
            self.directory=_MemoryDirectory(self)
            return super().copy_state(*args,**kwargs)
        finally:
            self.directory=actual

    def copy_input_state(self,*args,**kwargs):
        if not self.copy_active:return super().copy_input_state(*args,**kwargs)
        actual=self.directory
        try:
            self.directory=_MemoryDirectory(self)
            return super().copy_input_state(*args,**kwargs)
        finally:self.directory=actual

    def flush(self):
        import json
        from .diagnostic_file import diagnostic_output
        if self._defer_depth:return
        # Fail visibly on persistence errors. Never repeat a browser input.
        while self.pending:
            name,value=self.pending[0]
            with diagnostic_output(self.directory/name, 'x') as stream:
                stream.write(value)
            self.pending.pop(0)
        if self.events:
            with diagnostic_output(self.directory/'events.jsonl', 'a') as stream:
                for value in self.events: stream.write(json.dumps(value)+'\n')
            self.events.clear()

    def failure(self,*args,**kwargs):
        # BrowserAdapter calls this after an input failure, before browser close.
        self.copy_active=False
        self.flush()
        return super().failure(*args,**kwargs)


class BufferedCopyMixin:
    def _copy_key(self,node):
        diag=self.diagnostics
        from .diagnostic_file import remember_diagnostic_failure
        diag.copy_active=True
        primary=None
        try:
            return super()._copy_key(node)
        except BaseException as error:
            primary=error
            raise
        finally:
            diag.copy_active=False
            try:
                diag.flush()
            except Exception as diagnostic_error:
                if primary is None:
                    raise
                remember_diagnostic_failure(primary, diagnostic_error)

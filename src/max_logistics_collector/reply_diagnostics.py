"""Local probe only: capture now, persist after the bounded copy operation."""
import io
import time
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
        self.pending=[]; self.events=[]; self.copy_active=False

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
        # Fail visibly on persistence errors. Never repeat a browser input.
        while self.pending:
            name,value=self.pending[0]
            with (self.directory/name).open('x',encoding='utf-8') as stream:
                stream.write(value)
            self.pending.pop(0)
        if self.events:
            with (self.directory/'events.jsonl').open('a',encoding='utf-8') as stream:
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
        diag.copy_active=True
        try:
            return super()._copy_key(node)
        finally:
            diag.copy_active=False
            diag.flush()

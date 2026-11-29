"""Explicit sources: synthetic demo never falls back to the live MAX adapter."""
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime
import json
from pathlib import Path
import time

from .message_refresh import Batch, RefreshCancelled
from .storage import RunScope, MessageKey, MessageObservation, TextReading, AuthorReading, MessageTimeReading
from .storage.models import _utc
from .refresh_state import ZONE


def load_source(workspace, *, program_runtime=None):
    path = Path(workspace) / 'refresh-source.json'
    if not path.is_file() or path.is_symlink() or path.is_junction():
        raise ValueError('Источник обновления не настроен. Выгрузка сохранённых данных доступна без MAX.')
    value = json.loads(path.read_text(encoding='utf8'))
    if value.get('format') not in (1,2) or not isinstance(value.get('chat_id'), str) or not value['chat_id'].strip():
        raise ValueError('Некорректная настройка источника обновления.')
    if value.get('kind') == 'synthetic':
        return SyntheticSource(value)
    if value.get('kind') == 'max_network' and value['format']==1:
        from .network_read.source import NetworkSource
        if program_runtime is not None:
            value=dict(value,runtime=str(program_runtime))
        return NetworkSource(Path(workspace),value)
    if value.get('kind') == 'max' and value['format']==1:
        return MaxSource(value)
    raise ValueError('Неизвестный источник. Автоматическое переключение на MAX запрещено.')


class SyntheticSource:
    source_mode = 'synthetic'
    label = 'Синтетический источник - MAX не запускается'
    def __init__(self, config):
        self.config = deepcopy(config)
        self.scope = RunScope('max', 'max_link', config['chat_id'])
        self.coverage=None
        if config.get('format')==2:
            bounds=config['coverage'];left,right=_utc(bounds['from']),_utc(bounds['to'])
            if (left>=right or type(config.get('complete')) is not bool or
                    not isinstance(config.get('snapshot_id'),str) or not config['snapshot_id'].strip() or
                    type(config.get('expected_messages')) is not int or config['expected_messages']!=len(config['messages'])):
                raise ValueError('invalid_synthetic_snapshot')
            self.coverage=(left,right)
        elif config.get('format')!=1:raise ValueError('invalid_synthetic_format')
        ids=set()
        for value in self.config['messages']:
            if not isinstance(value['id'],str) or not value['id'].strip() or value['id'] in ids:raise ValueError('duplicate_synthetic_message')
            ids.add(value['id']);instant=_utc(value['created_at'])
            if self.coverage and not self.coverage[0]<=instant<self.coverage[1]:raise ValueError('synthetic_message_outside_snapshot')
            self.observation(value,datetime.now(UTC)) # Validate all records before any reading/writing.

    def observation(self,value,observed_at):
        instant=_utc(value['created_at'])
        return MessageObservation(MessageKey('max','max_link',self.scope.chat_id,value['id']),observed_at,
            TextReading(value.get('text_state','complete'),value.get('text')),
            AuthorReading(value['author'],'message_header') if value.get('author') else None,
            MessageTimeReading('Синтетическое время',instant.astimezone(ZONE).strftime('%Y-%m-%dT%H:%M' if value.get('precision','minute')=='minute' else '%Y-%m-%dT%H:%M:%S'),value.get('precision','minute'),'+03:00'))

    @contextmanager
    def open(self, period, cancel, progress):
        def batches():
            selected = []
            for value in self.config.get('messages', ()):
                if cancel.is_set():
                    raise RefreshCancelled()
                instant = _utc(value['created_at'])
                if not period.requested_from <= instant < period.requested_to:
                    continue
                selected.append(self.observation(value,datetime.now(UTC)))
            yield Batch(tuple(selected))
            # Evidence is emitted only after the entire independent snapshot was
            # enumerated. Legacy delta lists have no authority to prove absence.
            if cancel.is_set():raise RefreshCancelled()
            readable=all(o.text.state=='complete' and o.availability.state=='present' for o in selected)
            if self.coverage and self.config['complete'] and not readable:return
            if self.coverage and self.config['complete'] and readable:
                left=max(period.requested_from,self.coverage[0]);right=min(period.requested_to,self.coverage[1])
                yield Batch(checked=((left,right),) if left<right else ())
            else:
                yield Batch(errors=('Синтетический источник не подтвердил завершённое чтение полного снимка чата.',))
        yield batches()


def make_max_adapter(page,contract,scope,period,offset,*,cancel,**kwargs):
    from .reply_session import SafeReplyAdapter
    from .own_text_check import own_reading
    from .reply_author import ReplyAuthorResolver
    class RefreshAdapter(SafeReplyAdapter):
        def __init__(self,*args,**options):
            from .author_resolution import GroupAuthorContract
            options.setdefault('author_contract',GroupAuthorContract(
                group_sequence='.scrollListContent',group_item='.item',group_card='.messageWrapper',
                group_first='.messageWrapper--first',group_last='.messageWrapper--last'))
            super().__init__(*args,**options)
        def _budget(self):
            if cancel.is_set():raise RefreshCancelled()
            return super()._budget()
        def _fields(self,node,*,day=None,day_raw=None):
            # Reuse observed direct-own-slot evidence, including captions; quoted/technical branches are never own text.
            from .ui_recovery import UIFieldUnavailable
            try:text,_=own_reading(node,allow_opaque_attachment=getattr(self,'period_evidence',False))
            except UIFieldUnavailable as error:
                if self.diagnostics is not None:
                    try:
                        # Reuse the bounded private fragment helper. No parser
                        # relaxation without the actual unsupported structure.
                        selector='.bubble > .bubbleContent > .meta' if str(error)=='unsupported_meta_structure' else '.bubble > .bubbleContent'
                        from .diagnostic_trace import failure_scope
                        with failure_scope(self.diagnostics,error):
                            self.diagnostics.clock_failure(stage='own_structure',selector=selector,raw=None,count=None,
                                context={'day':None if day is None else day.isoformat()},rule=str(error),node=node)
                    except BaseException as diagnostic:error.add_note('own_structure_capture_failed: '+type(diagnostic).__name__)
                raise
            author=ReplyAuthorResolver(self).own_header(node)
            return TextReading('complete',text),author,self._clock_text(node,day,day_raw)
    return RefreshAdapter(page,contract,scope,period,offset,**kwargs)


class MaxSource:
    source_mode = 'max'
    label = 'MAX - проверяется доступная через интерфейс история'
    coverage_basis = 'available_ui_history'
    def __init__(self, config):
        self.scope = RunScope('max', 'max_link', config['chat_id'])
        raw = config.get('browser_workspace')
        if not isinstance(raw, str) or not Path(raw).is_absolute():
            raise ValueError('Нужен явно выбранный существующий профиль MAX.')
        self.root = Path(raw)
        # Legacy diagnostic_period is not an authority for a user's request.
        # The GUI-selected period is the sole input to open()/the worker.

    @contextmanager
    def open(self, period, cancel, progress):
        from .refresh_process import supervised_open
        with supervised_open(self,period,cancel,progress) as batches:
            yield batches

    @contextmanager
    def open_in_process(self, period, cancel, progress):
        """Legacy inline reader test seam; ordinary GUI always uses open()."""
        # All imports/startup are lazy. No browser is opened by UI creation or Excel.
        from .history_probe import workspace_path, load_probe_config
        from .max_browser import browser_session
        from .access import session_gate
        from .reply_diagnostics import ReplyDiagnostics
        from .refresh_diagnostic import Budget,Limits,wait_for_history,select_chat,read_existing,bounded_adapter
        from .private_files import private_directory
        from uuid import uuid4
        root = workspace_path(self.root)
        config, contract, scope, offset = load_probe_config(root)
        if scope != self.scope or offset.utcoffset(None) != ZONE.utcoffset(None):
            raise ValueError('refresh_profile_scope_or_zone_changed')
        directory = root / 'reports' / ('refresh-' + str(uuid4()))
        private_directory(directory, exclusive=True)
        diagnostics = ReplyDiagnostics(directory)
        limits=Limits();deadline=time.monotonic()+limits.seconds;budget=Budget(limits,deadline,cancel)
        contract=replace(contract,timeout_ms=limits.operation_ms,max_scrolls=limits.scrolls)
        with session_gate(profile_dir=root, mode='maintenance', timeout=0):
            if cancel.is_set():
                raise RefreshCancelled()
            with browser_session(root / 'browser-profile', config['chat_url'], deadline=deadline) as page:
                wait_for_history(page,contract,budget,diagnostics,config['chat_title'],allow_chat_list=True)
                adapter=bounded_adapter(page,contract,scope,period,offset,budget=budget,diagnostics=diagnostics,title=config['chat_title'])
                try:
                    select_chat(adapter,budget,diagnostics)
                    adapter.preflight()
                    yield read_existing(adapter,budget,record=lambda value:diagnostics.event('existing_reader',detail=value))
                except BaseException as error:
                    diagnostics.failure('message_refresh', error, page)
                    raise

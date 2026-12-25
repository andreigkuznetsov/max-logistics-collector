import hashlib
import json
import os
from collections import Counter
from contextlib import contextmanager

from datetime import datetime,UTC
from pathlib import Path

from uuid import uuid4

from max_logistics_collector.message_refresh import Batch, RefreshCancelled, UPPER_BOUNDARY_UNCONFIRMED
from max_logistics_collector.storage import (AuthorReading, MessageKey, MessageObservation, MessageTimeReading,
                                            RequestedPeriod, RunScope, TextReading)
from ..saved_flights import forwarded_caption
from .presentation import show_result
from .observer import BEGIN,END,ZONE,START_MS,END_MS,token,record_identity,ORIGIN_REFUSALS
PERIOD=RequestedPeriod(BEGIN,END)
CAPTION=f"{BEGIN:%d.%m.%Y %H:%M}–{END:%d.%m.%Y %H:%M} МСК, конец исключён"

def network_failure(reason, primary, cleanup):
    from ..diagnostic_file import remember_diagnostic_failure
    error=RuntimeError(reason)
    if primary is not None:
        error.diagnostic_primary=primary
    for issue in cleanup:
        remember_diagnostic_failure(error,issue)
    return error


def _time_agrees(current, stamp):
    value=current.message_time_value
    if value is None:
        return True
    shared=min(len(value),len(stamp))
    return current.message_time_zone in (None,'+03:00') and value[:shared]==stamp[:shared]


def _current_metadata(previous, current):
    if not previous or current is None or current.text is None or current.message_time_value is None:
        return None
    prior_time=datetime.fromtimestamp(previous['time_ms']//1000,ZONE).strftime('%Y-%m-%dT%H:%M:%S')
    prior_digest=hashlib.sha256(current.text.encode('utf-8')).hexdigest()
    if previous['text_sha256']==prior_digest and _time_agrees(current,prior_time):
        return previous
    return None


class PassiveSource:
    label='Экспериментальный сетевой источник · отдельное хранилище'
    limited_history=True
    result_view=staticmethod(show_result)
    coverage_basis=None

    def __init__(self,workspace,chat_id,collector,*,fixture=False,selectable=False):
        self.workspace=workspace
        self.scope=RunScope('max','max_link',chat_id)
        self.collect=collector
        self.fixture=fixture
        self.selectable=selectable

    @contextmanager
    def open(self,period,cancel,progress):
        if not self.selectable and period!=PERIOD:
            raise ValueError('fixed_experiment_period_required')
        yield self.batches(period,cancel,progress)

    @contextmanager
    def open_with_history(self, period, cancel, progress, get_message, *, storage_identity=None, outcome=None):
        if not self.selectable and period != PERIOD:
            raise ValueError('fixed_experiment_period_required')
        yield self.batches(period, cancel, progress, get_message=get_message,
                           storage_identity=storage_identity, outcome=outcome)

    def batches(self,period,cancel,progress,*,get_message=None,storage_identity=None,outcome=None):
        self.details=None
        path=self.workspace/'passive-network-private.json'
        database = None
        saved = {}
        if storage_identity is not None:
            active = storage_identity['active']
            database = {
                'storage_id': storage_identity['storage_id'],
                'volume_serial': active['volume_serial'],
                'file_id': active['file_id'],
            }
            if path.exists():
                metadata = json.loads(path.read_bytes())
                if isinstance(metadata, dict) and metadata.get('database') == database:
                    saved = metadata['messages']
        if outcome is None:
            outcome = self.collect(period,cancel,progress) if self.selectable else self.collect(cancel,progress)
        pages,fault,steps,*failures=outcome
        issues = failures[0] if failures else ()
        primary = getattr(issues,'primary',None)
        secondary = getattr(issues,'cleanup',issues)
        if fault in ORIGIN_REFUSALS:
            raise network_failure(fault, primary, secondary)
        lower=period.requested_from.timestamp()*1000
        upper=period.requested_to.timestamp()*1000
        self.details={**(failures[1] if len(failures)>1 else {}), 'pages':len(pages), 'scrolls':steps}
        if cancel.is_set():
            raise RefreshCancelled()
        seen={}
        disagreements=set(getattr(issues,'quarantined_ids',()))
        for page in pages:
            for m in page:
                old=seen.setdefault(m.mid,m)
                if record_identity(old)!=record_identity(m):
                    disagreements.add(m.mid)
        in_range = {m.mid for page in pages for m in page if lower <= m.stamp < upper}
        count=Counter()
        for mid,m in seen.items():
            if mid not in in_range:
                continue
            if cancel.is_set():
                raise RefreshCancelled()
            key=token(mid)
            message_key=MessageKey('max','max_link',self.scope.chat_id,key)
            digest=hashlib.sha256(m.text.encode('utf-8')).hexdigest()
            stamp=datetime.fromtimestamp(m.stamp//1000,ZONE).strftime('%Y-%m-%dT%H:%M:%S')
            previous=saved.get(key)
            durable_conflict=False
            sender_unverified=False
            if get_message is not None and not self.fixture:
                record=get_message(message_key)
                current=record.current_version if record else None
                previous=_current_metadata(previous,current)
                if current is not None:
                    sender_unverified=previous is None
                    previous_caption=forwarded_caption(current)
                    durable_conflict=(
                        current.availability=='deleted_confirmed'
                        or current.text is not None and current.text!=m.text
                        or (previous_caption is not None and m.forwarded_text is not None
                            and previous_caption != m.forwarded_text)
                        or not _time_agrees(current,stamp))
            if mid in disagreements or durable_conflict or (previous and not self.fixture and
                    (previous['text_sha256'],previous['sender'],previous['time_ms'])!=(digest,m.sender,m.stamp)):
                count['quarantined']+=1
                continue
            author=AuthorReading(m.name,'profile') if m.name and m.name_source and not sender_unverified else None
            obs=MessageObservation(message_key,datetime.now(UTC),
                     TextReading('complete',m.text),author,MessageTimeReading(stamp[:16],stamp[:16],'minute','+03:00'),
                     forwarded_text=m.forwarded_text)
            # Resume after observe returns so an unsuccessful Store write
            # cannot establish a baseline for conflict detection.
            yield Batch((obs,))
            count['stored']+=1
            if m.independent=='0934_independent_identity_unconfirmed':
                count['unverified_0934']+=1
            if sender_unverified:
                # Matching text and time do not prove which sender wrote an
                # existing row if its separate network witness is missing.
                count['sender_unverified']+=1
                continue
            if database is None:
                continue
            meta={'sender':m.sender,'time_ms':m.stamp,'relation':m.link,'preview_id':m.preview_id,
                  'attachment_types':m.attachment_types,'text_sha256':digest,'independent':m.independent}
            # Record contact evidence, separate from the name selected by the Store.
            # A later conflicting name must not be credited as the origin of an older name.
            evidence=dict(previous.get('author_evidence',{})) if previous else {}
            if author:
                evidence.setdefault(hashlib.sha256(m.name.encode('utf8')).hexdigest(),m.name_source)
            if evidence:
                meta['author_evidence']=evidence
            saved[key]=meta
            tmp=path.with_name('passive-network-'+uuid4().hex+'.tmp')
            try:
                with tmp.open('x',encoding='utf-8') as stream:
                    json.dump({'database': database, 'messages': saved}, stream, ensure_ascii=False)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(tmp,path)
            except OSError as failure:
                if fault:
                    raise network_failure(fault,primary,(*secondary[:1],failure)) from failure
                raise network_failure('network_metadata_save_failed',failure,secondary) from failure
        self.details.update(keys=len(seen),stored=count['stored'],quarantined=count['quarantined'],
                            unverified_0934=count['unverified_0934'],sender_unverified=count['sender_unverified'])
        progress({'stage':f'Обработка сетевых порций · порций {len(pages)} · прокруток {steps}'})
        if (fault == UPPER_BOUNDARY_UNCONFIRMED and count['stored'] and not count['quarantined']
                and not disagreements and primary is None and not secondary and pages[-1][0].stamp < lower):
            yield Batch(incomplete_reason=UPPER_BOUNDARY_UNCONFIRMED)
            return
        if fault or count['quarantined']:
            raise network_failure(fault or 'network_version_conflict',primary,secondary)
        # This source never issues checked, including on a normal stop.


class NetworkSource(PassiveSource):
    """The regular refresh workflow over a confirmed existing MAX profile."""
    source_mode = 'max_network'
    label = "MAX \u00b7 \u0441\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u044f \u0432\u044b\u0431\u0440\u0430\u043d\u043d\u043e\u0433\u043e \u043f\u0435\u0440\u0438\u043e\u0434\u0430"

    def __init__(self, workspace, config):
        from ..history_probe import workspace_path, load_probe_config
        from .observer import watch
        from ..access import session_gate
        from ..private_files import check_private
        from .help_content import network_help

        raw = config.get('browser_workspace')
        runtime = config.get('runtime')
        if not isinstance(raw, str) or not Path(raw).is_absolute():
            raise ValueError('network_profile_required')
        if not isinstance(runtime, str) or not Path(runtime).is_absolute():
            raise ValueError('network_runtime_required')
        self.root = workspace_path(Path(raw))
        self.runtime = Path(runtime).resolve(strict=True)
        self.help_transform = network_help

        def collect(period, cancel, progress):
            with session_gate(mode='maintenance', profile_dir=self.root, timeout=0):
                cfg, _, scope, offset = load_probe_config(self.root)
                if scope != self.scope or offset.utcoffset(None) != ZONE.utcoffset(None):
                    raise ValueError('network_profile_scope_or_zone_changed')
                profile = self.root / 'browser-profile'
                if profile.is_symlink() or profile.is_junction() or profile.resolve(strict=True)!=profile.absolute():
                    raise ValueError('network_profile_path_refused')
                check_private(profile)
                return watch(self.runtime, profile, scope.chat_id, cfg['chat_title'], cancel, progress,
                             period=period, url=cfg['chat_url'])

        super().__init__(workspace, config['chat_id'], collect, selectable=True)

    def prepare_with_history(self, period, cancel, progress, get_message, *, storage_identity):
        self.details = None
        outcome = self.collect(period, cancel, progress)
        if outcome[1] in (ORIGIN_REFUSALS | {'network_chat_not_confirmed', 'network_response_chat_mismatch'}):
            issues = outcome[3] if len(outcome) > 3 else ()
            raise network_failure(outcome[1], getattr(issues, 'primary', None), getattr(issues, 'cleanup', issues))
        return self.open_with_history(period, cancel, progress, get_message,
                                      storage_identity=storage_identity, outcome=outcome)

"""Spawn-safe fault targets. No browser/network/profile or user data."""
import time
from pathlib import Path
from max_logistics_collector.message_refresh import Batch
from max_logistics_collector.storage import MessageKey,MessageObservation,TextReading,MessageTimeReading


def selected_period_echo(settings,period,cancel,deadline,trace,checkpoint):
    """Check the real spawned worker argument, without browser or database IO."""
    assert [period.requested_from.isoformat(),period.requested_to.isoformat()]==settings['_expected_period']
    yield Batch(checked=((period.requested_from,period.requested_to),))

def scenario(settings,period,cancel,deadline,trace,checkpoint):
    attempt=int(Path(settings['directory']).name.rsplit('-',1)[1])
    mode=settings['_fault_mode']
    if mode=='quote_unavailable':
        from max_logistics_collector.ui_recovery import UIExhausted,UIFieldUnavailable
        raise UIExhausted('read_card',3,UIFieldUnavailable('unsupported_quote_structure'))
    if mode=='auth':raise ValueError('manual_auth_required')
    if mode=='auth_close':
        trace.emit('point','state','authorization_required',state=dict(auth_detected=True))
        with trace.span('call','BrowserContext.close'):
            while True:time.sleep(.02)
    if mode=='heartbeat':
        while True:
            with trace.span('call','Page.evaluate'):time.sleep(.02)
            trace.heartbeat(dict(iteration=1))
            trace.emit('point','progress','history_traversal',state=dict(traversal_count=1))
    if mode=='limit_capture_hang':
        trace.emit('point','outcome','copy_limit',state=dict(auth_detected=False,retryable=False))
        with trace.span('diagnostic','failure',max_s=.2):
            with trace.span('call','Page.evaluate'):
                while True:time.sleep(.02)
    if mode == 'support_startup_failure':
        try:
            with trace.span('phase','browser_launch'):
                raise RuntimeError('PRIVATE_MESSAGE token=SECRET')
        finally:
            with trace.span('phase','driver_stop'):
                pass
    if mode == 'support_primary_and_cleanup':
        from max_logistics_collector.support_details import exception_record
        try:
            with trace.span('phase','period_reading'):
                try:
                    raise ValueError('PRIVATE_MESSAGE token=SECRET')
                except ValueError as error:
                    with trace.span('diagnostic','failure_capture'):
                        trace.emit('point','outcome','ValueError',state=dict(auth_detected=False,retryable=False),
                                   exception=exception_record(error))
                    raise
        finally:
            with trace.span('phase','driver_stop'):
                raise RuntimeError('SECONDARY_SECRET')
    if mode == 'support_native_input_unconfirmed':
        from max_logistics_collector.ui_recovery import UIUnsafe
        with trace.span('phase','author_enrichment'):
            raise UIUnsafe('copy_native_input_state_unconfirmed')
    if mode == 'support_author_failure':
        with trace.span('phase','period_reading'):
            with trace.span('phase','author_enrichment'):
                raise ValueError('PRIVATE_MESSAGE token=SECRET')
    if mode == 'support_close_hang':
        with trace.span('phase','period_reading'):
            pass
        with trace.span('phase','browser_close'):
            with trace.span('call','Page.close'):
                while True:time.sleep(.02)
    if mode == 'support_auth_capture':
        with trace.span('phase','readiness_wait'):
            try:
                raise ValueError('manual_auth_required')
            except ValueError as error:
                with trace.exception_scope('source_failure', {'error': error}):
                    pass
    if mode == 'support_crash':
        import os
        with trace.span('phase','period_reading'):
            os._exit(17)
    if mode == 'support_exception_capture':
        with trace.span('phase','period_reading'):
            try:
                raise RuntimeError('PRIVATE_MESSAGE token=SECRET')
            except RuntimeError as error:
                with trace.exception_scope('source_failure', {'error': error}):
                    with trace.span('call','Page.evaluate'):
                        while True:time.sleep(.02)
    if mode=='before' or mode=='cancel':
        (Path(settings['directory']).parent/'fake-started').write_text('ready')
        with trace.span('phase','period_reading'):
            with trace.span('call','Page.evaluate'):
                while True:time.sleep(.02)
    observation=MessageObservation(MessageKey('max','max_link',settings['chat_id'],'FAULT-A'),
        '2026-11-16T00:00Z',TextReading('complete','1311gojmoi1 Synthetic only'),
        message_time=MessageTimeReading('10:02','2026-11-13T10:02','minute','+03:00'))
    point=dict(position=dict(key='FAULT-A',instant='2026-11-13T07:02:00+00:00'),
               proof=dict(chain=[],times={},days=[],generation=0,end_at=None))
    if mode=='progress':point['proof']['generation']=min(attempt,2)
    if attempt>1:assert checkpoint and checkpoint['position']['key']=='FAULT-A'
    yield Batch((observation,),checkpoint=point)
    if mode=='quote_after_observation':
        from max_logistics_collector.ui_recovery import UIExhausted,UIFieldUnavailable
        raise UIExhausted('read_card',3,UIFieldUnavailable('unsupported_quote_structure'))
    if mode=='after' and attempt==1 or mode=='progress':
        with trace.span('call','Page.evaluate'):
            while True:time.sleep(.02)
    yield Batch(checked=((period.requested_from,period.requested_to),))


def actual_browser_fault(settings,period,cancel,deadline,trace,checkpoint):
    """Actual parser/own-slot/native-copy failures, before the outer outcome."""
    from unittest.mock import patch
    from max_logistics_collector import refresh_diagnostic,history_reply_probe
    from max_logistics_collector.refresh_process import _browser_batches
    original=refresh_diagnostic.bounded_adapter
    mode=settings['_actual_case']
    def adapter(*args,**kwargs):
        a=original(*args,**kwargs);b=kwargs['budget']
        def hang(*args,**kwargs):
            # Deliberately raw sink: no observed_diagnostics wrapper/span.
            # The source error must already be visible and bounded at entry.
            while True:time.sleep(.02)
        if mode in ('clock','clock_count','structure'):a.diagnostics.clock_failure=hang
        else:
            a.diagnostics.failure=hang
            if mode=='copy_limit':
                reserve=b.reserve
                def cap(kind):
                    if kind=='copy':b.copies=b.limits.copies
                    return reserve(kind)
                b.reserve=cap
            elif mode=='auth':
                copy=a._copy_key
                def guarded(node):
                    def auth(page):raise history_reply_probe.AuthRequired('manual_auth_required_no_capture')
                    with patch.object(history_reply_probe,'require_authenticated',auth):return copy(node)
                a._copy_key=guarded
        return a
    with patch.object(refresh_diagnostic,'bounded_adapter',adapter):
        yield from _browser_batches(settings,period,cancel,deadline,trace,checkpoint)


def combined_diagnostic_failure(settings, period, stop, deadline, trace, checkpoint):
    from pathlib import Path
    from max_logistics_collector.private_files import private_directory
    from max_logistics_collector.diagnostic_trace import observed_diagnostics
    from max_logistics_collector.reply_diagnostics import BufferedCopyMixin

    with trace.span('phase', 'chat_selection'):
        directory = Path(settings['directory'])
        private_directory(directory, exclusive=True)
        diagnostics = observed_diagnostics(directory, trace)
        diagnostics.pending.append(('copy-state-test.json','PRIVATE_MESSAGE_fixture'))
        diagnostics.directory /= 'missing-parent-CANARY'

        class Source:
            def _copy_key(self, node):
                raise TimeoutError('PRIVATE_MESSAGE_fixture')
        class Adapter(BufferedCopyMixin, Source):
            pass

        adapter = Adapter()
        adapter.diagnostics = diagnostics
        adapter._copy_key(None)
        yield

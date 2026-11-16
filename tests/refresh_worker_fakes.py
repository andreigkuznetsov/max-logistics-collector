"""Spawn-safe fault targets. No browser/network/profile or user data."""
import time
from pathlib import Path
from max_logistics_collector.message_refresh import Batch
from max_logistics_collector.storage import MessageKey,MessageObservation,TextReading,MessageTimeReading

def scenario(settings,period,cancel,deadline,trace,checkpoint):
    attempt=int(Path(settings['directory']).name.rsplit('-',1)[1])
    mode=settings['_fault_mode']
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
    if mode=='before' or mode=='cancel':
        (Path(settings['directory']).parent/'fake-started').write_text('ready')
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
    if mode=='after' and attempt==1 or mode=='progress':
        with trace.span('call','Page.evaluate'):
            while True:time.sleep(.02)
    yield Batch(checked=((period.requested_from,period.requested_to),))

"""One explicit existing-set pass. Shared native quote reader, per-row commits."""
from datetime import UTC,datetime
from .history_reply import confirm_relation
from .history_reply_probe import require_authenticated
from .reply_ui import EDITOR_JS,DEFAULT_SETTINGS,assert_empty
from .storage import ReplyReading
from .period_trial import _storage_uncertain


def process_set(store,adapter,keys,messages,*,navigate,source_sha,save=lambda name,value:None,run_started=lambda run:None,confirmed_ui_offset=None):
    if not keys or len(keys)!=len(set(keys)):raise ValueError('Unique existing reply keys required')
    if any(k not in messages for k in keys):raise ValueError('Existing saved messages required')
    run=store.start_run(adapter.scope,'browser',adapter.period)
    outcomes=[];current=None
    try:
        run_started(run)
        for index,key in enumerate(keys,1):
            current=key
            require_authenticated(adapter.page);assert_empty(adapter.page.evaluate(EDITOR_JS,DEFAULT_SETTINGS))
            navigate(key,index)
            from .message_lookup_time import saved_lookup_time
            result=confirm_relation(adapter,key,messages[key].current_version.text,
                expected_time=saved_lookup_time(messages[key].current_version,confirmed_ui_offset=confirmed_ui_offset),
                guard=lambda:require_authenticated(adapter.page),save=lambda name,value:save(f'message-{index}-{name}',value))
            require_authenticated(adapter.page);assert_empty(adapter.page.evaluate(EDITOR_JS,DEFAULT_SETTINGS))
            reading=ReplyReading(key,datetime.now(UTC),result['state'] if result['state']!='unresolved' else 'failed',
                result['source'],result['reason'] if result['state']=='unresolved' else None,source_sha)
            observed=store.observe_reply(run,key.source_message_id,reading)
            outcomes.append({'key':key.source_message_id,'state':reading.state,'result':observed.result,
                'source':reading.source.source_message_id if reading.source else None,'reason':reading.reason})
            save('outcomes.json',outcomes)
        store.finish_run(run,'succeeded',coverage_status='unknown')
    except BaseException as error:
        if not _storage_uncertain(error):
            if current is not None and not any(o['key']==current.source_message_id for o in outcomes):
                # Failure is evidence of an unfinished check, never a link erasure.
                reading=ReplyReading(current,datetime.now(UTC),'failed',reason=type(error).__name__,source_sha=source_sha)
                store.observe_reply(run,current.source_message_id,reading)
            store.finish_run(run,'failed',error_code=type(error).__name__,coverage_status='unknown')
        raise
    return run,outcomes

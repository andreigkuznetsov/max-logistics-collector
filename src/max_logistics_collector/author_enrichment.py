"""Author-only observations for an explicit existing set. No period collector."""
from .max_browser import BrowserAdapter
from .reply_diagnostics import BufferedCopyMixin
from .reply_author import ReplyAuthorResolver
from .storage import MessageObservation, TextReading, RunScope, RequestedPeriod
from .experiment import ExperimentError


class ReplyBrowserAdapter(BufferedCopyMixin, BrowserAdapter):
    """Same navigation, fresh clipboard identity and budget; buffered diagnostics."""


def enrich_pass(store, adapter, keys, *, save=lambda name,value:None, run_started=lambda run:None):
    """Commit each accepted observation independently; retain it after later failure.

    Caller supplies a verified-backup, migrated managed Store, a confirmed chat,
    and an explicit set of already saved keys. Unknown names are not guesses.
    Known names are retained by Store merge, with conflicts exposed to callers.
    """
    if not keys or len(keys)!=len(set(keys)):raise ExperimentError('enrichment_keys_not_unique')
    if any((k.source_system,k.identity_namespace,k.chat_id)!=(adapter.scope.source_system,
        adapter.scope.identity_namespace,adapter.scope.chat_id) for k in keys):
        raise ExperimentError('enrichment_scope_mismatch')
    originals={key:store.get_message(key) for key in keys}
    if any(value is None or value.current_version.text is None for value in originals.values()):
        raise ExperimentError('enrichment_existing_text_required')
    index=0
    resolver=ReplyAuthorResolver(adapter,save=lambda name,value:save(f'message-{index}-{name}',value))
    resolver.safe()
    run=store.start_run(adapter.scope,'browser',adapter.period)
    outcomes=[]
    try:
        run_started(run)
        for index,key in enumerate(keys):
            current=originals[key]
            reading=resolver.resolve(key,current.current_version.text)
            observation=MessageObservation(key,adapter.clock(),TextReading('absent'),reading.author)
            result=store.observe(run,'author-'+str(index),observation) if reading.target_confirmed else None
            value={'source_message_id':key.source_message_id,'origin':reading.author.origin if reading.author else None,
                'unknown_reason':reading.unknown_reason,'result':result.result if result is not None else 'unconfirmed','conflicts':list(result.conflicts) if result is not None else []}
            outcomes.append(value);save('author-outcomes.json',outcomes)
        store.finish_run(run,'succeeded',coverage_status='unknown')
    except BaseException as error:
        # A Store error may have an uncertain commit outcome: never replay it or
        # perform an automatic recovery write through an uncertain connection.
        from .storage import StorageError
        if not isinstance(error,StorageError):store.finish_run(run,'failed',error_code=type(error).__name__)
        raise
    return run,outcomes

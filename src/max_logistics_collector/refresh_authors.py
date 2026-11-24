"""Reuse the original collection's addressed author stage, under the same budget."""
from dataclasses import replace
from datetime import datetime
from urllib.parse import quote
import time
from contextlib import nullcontext

from .author_resolution import AuthorResolver
from .chat_navigation import ChatNavigator
from .experiment import ExperimentError
from .message_refresh import Batch
from .reply_author import ReplyAuthorResolver
from .storage import AuthorReading


def enrich_authors(adapter, observations):
    """Only explicit freshly read keys; no period traversal or inferred neighbour.

    ReplyAuthorResolver owns/clears its reply preview and reconfirms full identity.
    Complete text/time are rechecked before emitting an ordinary Store observation.
    Unknown author is evidence too, and never replaces a saved confirmed name.
    """
    records = {o.key: o for o in observations}
    evidence = {}
    for o in records.values():
        if o.author:
            evidence[o.key] = (o.author, (o.text, o.message_time.raw,
                                        datetime.fromisoformat(o.message_time.value).date()))
    group = AuthorResolver(adapter, adapter.author_contract, 2, known_authors=evidence)
    for o in sorted(records.values(), key=lambda o: (o.message_time.value, o.key.source_message_id)):
        if o.author or o.text.state != 'complete' or o.availability.state != 'present':
            continue
        adapter._budget()
        # The source observation was read in this adapter's explicit UI offset.
        minutes = int(adapter.offset.utcoffset(None).total_seconds() // 60)
        zone = ('+' if minutes >= 0 else '-') + f'{abs(minutes)//60:02}:{abs(minutes)%60:02}'
        expected = replace(o.message_time, zone=zone)
        text = o.text.value or None
        link = 'https://max.ru/c/' + quote(o.key.chat_id, safe='') + '/' + quote(o.key.source_message_id, safe='')
        deadline = adapter.deadline
        navigator = ChatNavigator(adapter, deadline=min(deadline, time.monotonic() + 90),
                                  save=lambda value: adapter._event('author_navigation', report=value))
        navigator.open_message(link, text, expected_time=expected)
        adapter.deadline = deadline
        resolver = ReplyAuthorResolver(adapter, save=lambda name, value, mid=o.key.source_message_id:
            adapter._event('author_lookup_evidence', source_message_id=mid, evidence_stage=name, detail=value))

        def current():
            node = resolver.find(o.key, text, allow_scroll=False, expected_time=expected)
            try:
                day = adapter._day_for(node)
                fields = adapter._fields(node, day=day)
                if (fields[0] != o.text or fields[2] != o.message_time.raw or
                        day != datetime.fromisoformat(o.message_time.value).date()):
                    raise ExperimentError('author_enrichment_source_changed')
                return node, fields, day
            except BaseException:
                node.dispose()
                raise

        node, fields, day = current()
        try:
            direct = AuthorReading(fields[1], 'message_header') if fields[1] else None
            author = group.resolve_group(node, o.key, (fields[0], fields[2], day), direct)
        finally:
            node.dispose()
        reason = group.group_unknown_reason
        if author is None:
            result = resolver.resolve(o.key, text, expected_time=expected)
            reason = result.unknown_reason
            if not result.target_confirmed:
                group.record(o.key, reason=reason or 'author_target_unconfirmed')
                continue
            author = result.author
        node, fields, day = current()
        node.dispose()
        group.record(o.key, author.origin if author else None, None if author else reason)
        if author:
            evidence[o.key] = (author, (fields[0], fields[2], day))
        yield Batch((replace(o, observed_at=adapter.clock(), author=author),))


def with_authors(adapter, batches):
    records = {}
    failed = False
    for batch in batches:
        for o in batch.observations:
            if o.text.state == 'complete' and o.availability.state == 'present':
                records[o.key] = o
        failed = failed or bool(batch.errors or batch.card_problems)
        yield batch
    if not failed:
        trace = getattr(getattr(adapter, 'diagnostics', None), 'telemetry', None)
        with trace.span('phase', 'author_enrichment') if trace else nullcontext():
            yield from enrich_authors(adapter, records.values())

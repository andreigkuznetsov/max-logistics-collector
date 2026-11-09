# Saved-minute filter for messages without own text

This is a bounded correction to `ReplyAuthorResolver.find` (Issue63/PR64), not
another collector, parser format, Store migration or authorization change.
The preceding saved run had eight textless lookup failures: 163 candidate-copy
calls in 277.80 seconds including safe restoration. A ninth, nonempty-text
lookup had no candidate copy; its underlying failure remains unestablished.

## Time is a filter; a fresh full key is identity

`find(..., expected_time=MessageTimeReading(...))` uses this argument only when
the saved own text is `None`. The existing nonempty-text path is unchanged.
The saved time must have minute/second precision and an explicit source offset.
`saved_lookup_time(version, confirmed_ui_offset=...)` reads the public Store
version. An explicit stored offset takes priority. For an offsetless stored
time, the caller must supply its confirmed ORIGINAL dataset UI offset; it must
not infer that context from the current screen. No Store field is updated.

The aware source instant is converted to the adapter's confirmed UI offset,
including changes of date across midnight, then truncated to a displayed minute.
This uses the existing numeric UI-offset contract. It does not infer IANA-zone
or daylight-saving rules; the caller must confirm an applicable UI offset.
Missing source/UI context, date-only/unknown precision or unreadable potentially
matching clock/date leaves the target unfinished before copy input. A reliable
different day can be excluded without interpreting its clock.

Candidate date and own clock are read through `_day_for`, `_clock_text` and
`_message_time`, retaining the existing `ред.` formats and calendar rules.
Only textless cards with the expected local date/minute receive `_copy_key`.
The same physical handle, own-text absence, date, raw clock and parsed minute
are checked immediately before/after copying. Every accepted key is still a
fresh nonce-protected full link in the expected chat and must equal the exact
expected `MessageKey`. Multiple cards in a minute are not resolved by position,
text, author or time: their fresh keys must disambiguate them. Multiple physical
cards returning the expected key remain ambiguous and unfinished.

Before returning the selected card, the current time-candidate set is re-read
and compared by physical DOM identity, not index. New/replaced/lost candidates
or a changed selected card abort acceptance. Reordering the same connected
cards within an unchanged day/minute scope does not select a neighbour.

`ChatNavigator.open_message`, the author resolver and quote confirmation accept
the same optional time context. The full-history enrichment path supplies it
from the current public Store version plus the verified dataset offset. Other
callers must supply equally confirmed context; absent context does not fall back
to copying every textless card. Shared 30-second/three-attempt controls remain
unchanged; no helper retry loop or budget reset is added.

## Private diagnostics and evidence

Every navigation instance has a unique ID and its own
`navigation-<UUID>.json` in the configured private diagnostics directory.
An original lookup's expected key, candidate counts and failure therefore
survive recovery even if a legacy caller overwrites its summary filename.
Failure reporting preserves the original exception if auxiliary persistence
fails. The snapshots contain private data and must remain outside Git.

The minimal fixture retains the observed capsule day separator and nested
`meta/meta--text` clock, with own message text absent. Names, links, IDs and
timestamps in dynamic scenarios are synthetic. The same saved 12-card input
is used for before/after `_copy_key` counts; the baseline is the actual old
`find` from d9a8736, not an estimated historical count. Its 163 real-run calls
cannot be translated into a measured new historical count without the complete
old window and intermediate identity evidence. No real MAX run is part of this
correction, and no completeness/author/quote acceptance is inferred from tests.

Measured on those identical saved synthetic inputs (one lookup):

| Scenario | Before | After | Result |
|---|---:|---:|---|
| Two cards in the same minute | 12 | 2 | Expected full key uniquely confirmed |
| UTC-to-UI conversion across midnight | 12 | 1 | Correct local day and full key confirmed |
| Similar neighbour with a different ID, target absent | 12 | 1 | Unfinished; neighbour never accepted |

## Selected-history readiness after an addressed route

The observed client can show the selected chat header and sidebar scroll area
before creating its history container. An immediate history count of zero in
that read-only preparation stage is not a completed lookup or an identity
proof. `open_message` waits for the configured selected-history selector inside
the existing message-lookup operation, with its shared budget and maximum three
attempts. No independent timeout or retry counter is started.

Only preparation before resolver input permits waiting for zero containers.
Two containers, including a hidden duplicate, remain an immediate strict stop.
Authentication, a foreign dialog, a changed chat title and user composer content
remain blocking. The resolver must subsequently confirm the same exact full
message key through a fresh link; readiness itself does not confirm identity.
Loss of the history after lookup/input has begun keeps the existing guard.

Private navigation reports record initial/final history counts, whether waiting
was needed, readiness success and elapsed time for each shared attempt. Saving
these diagnostics cannot replace the original exception. A local dynamic DOM
reproduces the header/sidebar-before-history transition; it is not proof of
real MAX acceptance. Real-run observations are reported separately.

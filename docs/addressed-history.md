# Addressed completion of saved history

This is a bounded continuation of Issue63, not another April-to-present pass.
It uses `HistoryAdapter`, `ChatNavigator`, fresh native link copying, the existing
three-attempt owner, preliminary journal and public managed Store methods.

## Plan and acceptance

A private plan contains at most three short requested periods (at most one day
each), two distinct already saved anchor keys per window and an entry key equal
to one anchor. All keys must belong to the registered chat. The source-period
cutoff is retained. A baseline count mismatch or an unfinished earlier Store run
rejects admission. The planned current runtime cap is 30 minutes, 80 logical
copy operations and 12 total scroll movements, including admission work; each
UI operation keeps at most three attempts within its common 30-second budget.
No automatic new browser session is started after exhaustion.

`read_pass(..., prepare_newest=False)` begins in the explicitly navigated local
window. Its default remains `True` for existing callers. Cached days outside the short requested period are skipped before field/link
extraction. The existing reader still reads fields and establishes every message key from a fresh link. It does
not use text/time/position as identity or return cached guesses for known cards.
The addressed adapter reuses the already observed optional-own-header-loss rule:
only the same connected card/day/text/raw clock and fresh key permit deferring a
disappeared name. Other changes retain the unsafe stop and private comparison.
The base reader keeps its strict previous field-comparison behavior.

The first stable enumerated window stops the addressed reading. Both canonical
anchors must be seen. A local preliminary record makes that window unconfirmed
even if both anchors were found. This is an observation of that loaded window,
not proof that every server-side message between the anchors was enumerated.
No complete coverage, full-period pass, matching two full sets or absent replies
is claimed. Mass author/relation enrichment and profiles are not invoked.

## Old failures and partial results

An old preliminary UUID without a durable original message identity stays
unresolved after browser close. Matching text/time can supply navigation hints,
never a confirmed alias. A supplied known-key candidate is independently checked
through a fresh link; its report always keeps `legacy_association=unconfirmed`.
An ambiguous candidate set is not reduced to its first member by this workflow.

A local link failure keeps fields and reason in the existing private journal.
Continuing requires the existing safe UI/auth/chat restoration. An unavailable
known-key candidate also requires fresh known-card chat reconfirmation before
another candidate. Partial input, lost identity, foreign UI/chat, auth, storage,
journal errors and failed restoration stop the run. Earlier accepted observations
remain committed. No old journal state is rewritten or inferred resolved.

Admission checks empty composer/draft/attachments/active reply before navigation;
headless capability admission remains mandatory. One existing authorized profile
is held exclusively. A verified native backup precedes writes. Each requested
period gets its own Run; old run IDs and the original manifest period remain.
Final native backup and public close/reopen comparison verify preserved data.
A backup/reopen failure cannot leave a finished/verified result. Raw messages,
HTML, profile, plans, diagnostics and exports stay private and outside Git.

The manifest is checked again under the profile/Store locks before baseline
creation; changes since admission reject the stale plan without overwriting them.
Each committed new Run ID is retained in the private report before manifest
publication. Final verification compares the entire manifest (including all Run
IDs and period fields) both before and after public reopen. A failed manifest
write cannot become verified merely because the SQLite rows survived. Recovery
evidence retains the committed IDs and expected manifest; a recovery marker
blocks another addressed attempt until explicit reconciliation. No automatic
manifest repair or direct SQL is performed. Final backup remains available even
when manifest verification fails. Reported action-phase and finalization times
are separate; total elapsed time includes both, without extending UI actions.

## Service observations

`service_events.classify_control` requires the observed presentation wrapper,
container/message shape AND a recognized full action. CSS class alone is not
classification evidence. Anonymized real-shape fixtures cover participants
added/removed/joined/left, chat created/photo changed and call started/finished.
Unexpected/truncated structure or action remains unknown; no guessed type is used.
No image or attachment is downloaded.

Historical classifications are a new private sidecar referencing original journal
UUIDs/evidence digests; original journal bytes/states remain. Fresh control HTML
is retained in another private sidecar. Classification records are service-event
OBSERVATIONS, not stable event identities, user messages or violations. Identical
text/digest across attempts does not deduplicate them. Live service observations
cover the visible loaded window, including its out-of-period context; their date
or participant identity is not invented. User-message Store rows are separate.
The agreed Excel is regenerated with the existing exporter; no new report forms,
classification of violations, schema migration or catalog rule is introduced.

## Evidence and review

Static evidence: saved real HTML was read before classifier/locator changes.
Tests use minimal anonymized event fixtures plus dynamic local DOM. The new
bounded orchestration has targeted checks for one new key among repeated text,
unchanged history/reopen, local failure followed by another target, missing
anchors, copy cap, draft, target removal, failed gate and final backup failure.
A selected existing default-reader regression checks compatibility. Results of
fixture setup/tool failures are reported separately from application behavior.
A real run and its original-data outcome remain a separate user-authorized step.
Independent review on the final commit is required again for this new task;
the earlier review waiver is not applied to this new delta. This is an early
scoped state-management review, not a release/general-system acceptance.

Author validation sequence (not one summed final-suite run):16 classifier cases
passed; after correcting the synthetic source body and a real early-finalization
counter bug,5 addressed cases passed34.39s. Four new safety cases plus one
changed-default-reader regression passed46.37s. Two further cases initially did
not reach their intended stage (admission deadline / fixture-backup deadline);
a targeted isolated run of those plus a cached-day case passed29.72s. The cached
fixture was then made persistent across guide navigation with a presence
assertion; that case and foreign-journal-scope rejection passed13.31s. No product
budget was increased for test failures. The final reviewed source is verified
independently; previous states are not relabeled as a final broad test rerun.

Independent review of 0def01e found a reproducible manifest/Store consistency
failure (R1) and incomplete elapsed-time accounting (R2). The correction rejects
pre-lock manifest changes, preserves committed IDs on publication failure and
requires full manifest equality across reopen; it adds three adversarial tests.
Author validation after that correction: the two addressed/service modules,
32 cases, passed in 130.63s. This is local synthetic validation, not a MAX run.
The original negative review is retained; the corrected SHA needs re-review.
# Addressed completion of saved history

Own-message extraction and stable emoji semantics: [message text](message-text.md).
Fresh evidence at a failed history guard: [history diagnostics](history-state-diagnostics.md).
Saved date/minute candidate filtering: [message lookup](message-lookup.md).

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
## Exact-message navigation after the first addressed run

The first real addressed run on8789e21 passed its headless gate, confirmed both
September-seam anchor IDs and added8messages (796to804). It then exhausted the
12-scroll cap while looking up the first August entry: zero matching keys among
109cards. Both August windows and the three known candidates remained unchecked.
The persisted processing label still named the completed seam; the traceback
identified subsequent entry lookup. Final native backup/public reopen passed,
old data/journals remained, and the intermediate804-message workbook was checked.
Coverage remains unknown. No old preliminary UUID was promoted.

Saved navigation showed client_not_observed followed by root/sidebar fallback.
`ChatNavigator.open()` only promises a confirmed chat, not the guide message.
A separate unauthenticated HTTP inspection returned404 for the public guide;
this does not prove the reason for the earlier browser result. The current
public web-client route dictionary explicitly contains
`/c/[chatId]/[messageId]/[[commentId]]`. These static observations justify trying
the same canonical path on web.max.ru; they do not prove its live behavior.

The addressed-only `open_message(link,text)` uses that observed client route.
Ordinary `open()` and its sidebar fallback remain unchanged. The exact-message
method does not fall back to root/sidebar or scan older history. It uses the
existing resolver with `allow_scroll=False`; text only narrows candidates, each
must yield its own fresh full key, including duplicate texts. Missing/delayed
cards share a three-attempt lookup operation and deadline; DOM change merely
schedules another lookup and never confirms identity. Unknown input, lost target,
foreign chat/UI and authentication remain fatal. Transport status/final URL,
exact candidate counts, attributes and minimal context are private diagnostics.
No route, URL, text, timestamp or highlight alone is accepted as a message ID.

A safely unavailable entry leaves its window unconfirmed. Continuing to another
window/candidate requires existing UI restoration and fresh known-card chat
reconfirmation. No Store Run is created for an unconfirmed window entry. The
report sets the navigation stage before each transition so a pre-entry stop is
not mislabeled as the prior completed window. Budgets remain1800seconds,
80copy calls,12scrolls including gate and30seconds per operation, not reset on
lookup retries. The next real plan excludes the checked seam and uses baseline804;
only remaining August windows and known candidates are eligible. Legacy
association remains unconfirmed regardless of successful current-key lookup.
Navigation-delta author checks: initial6-case series had1pass/5fail; four failures
were missing diagnostics in the new test adapter, and safe continuation required
a fresh current-chat confirmation instead of reusing a pre-navigation anchor.
After these corrections the six new cases passed38.38s. The affected addressed,
ordinary-chat navigation, native quote-pair and Reply-author/reopen regressions
then passed29cases149.26s. Unchanged classifier tests were not rerun. The old
chat-only route failure is reproduced locally with a public404/root-latest window;
the corrected method confirms the exact fresh key with zero history scrolls.
A static route dictionary and these synthetic results do not replace the next
bounded real check. Main remains eeacf85b789ddcc7a1425585f773177bb2139afd;
audit baseline/count remain c1feb5b3b67f9a9335ac083ba389e70f5186ce49 and
#37/#22/#45=3, with no merge or audit reset. Independent exact-SHA re-review is
required before real use of this navigation delta.
### Independent navigation safety findings and correction

Review of584a758 by a separate non-implementing agent found two blocking
synthetic failures: nested copy could return a recoverable error after partial
native input and be replayed by message_lookup; an unguarded finally context
read could mask an original fatal error with a recoverable timeout. The negative
review is retained. No MAX run was made on that SHA.

Native copy now checks unfinished trigger/copy-item evidence before any
recoverable nested exit (including field-unavailable and browser errors), before
disposing that evidence. Unavailable evidence stops as unsafe. Fatal lookup
errors propagate without a mandatory context read; only expected missing-target
exhaustion may capture context, with capture failure attached to the original.
An additional local case reproduced a timeout after an already completed fresh
clipboard effect causing a second copy. Nested run_ui now inspects its existing
effect probe after a recoverable action exception, just as the owning operation
does, within the SAME parent slice/deadline and without a nested retry loop.
It never probes past a nonrecoverable unsafe/auth/storage failure.

Regression cases run through open_message itself: partial trigger on every or
only the first call, partial copy-item input, original unsafe/target-loss/journal
error with a later context timeout, safe pre-input retry, and completed fresh
copy followed by timeout without replay. The intermediate correction had
13passed/1failed69.50s; the failure reproduced the redundant completed copy and
motivated the effect-probe correction. These are synthetic proofs, not causes
assigned to old real deadline failures or acceptance of current MAX navigation.
After the nested-safety corrections,14 addressed-navigation cases and eight
selected nested/native-input/auth/quote recovery regressions passed22cases104.54s.
Two targeted Store/new-ID/reopen and removed-card cases then passed15.01s.
No unchanged broad test series was repeated. These author results need separate
independent re-review on the committed correction before a real continuation.
Review of993ae43 retained two blocking cases: a fresh clipboard effect could
bypass partial-input validation in the success path, and native-copy marker
cleanup could mask an existing unsafe error. No real run was made on that SHA.
The input evidence check now also precedes successful key return. Copy cleanup
preserves a nonrecoverable original exception with the cleanup call log attached;
a cleanup error propagated to the copy owner on success/recoverable exit stops globally. A separate
local probe reproduced the same fatal masking in resolver handle disposal; that
cleanup now follows the same rule. These corrections do not relax identity,
clipboard freshness or operation budgets and do not diagnose old MAX failures.

Author validation after success/cleanup correction:18navigation cases passed95.61s;
after retaining full cleanup error text,9 selected native/context/Store/cleanup
cases passed67.79s. The separate resolver-disposal proof failed as expected on
the prior state (1failed7.45s, unsafe was suppressed); after its correction the
proof, missing target, duplicate text and legacy Reply-author/reopen cases
passed4cases22.49s. This staged evidence is not summed into a single final suite;
independent review must check the exact committed source again before MAX.
Final cleanup-import/three-outcome check:3passed13.58s after making cleanup safety imports available even for early copy failures.

Independent final code review of9e61e372256b448a636fdb1fb790804719021b1d
closed NAV1-NAV3 and permits one bounded real attempt after normal admission.
Reviewer-owned targeted tests:23passed121.68s. Additional probes retained one
nonblocking exception to the broad cleanup policy: `InputEvidence.close` itself
attaches a type-only note on cleanup failure when an original error is active,
including a recoverable original; it can permit a safe retry after COMPLETED
input. Partial/fatal input was not suppressed in that case and no data defect
was established. This is tracked separately as
[P2 Issue65](https://github.com/andreigkuznetsov/max-logistics-collector/issues/65),
including policy consistency and complete cleanup call-log requirements. It is
not silently covered by the copy-owner cleanup guard, not accepted as resolved,
and not a diagnosis of historical MAX deadline failures. Runtime scope and all
budgets remain unchanged. This documentation clarification changes no source or
test behavior; its commit requires a diff/source-identity review, not another
unchanged runtime test series. Full positive and negative reviews stay retained.


## Исправление #86: primary StorageError при cleanup

Ошибка preliminary.close не заменяет активную первичную ошибку. При StorageError/неопределённом commit исходный тип и storage_uncertain сохраняются, вторичная ошибка записывается в error_notes. Исполнитель не делает terminal finish, финальный snapshot/backup/reopen после такого исхода. Ранее сохранённые данные не откатываются догадкой; проверка и recovery выполняются только после закрытия контекста в явно новом безопасном открытии. Обычный успешный путь и известные исходы сохраняют прежнюю финализацию. Отдельная регрессия воспроизводит реальный synthetic observe/commit+lostACK и secondary cleanup failure; контроль без secondaryfailure также требует остановки.

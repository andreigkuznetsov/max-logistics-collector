# State-aware UI recovery and gated headless history run

Issue63; dependent on reviewed PR62 (bb055c6). This extends the existing adapter,
reply-author/relation helpers and preliminary journal. It does not introduce a
second collector, report form, schema migration, reference catalog or parser rule.

## One operation, three attempts

run_ui owns at most three attempts including the first. It sets one deadline from
the existing action timeout and the shared session deadline; remaining time is
split so the first wait cannot consume every planned attempt. A timed-out action
is followed by inspection of its actual effect. A valid fresh clipboard value,
owned open reply panel, closed panel or native quote destination completes the
operation without replaying the input.

Nested run_ui calls execute once inside the current attempt and share its time
slice. They cannot start another three-attempt loop. Copy's previous three-hover
loop becomes one hover/menu/copy step per shared attempt in recovery mode.
Separate non-nested stages (read author, close its panel, confirm a quote) have
their own operation identities. No outer retry of the whole author/quote workflow
multiplies inner retries. Operation IDs, attempts, errors and full call logs are
private diagnostic events.

The existing 1500ms copy/action timeout is not raised. History transitions retain
their configured transition budget (at most10000ms), shared by three movements.
A tool that exceeds its own deadline can prevent all three attempts; report the
actual count and preserve results rather than inventing three executed inputs.
Short attempt timeouts are restored before unrelated diagnostics or teardown.

## Effects, ownership and safe state

Known textless messages use the [saved-minute candidate filter](message-lookup.md)
before expensive fresh-link checks. Time narrows candidates only; full-key and
physical-card identity, shared attempts and failure/restore rules remain.

Before another input, inspect auth, selected chat, pinned card and composer.
Authentication is checked before/after every operation action and probe, including
auth appearing during Reply/close. Native pointerdown/up/click evidence distinguishes an unstarted input from a
completed one; incomplete native input without an observed effect is unsafe.
Do not retry blindly, use force or dispatch JavaScript clicks.

A menu can be resumed only when it belongs to the same pinned copy operation.
An owned menu with no usable copy item can be dismissed with native Escape,
followed by safe-state checks. Foreign/ambiguous UI is not dismissed by guessing.
Reply-panel ownership requires a freshly confirmed source message before input,
completed native input on that card, a pinned panel object and the expected panel quote; nested name wrappers do
not create another author. Closing validates quote/name and the owned panel.

Card replacement or loss never selects a lookalike by text/time/position. New
physical nodes introduced during a target-loss rescan are quarantined and saved
preliminarily without input. Text narrows ordinary lookup only; a fresh full key
must still confirm every selected message. Quoted/forwarded authors are not used
as the message author.

## Preservation and stop policy

- Link exhaustion: existing private preliminary journal, no invented MessageKey.
- Unreadable time/fields: retain available own fields, raw context and diagnostics
  preliminarily; do not guess a date or widen the parser.
- Unsupported wrapper: retain its private minimal DOM as preliminary evidence;
  do not silently omit it from traversal accounting or invent own text.
- Author exhaustion: retain message text/link; author remains unknown.
- Quote exhaustion: persist failed/unresolved relation evidence, not no_quote.
- Three failed closes or inability to restore safe UI: stop the session.
- Auth/CAPTCHA/access, Store/journal errors and inability to advance history:
  stop and preserve obtained data. Quiet scrolling alone is not history beginning.

Preliminary UUIDs are journal identities, not stable message IDs. Progress separates
viewed physical cards, accepted full-key readings, pending records and errors.
Store writes, history/idempotency, verified backups and public reopen remain the
existing mechanisms. Journal remains bound to managed storage ID/generation/file.

The existing addressed retry is limited to the same connected bound object.
After replacement/browser close, persist the unresolved record and its reason;
do not promise reliable reacquisition or merge by text/time.

## Headless experiment, after independent review

Use one exclusively held existing authorized profile and a fresh private database.
No second browser/profile copy or visible-mode fallback. No messages, draft edits,
profile openings or attachment downloads.

Capability gate (at most300s within the7200s session):
1. Existing automatic navigation, exact title and fresh full chat-ID confirmation.
2. At most three movements to the loaded history edge. Require an older date
   beyond the entire prior DOM date range and a readable card under it. This
   observes added historical content, not authoritative continuous enumeration.
   New-content observation itself is not claimed to have a stable ID; the fixed
   control below separately proves own-link extraction.
3. Fixed previously confirmed control message: fresh own key/text/date match the
   saved visible baseline, force author reading through Reply, validate its quote,
   close the panel and verify empty editor.
4. Existing native quote navigation yields the known exact source key.

Saved private control readings preserve the observed values; static HTML,
synthetic browser tests, real MAX and manual acceptance remain distinct evidence.
An unconfirmed mandatory capability stops the experiment with its exact stage.
No silent headed fallback or automatic new run after an exhausted gate.

Only a passed gate starts full collection in the SAME headless browser context.
Budget:7200s total navigation/gate/traversal/enrichment;200 explicit scrolls;
10000 accepted unique messages. Administrative final backup is separately bounded.
Freeze the upper minute boundary before browser actions; later messages are for
another check. Textless cards are included in traversal. Seed no old message set.
The approved catalog is copied exactly through existing public import mechanisms.

One full pass is the initial plan. It is not evidence of completeness. Additional
addressed processing, or another traversal if required to fill identified gaps,
is authorized by the user's follow-up; it must have a specific completion purpose,
reuse confirmed data through Store and preserve new observations without duplicate
messages. It is not a mandatory second full pass merely to repeat dedup checks.
Do not automatically loop the same failed experiment. Evaluate new diagnostics,
remaining budget and whether stable identity is still available first.

User first-message anchor, observed windows/overlap and cutoff are recorded
separately from automatic completeness. Store coverage remains unknown unless
the existing evidence contract can actually be met. No statistical completeness
claim from a pass count or quiet DOM. Unknown authors/quotes/preliminary records
are explicit. Excel keeps the agreed incoming reply texts/links and detail sheet;
only accurate single-pass/pending explanations change. No fictional app button.

## Verification scope

Sanitized real-shape card/composer/quote fixtures and extra dynamic state changes:
success on2/3, exhaustion then next record, timeout after actual input effect,
nested cap, clipboard freshness, lost/replaced target, independent author/quote,
failed close, auth/storage, unconfirmed fields/unsupported card, delayed history,
gate failure without collection and passed gate followed by one pass/reopen.
These tests are not MAX compatibility or manual acceptance. Independent feature
and early state-management system-delta review are required on the runtime SHA.


## Review fixes before real use

The first feature review of 681ce06 found two blocking defects: a matching reply
panel could be adopted without completed native input, and authentication appearing
during Reply could allow another input. That SHA was not used in real MAX.
The revised path requires native source input and a pinned panel object; auth is
checked at every action/effect probe. Lookup failure leaves identity unconfirmed,
does not write a presence observation and does not repeat lookup for a quote.
Other independently confirmed records remain processable after safe restoration.

Author checks of the revised state: 27 focused recovery cases passed, plus two
affected author persistence/repeat/public-reopen cases passed. The earlier 211-case
intermediate run and the first review's 23 cases are evidence of their earlier
states, not claimed as rerun on this revision. Independent verification of the
new exact commit is required before a real headless launch. The old five deadline
failures retain unknown causes; successful local recovery does not resolve them.


The second review (3d9e3c0) independently reproduced two further blockers: auth
appearing between native menu-trigger and copy-item inputs, and a foreign quote
highlight accepted after a pre-native timeout. That SHA also was not used in MAX.
Copy now guards each sub-action; quote-marker acceptance requires completed native
input on the pinned quote source. A real post-effect timeout still completes
without replay. The negative reviews remain part of the evidence history.

Author verification of the second revision: all 30 focused recovery cases passed,
including auth-plus-menu, pre-input foreign highlight rejection, and quote
timeout-after-native-effect without replay. The previous 27+2 and reviewer runs
remain scoped to 3d9e3c0; they are not relabeled as runs of this revision.


## First real headless admission result

The first real launch on abcbfeb stopped in initial navigation, before the gate
and before any collection run or message write. The first copy attempt exhausted
its slice before native controls input; native event evidence was empty. A Python
pre-call flag nevertheless marked input started, so restoration rejected a retry
as copy_native_input_state_unconfirmed. This is a confirmed false-stop defect,
not evidence that headless MAX is incompatible, and not a Playwright click timeout.
Browser closed normally; protected source DB hashes/metadata were unchanged.
The user requested a local correction, independent review and one headless retry.

Copy ownership now uses actual pointer input evidence for both controls and
context paths. Calling the wrapper or failing a guard/deadline before click cannot
claim input. A recorded partial input still stops; no blind replay is permitted.
Budgets are unchanged. Full real-run materials remain private; coverage is unknown.

Local correction checks: 32 focused cases passed, then two added context-input
(before-native timeout / after-native-effect timeout) cases passed separately.
The same pre-native regression executed with the previous abcbfeb copy method
failed as expected with copy_native_input_state_unconfirmed; the current method
passes and actual partial-input failure still stops. This isolates the new false
flag defect and does not explain the five historical deadline failures.


The subsequent feature review of 25e8d7b reproduced a separate blocking case:
completion from an earlier attempt could mask partial input in a later attempt.
No real retry used that SHA. Current trigger flags now reset for each new input
without claiming input before its native events. An owned open menu resumes
without resetting its ownership. Copy-item input has separate event evidence;
a partial last attempt is globally unsafe even without a recovery callback.

Author verification after the per-input correction: 37 focused recovery cases
passed, including partial input after a prior completed attempt, partial final
attempt, and partial copy-item input. Independent exact-SHA re-review is required
before the user-requested real retry; no later MAX launch has occurred yet.


## Explicit check-budget revision after two real admission stops

The user authorized a complete timing-budget revision and explicitly waived an
additional independent review for THIS budget-only revision. Prior reviews remain
scoped to their exact earlier SHA; this revision is not described as independently
reviewed. Existing identity, native input, three-attempt and stop checks are retained.

Measured evidence from the second real admission: a1500ms shared copy operation
left42.42ms for a controls click after hover/safety guards, then expired after two
attempts without native input. Thus the prior budget was inadequate for the full
workflow, not proof of headless incompatibility. New explicit runtime settings:

| Limit | Revised real-run value | Scope |
| --- | --- | --- |
| UI operation |12000ms | Common deadline for at most3 attempts, about4s first slice including guards/hover/menu/clipboard; not12s per retry |
| Navigation |90s | URL/root/sidebar plus fresh full-ID confirmation; navigation calls bounded by this deadline |
| Navigation transport/client readiness |30s /10s | Only the explicitly extended navigation profile; earlier default route caps remain unchanged |
| Headless capability gate |600s | All gate stages together, also bounded by the session deadline |
| History transition |15000ms | Up to3 movements share this transition budget |
| Session |7200s | Browser admission, gate, traversal and enrichment; no reset by any retry |
| Native final backup |30s | Existing administrative close/reopen handling |

No action count, selector, parser, catalog or coverage rule changes. A local
latency-injection test checks that safety overhead leaves a usable native-click
budget; separate checks cover session-deadline clamping and full gate configuration.
Private diagnostics continue to record actual attempts, errors and capture cost.
No unbounded waits, silent headed fallback or force/JS click are introduced.

Budget-revision checks: seven selected recovery/gate/deadline cases passed on
the first run; two new harness assertions failed (aggregate attempt count included
prior fixture navigation; synthetic session did not accept the headless keyword).
Only the harness was corrected; both cases then passed. The latency case confirms
one operation attempt with over1000ms available to native click after injected
650ms guard delay. This is local/synthetic evidence, not a real headless result.


The next real launch on62365dc stopped before navigation because the adapter's
inner transition_wait validator still capped10000ms while orchestration accepted
the new15000ms. This was a missed configuration constraint, not MAX behavior.
The browser closed, no messages were written, and a failed admission run was
preserved in the separate Store with public reopen/backup. Protected DBs remained
unchanged. The inner validator is now consistent with the outer30000ms ceiling.
The propagation test now uses the actual15000ms runtime setting rather than the
old100ms fixture wait, so this mismatch is covered before another launch.

Both targeted checks of the corrected inner limit passed: actual runtime-budget
propagation through headless admission/gate and transition clamping to the shared
session deadline. No additional independent review was run, per user instruction.


## Operation-local permission for the observed menu dialog

A separate user-authorized diagnostic on3b45cad established: zero dialogs/menus
before native controls input; afterward exactly one dialog containing one menu,
with its exact id in the clicked button's aria-controls and aria-expanded=true.
The dialog is a popover=manual, not an author profile. The previous blanket
composer guard rejected it before Copy Link. Raw DOM/native evidence remains
private; the repository fixture is minimal and sanitized (including the observed
nonbreaking space in the Copy Link label), with no generated class suffixes.

CopyDialogGuard grants a permission only inside the current copy operation.
The physical card/token/scope must remain unique; completed native events identify
the actual trigger. Its aria-haspopup/expanded/controls must identify one visible
manual dialog with one visible menu. Dialog, menu and trigger objects are pinned
and revalidated in the same synchronous snapshot as the unchanged composer guard.
A matching id on a replacement object is insufficient. Additional dialogs remain
foreign; missing/changed identity, partial input, auth, draft and attachment guards
remain stops. Context-click dialogs without an explicit observed trigger relation
are not granted this exception. No global dialog allowlist is introduced.

An already owned open popup can resume after a native-effect timeout. A new
trigger cannot reset ownership while that popup remains open. Normal completion
or local exhaustion closes only a proven own popup with one native Escape and
verifies closure; this safety cleanup uses remaining session time, never starts
new copy attempts or resets their common deadline. Failure to close safely stops.
Permission handles are disposed at the operation boundary. General editor/reply
checks and other operations still reject visible external dialogs.

### Cleanup time after an expired copy attempt

The saved continuation on d8929d1 failed inside nested `copy_link` while the
owning `message_lookup` attempt slice had expired. Event timestamps show that
this was attempt three, about 30.24 seconds after the operation began; its slice
coincided with the operation end. Thus both had expired, while the session had
about 426 seconds left. The same slice/operation limit was consulted
by `CopyDialogGuard.finish` before Escape, so no close input was sent. The
overall session still had time. This is evidence about this particular cleanup
failure, not an explanation of other historical timeouts or why that slice was
consumed.

`CopyRecoveryBudget` supplies at most two seconds of cleanup time, cumulatively
shared by nested copies and retries of one logical operation. The failed action
slice and action deadline do not gate this separate cleanup allowance. Its
deadline is always capped by the originally captured and current adapter/session
deadlines; no global limit is extended. Time already spent in this allowance is
deducted, not replenished on another attempt. The allowance grants time only;
it never grants ownership or starts another operation/attempt loop.

The live card/trigger/menu/dialog binding remains available through cleanup.
Before native Escape the unchanged ownership, authentication, selected-chat,
card-scope and empty-composer guards are rechecked. Escape is sent once to a
proven current-operation dialog; every Playwright error, including a non-timeout
transport error, is reconciled against actual closure and never blindly replayed.
The close-started latch resets only after the old dialog is confirmed closed
and a new trigger operation resets its binding; the cleanup pool is not reset.
Closure, the chat guard and safe editor are rechecked before disposing binding.
A foreign dialog, lost binding, partial input or unconfirmed closure stops the
session. No shape-only adoption or generic dialog dismissal is allowed.

If recovery succeeds, existing `run_ui` may use the remaining attempts/time or
return local exhaustion. Fresh canonical message/chat identity is still required
by ordinary lookup before any field/relation is accepted. Already confirmed
native effects retain reconciliation without replay. A local exhausted target
is saved and ordinary known-anchor restoration must succeed before moving on.
Session expiry admits no new collection operation or recovery input; browser
closure and public Store finalization remain outside new collection work.

The synthetic expiry tests use the observed sanitized popover shape and actual
native inputs. They distinguish successful same-operation retry, three-attempt
local exhaustion followed by another card, failed closure, a foreign dialog and
session expiry. These are not real MAX acceptance or historical root-cause proof.

### Historical evidence for the original dialog-permission correction

For the original dialog-permission correction the user approved the fix and
waived additional independent review at that time; no independent review of that
original delta was claimed. This historical waiver does not apply to the later
cleanup-budget correction above, which requires independent review before MAX.
Those local tests were not real MAX acceptance or an explanation of the five
historical deadline failures. No real run was part of implementing that original
correction, and coverage remained unknown.


Validation sequence for this correction: initial11 own-dialog cases passed; then
56 combined own-dialog/recovery cases passed. After final menu scoping/closure
refinements,16 targeted dialog cases passed. A new equal-label-in-message case
exposed an existing global-text false open-menu detection; detection was limited
to actual menu descendants and the affected six label/effect/context-resume cases
passed. Earlier broader results are not relabeled as final-source reruns.
The final permission also requires the associated menu to be the only visible
menu and scopes Copy Link to its descendants, excluding equal chat text.
The general EDITOR_JS and assert_empty remain unchanged; no global state bypass
or guessed author/message relationship is introduced.


## Explicit continuation after workstation sleep

The first broad run on a7f9f66 passed the real headless gate and saved219 messages,
then stopped with collection_deadline. Windows Power-Troubleshooter recorded a
matching roughly90-minute sleep; no new native events were recorded in that gap.
The monotonic session deadline includes suspend time. This establishes the cause
of THIS deadline stop, not the five historical deadline failures. Browser closed;
public backup/reopen passed; protected earlier DBs were unchanged. A partial Excel
exists. The user confirmed the workstation will remain awake and authorized
continuation in the same database. No power settings are changed.

execute(resume=True, pass_count=1) is an explicit continuation, not an automatic
retry of a used root. It opens the registered Store via the same public API,
refuses uncertain storage or running earlier runs, validates the retained snapshot
and manifest, and creates a verified native backup before writes. Original runs,
observations, versions, reports, backups and the frozen message cutoff remain.
Each continuation has a separate private report/diagnostics/preliminary journal.

The older traversal end is the earliest timestamp in the LAST COMPLETELY SCANNED
window plus one minute of precision overlap. The last individually saved record
is insufficient: it can be the first older row of an unfinished prepended batch.
If no completed window exists, the original frozen period is used. Preparation
loads older frontiers using the existing date/field/link/scroll primitives and a
fresh canonical link on the oldest sampled card, bounded by the same scroll and
session limits. These single-card samples are explicitly marked sample_only and
are never complete windows or continuity evidence. Date/time select only a
navigation candidate; they never identify it. The provided first key only stops
loading, without declaring a verified beginning. Local copy failures use the
existing preliminary journal and safe-restoration policy, not a fabricated ID.
After older history reaches the user first-message anchor, one full frozen-period reading
fills any remaining rows from the interrupted window, including newer unseen
rows. This necessary completion reading is not a second independent complete
pass and not a duplicate-check-only traversal. sets_equal remains unset and
coverage remains unknown. User Excel must not present the two different scopes
as matching complete passes.

Only a final stable window whose freshly read canonical key set contains all
saved message keys permits reusing loaded DOM for enrichment. Existing author/
quote helpers still freshly confirm each target; no identity is inferred from
text or position. Otherwise existing navigation is retained. This avoids needless
root reloads for every row after all history is present. Lookup failure remains
unknown/failed, not another target. A replaced/missing card or unsafe UI retains
the existing stop policy. This continuation mode is for an unreached lower bound;
completed-history author/relation-only work remains an explicit existing-set task.


Continuation validation: five synthetic end-to-end/boundary/metadata cases passed
with frontier preparation. After connecting its existing preliminary-copy failure
handler, all six selected final-source cases passed (59.40 seconds), including
an existing partial-save/global-stop regression. Before that frontier delta,
26 continuation-boundary and existing full-history cases passed. Results are
kept scoped to those source states; no broad final rerun or new independent
review is claimed. Real continuation remains a separate authorized experiment.


The first explicit continuation on3a0237d again passed the real headless gate,
then stopped after86.43 seconds at frontier_reading_changed_during_link. The
selected native menu and Copy Link actions completed; the post-copy OR check
failed. Existing evidence does not distinguish loss of connection, changed day
context, or changed fields. No particular cause (rerender, author or date) is
established. The same Store retained219 unique messages/219 versions, with220
observations after one overlapping sample. Public reopen and verified backups
passed; browser closed; protected sources and original attempt artifacts matched.
No complete history or author/quote enrichment is claimed.

The follow-up delta preserves each post-copy comparison separately, exact before/
after text-state, own-header and raw clock (also ASCII Unicode representation),
day context, freshly copied canonical key, and a minimal DOM fragment. Evidence
is written privately before the existing unsafe stop closes the browser. A failed
reading or unavailable DOM is recorded explicitly. No mismatch is accepted, no
retry/input is added, and no budget is increased. A synthetic changed-text case
verified that the exact failed condition and payload exist while the browser is
still open, followed by normal close and public reopen (1 passed15.71s). It does
not prove which condition failed in MAX. Further real action awaits the user's
answer, as requested for a new headless blocker.

The affected positive older-frontier/full-period/reuse/reopen scenario also passed
on this diagnostic delta (1 passed23.66s). No unrelated passed suites were rerun.


The authorized diagnostic continuation on779d2ce passed the headless gate and
stopped after111.56s. Exact evidence establishes the comparison trigger: the
same connected card retained its own text, raw clock and day context, but its
own-header field changed from a nonempty name to None after successful fresh
link copying. The UI reason for the header disappearing is not established;
grouping/repaint remains an explanation to investigate, not a proven cause.
Store retained219 unique messages/219 versions with228 observations. Native
backup/public reopen passed; protected datasets and original artifacts matched.

The minimal response handles only this observed loss of an optional own header
in frontier preparation: retain all mandatory card/day/text/clock/fresh-key
checks and emit no author from the vanished header. Do not infer a neighbour's
name. A newly different nonempty name, text/date/clock change or disconnected
card still stops. The final existing full read and Reply-author resolver remain
responsible for confirmation; no stored author is cleared or replaced by this
unknown observation. The complete private comparison remains available even
when this narrow case is deferred. No timeout or input retry is added.

Three final-source synthetic cases passed52.49s: header disappearance with no
author attribution/history change, changed text stop, different nonempty author
stop, including exact private evidence before browser close and public reopen.
Additional independent review remains waived. Another real continuation awaits
the user answer to the blocker question; no implicit repeat is authorized.


## Addressed completion

The next bounded step uses the [addressed history contract](addressed-history.md).
No mass author/relation work or new full traversal is included. New code receives
independent review on its exact final commit before the authorized real run.


## Исправление #85: неизвестный и последний partial native input

Вызов native API учитывается независимо от DOM-capture. После входа в click пустой capture не доказывает отсутствия ввода; без завершённого согласованного trusted pointerdown/pointerup/click workflow останавливается глобально, включая последнюю попытку и disposal. Проверяются физическая принадлежность цели, primary button, pointer id и координаты. Синтетический dispatch_event не подтверждает завершение native input.

Общий InputEvidence.click используется Copy item, Reply open/close и выбором чата; quote проверяет аналогичную границу своим более подробным proof. Подтверждённый завершённый effect после transport timeout читается без повторного клика. Подготовительные отказы до вызова click сохраняют возможность безопасного восстановления; budgets и число попыток не увеличиваются. Исходная критическая ошибка сохраняется, вторичные ошибки evidence/cleanup добавляются как notes. Результаты до/после и независимая перепроверка точного SHA публикуются отдельно.


## Согласование синтетических проверок #87

Пять известных отказов относились к test inputs/assertions: matching dialog останавливается раньше с точным copy_native_input_state_unconfirmed; три partial controls сценария теперь используют настоящий mouse.down, сохраняя прежние safety/counter ожидания; заменённый stale-clipboard handler снова учитывает реальный source input. Исходные негативные ограничения не ослаблены, production guards этим коммитом не меняются. Старые red runs и внешний контроль с trusted input сохраняют свои SHA/границы.


Дополнительный контроль #85 выявил ту же границу в controls/context trigger при transport timeout и полностью скрытом capture: оба старых пути повторяли3 native цикла. Общий invocation/witness guard распространён и на них; прежний guard72 остаётся отдельным и сохраняет конкретные ошибки принадлежности. Для правой кнопки проверяется согласованный trusted down/up (обычного click при context input нет); результат popup/clipboard подтверждается отдельно. Timeout внутри вызванного context click без witness теперь глобально останавливается; только подготовительный отказ до вызова API допускает повтор.


## Остатки независимого ревью исправленного состояния

На25602dd независимый reviewer выявил неосвобождённый trigger_input: его3document listeners удерживали карточку после Copy. В обоих strategies witness теперь закрывается в том же finally, что и остальные operation-local evidence; регрессия требует0живых обработчиков после каждого из3успешныхCopy. Прежние отказы256сохранены. Три дополнительных теста согласованы с более ранним immediate global refusal; прежние0input/0close и foreign/auth поверхности сохранены. Для IO-fault теста47 отдельно фиксируются counters в точке отказа: разрешённые bounded rescans ДОотказа не считаются replay ПОСЛЕошибкизаписи; последние counters обязаны остаться неизменными. Номинальный сценарий по-прежнему требуетровно2freshkeys, дедлайны/guardусловиянеизменны.

Все независимые releases выполняются однократно даже при secondary cleanup failure: trigger/copy evidence, dialog binding, interaction listeners/handle и собственные marker. Cleanup не выполняет новый native input. Исходные StorageError/auth/unsafe сохраняются с notes. Ошибка cleanup, дошедшая до внешнего collector после успеха или recoverable исхода, приводит к глобальному stop. Ранее известная неблокирующая политика #65 сохраняется: InputEvidence.close при подтверждённом completed input и активном исходном исключении может присоединить вторичную ошибку stop/dispose только как note. Это изменение не объявляет #65 полностью исправленной и не расширяет разрешение на partial/unknown input. InputEvidence делает dispose даже после ошибки stop.

# Local link failures and preliminary records

Актуальная [интеграция62кmainпосле60](pr62-integration.md): сохранены guards71–73/80,
исправлена потеря StorageError при cleanup; требуется independentreview и общий84.
Ниже исходный scope/история, не результат новогоMAX.

Atomic follow-up to PR60, Issue61. This step does not run MAX, change exports,
change message/reply classification, or investigate every historical timeout.

## Storage boundary

Store requires a confirmed full MessageKey. No existing unidentified-message
mechanism was found. A private atomic JSON journal outside Git therefore stores
preliminary observations independently of messages: local journal UUID, scope,
original observation time, own text/author/time readings and failure call log.
The UUID is NOT a source message ID. No message is inserted into Store until the
existing fresh-link mechanism confirms its own full identity.

Journal writes reuse the existing private-directory/atomic-file facilities.
SQLite schema/migrations are unchanged. Native SQLite backups do not include the
sidecar: retain both the preliminary journal and the database. Journal or Store
write failures stop the run; partial evidence is not discarded.

## Narrow continuation policy

The optional read_pass handler accepts only a timeout while waiting for controls
or the copy item, or the existing bounded exhaustion of absent controls.
Controls-click errors, clipboard errors, lost targets, ambiguous locators and
other exceptions are not silently downgraded. Legacy callers without this
handler keep their original fail-closed behavior.

After a completed controls input with no copy item, no click is repeated blindly.
First inspect auth, exact selected header, the pinned card, empty composer,
dialogs, open menus/items and the copy action. Any uncertain/unsafe state stops.
Then copy a fresh full link from a still-connected previously confirmed card and
require its exact old key. This is an identity guard, not another collection
pass or message write. If that anchor is lost or the new key differs, stop.

On a safely isolated failure preserve the preliminary reading and continue to
the next card. The same live pending card is not automatically retried when a
window repeats. Remaining preliminary records prevent the full executor from
claiming its normal finished status; coverage remains unknown. Exports are not
changed by this step.

## Addressed retry and identity limits

PreliminaryLinks.retry(journal_id) addresses only the retained exact connected
DOM object from this session. It never searches by text, time, position,
neighbors or a fabricated source ID. Before retry, inspect safe UI and reconfirm
chat identity, then verify the bound reading has not changed. Copy only that
card's fresh link using the existing nonce/target checks.

A replaced/disconnected card or a journal reopened without live bindings remains
pending with an explicit reason. Durable payload persistence does not manufacture
durable source identity. Cross-browser/restart reconciliation is deliberately
unavailable without independent new identity evidence.

Bind the journal to the verified managed storage ID, generation and pinned active
file identity. Check this actual Store identity before every retry/promotion;
matching local run IDs or scopes in another database are insufficient. Nonempty
unbound legacy journals are refused, not silently adopted. Identity reads are
detached and revoked after managed close.

Persist the confirmed key, confirmation time and original run/event intent before
public Store.observe. Its existing exact retry idempotency reconciles a committed
write if the journal status update was interrupted; no browser input is needed
for that reconciliation. After an uncertain Store outcome the current run stops.
A later explicit reconciliation is separate from an automatic retry of UI input.
Confirmation uses the new reading time; the original failed reading time remains
in the journal. Observing an already stored full key merges through Store and
does not create a duplicate or a version for unchanged fields.

Progress fields: cards_viewed counts unique physical card objects in this session
(including out-of-period cards); confirmed_messages counts distinct freshly
confirmed source keys for viewed cards; preliminary_records counts unresolved
journal records; processing_errors counts encountered processing errors.
A virtualized replacement can add another preliminary object: it is not
silently coalesced with an earlier one. Navigation-only guard copies are not
new message observations.

## Local acceptance

Dynamic sanitized DOM: a middle card's controls click produces no menu, following
cards are saved, addressed retry obtains its stable ID, and repeat resolution has
no extra message/version. Also test same-text distinct messages; existing stable
ID; reopened journal/Store; removed/replaced target; unknown native-input outcome;
user draft/open menu/auth/wrong chat; journal failure; Store failure after commit.
The fixture uses existing sanitized real-shape card/composer structures and the
existing Playwright/Store mechanisms. Synthetic success is not real MAX evidence.

No real run, no old database/profile changes, no historical failure cause claimed,
no merge or Issue closure.

The default full-history mode now follows [the unified recovery policy](ui-recovery.md). The narrow legacy stage whitelist above describes the pre-policy compatibility path.

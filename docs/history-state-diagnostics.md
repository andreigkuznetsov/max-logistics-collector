# Fresh history-state diagnostics

Native quote hit ownership and interactive descendants: [quote input](quote-input.md).

The prior quote-transition failure proved only that the configured history root
count was not one. Buffered copy evidence preceded the input; the outer failure
logger did not capture a new page when no message handle was supplied. It did
not establish missing versus duplicate roots, hidden/sidebar state or logout.

The unique-root guard is unchanged. On failure it records the exact selector and
guard count in the original exception, then captures fresh private DOM without
requiring a `node`. A later snapshot count is a separate field: a render can
occur between protocol calls. One synchronous snapshot reads all matching roots,
their tag/selected attributes, computed visibility, rectangle, connection,
ancestors, message/highlight counts and bounded sanitized DOM fragments. With
zero matches it also captures bounded body context. No root is selected or
discarded by these diagnostics, including hidden matches.

Quote input has before/after snapshots, including after a click exception.
HistoryDiagnostics.failure also captures a fresh page without a pinned node.
Capture/write failures are attached as notes and cannot replace the original
application exception. DOM-read failure still persists available metadata;
guard count survives in the original call log even if persistence fails.
Control-flow cancellation before input is not suppressed as a diagnostic error.

Authentication detection and DOM extraction occur in the same synchronous page
evaluation. Login/CAPTCHA/2FA state is skipped; input/textarea/script/iframe
subtrees and nonstructural attributes are omitted from fragments. Captures may
still contain private chat text and remain outside Git. There are no screenshots
or attachment downloads. Each capture and write duration is recorded separately;
no retry counter or operation deadline is reset for diagnostics.

Local checks cover no pinned node, zero/one/two roots, mismatched guard/snapshot
counts, diagnostic errors and authentication privacy. Dynamic synthetic native
quote tests record before/after state and preserve rejection of missing or
duplicate roots. They do not establish the actual MAX failure mechanism.

The authorized real follow-up is exactly one interrupted stable message and only
its quote. Its confirmed author is not read again. Existing exact-chat/key and
empty-editor admission remain mandatory; the broader author capability gate is
outside this explicit one-quote scope. Maximum three attempts per operation,
30000 ms shared operation budget, at most 300 seconds total (within the unused
prior budget), 24 copy calls and three explicit scrolls. No mass enrichment or
full history traversal. Existing data, cutoff and preliminary UUIDs remain intact.

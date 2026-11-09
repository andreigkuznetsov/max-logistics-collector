# Author of a message without own text

Scope: the existing recovery-enabled ReplyAuthorResolver only. A unique own
header keeps priority. No profile lookup or quote inspection is added. The
legacy non-recovery path still leaves this unsupported case unknown.

The accepted provenance chain is: a fresh full key on the selected physical
card; no composer Reply panel/draft; completed trusted native input on that
card's unique Reply button; one newly created physical panel; stable target chat
and card throughout; owned close and empty editor; re-enumeration of the same
physical card and another fresh full key equal to the initial expected key.
Only then may the existing `reply_panel` AuthorReading be saved. The panel need
not contain an ID. Name, media preview, time and text are not identity evidence.

Native-input evidence and a temporary DOM observer reject premature/foreign
panels, intervening input, panel replacement, detached/reinserted cards, and
button replacement before completed input. Normal control teardown after the
completed input is permitted. No replacement card is selected by index or text.
The observer is read-only; it does not invent message IDs or mutate the chat.
The causal contract relies on the normal UI semantics of Reply on the confirmed
card, not on access to MAX internals. It does not claim to detect an arbitrary
application defect returning an indistinguishable wrong author.

The existing operation budget and shared maximum of three attempts apply. A
started/completed but unconfirmed input is not replayed. Read-only name probes
may repeat. Close-input evidence and the close operation's attempt allowance
survive exception cleanup: cleanup cannot restart an exhausted or uncertain
close. Target loss permits closing only the still-proven owned panel;
ownership, chat or editor ambiguity stops the run. Bounded cleanup uses the
existing recovery-time primitive inside the session deadline. There is no
force-click, JS-click, timeout increase or preview navigation.

Missing names may stay unknown after confirmed UI restoration. A name is never
returned before post-close full-key confirmation. Existing Store enrichment and
history rules apply; acquisition of an author is not a source edit.

Evidence boundary: the earlier one-object MAX diagnostic confirmed source key,
native Reply, panel name and successful close, but did not perform the final
fresh-key step. It is not retrospectively claimed as a completed causal chain.
New synthetic checks and any subsequent real checks are reported separately.
Coverage remains unknown. No completed quote phases are repeated.

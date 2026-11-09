# Native quote input outside interactive descendants

Saved MAX DOM contains a `button.mark` quote with a nested `button.mention`.
The real diagnostic observed the original chat immediately after input, then a
different displayed conversation title and `emptyHistory`; the history-root
guard correctly stopped with zero matches. That title matched the mention, but
the exact event target was not recorded. The old default-centre risk is reproduced
locally on the anonymized saved tree; this is not proof of the old dispatch path.

`quote_input.click_quote` operates on the already unique, pinned outer quote.
After scrolling it into view it derives candidate points from its rendered box
and interactive descendant boundaries. Hit testing rejects nested buttons,
mentions, links, editable/focusable controls and other interactive ancestors.
Exposed outer padding is preferred. The same point is rechecked after native
hover, fresh diagnostics and the caller's identity/editor guard. Native
Playwright click uses a verified padding-box position on that SAME quote.
There is no force-click, JavaScript click, alternative element selection or
first/index fallback. Unconfirmed geometry or no safe hit means no input.

The document capture listener records actual pointerdown/up/click targets,
classes/roles, ancestry, coordinates, quote ownership and safety before app
handlers run. Each attempt gets a separate private record, including capture or
cleanup errors. Partial, unowned or unconfirmed native input stops as unsafe;
evidence errors cannot mask an original fatal exception. A completed proof needs
an ordered trusted left-button pointerdown/up/click sequence with coherent
pointer IDs/coordinates and quote ownership. Click-only or DOM-dispatched input
is not proof. The transition effect probe requires this proof independently of
the older generic InputEvidence marker. A pre-input timeout can still retry;
a completed native effect followed by timeout can be reconciled without replay.
Capture timing remains
inside the existing shared operation budget; there is no new retry loop.

Native ownership, current chat, physical-card/text checks, unique highlighted
destination and its OWN fresh full message key are all still required. Matching
quote text/author never supplies a source ID. The chat/editor guard is also
checked in the transition probe before accepting the destination.

The JSON fixture retains the real nested-button hierarchy with synthetic text,
identifiers and attributes. Tests construct nodes with DOM APIs because parsing
invalid nested-button HTML would change the saved live tree. Synthetic CSS and
handlers test old centre activation, safe native transition/fresh source ID,
missing safe surface/three attempts, repaint, wrong native hit, foreign chat,
quote ambiguity and diagnostic cleanup. They are not real MAX acceptance.

The authorized continuation first checks the interrupted known key's quote
without rereading its author, then continues unfinished phases only on success.
Fresh public Store state drives independent author/quote predicates. Confirmed
results are retained per row. A local quote failure is saved; continuation needs
fresh confirmation of the original chat and a safe editor. Auth/storage/unknown
native input or unsuccessful restoration stops globally. No full history pass,
preliminary UUID aliasing or report feature is added. The previous unused
session budget is carried forward, not reset; operation limit remains 30000 ms
with at most three attempts. Coverage stays unknown and historical deadline
failures are not declared solved by this change.

## Capture of a transient highlighted destination

After the owned native transition, destination handles are obtained in one
query of the selected history and highlighted-message selector. Cardinality
is checked on that captured list. A single handle is retained before any
diagnostic persistence; the transient locator is not resolved again after
saving evidence. Zero or multiple handles leave the relation unconfirmed.

Highlight disappearance after capture is permitted only while that same
physical card remains connected and its own fresh full key is obtained under
the existing chat/editor/input guards. Replacement or detachment never selects
a neighbour or accepts the replacement. Before and after fresh-link copying,
any remaining highlight must belong exclusively to that same captured card;
a marker on another card or a nonunique history rejects acceptance. Text,
position and quoted author do not identify the destination. Selected and
unselected handles are disposed without masking an original failure. A cleanup failure without an original exception stops as
an unsafe completion, so the caller cannot commit an apparent success.
There is no new click, retry loop, timeout or budget.

A saved real failure recorded one highlighted destination before a later handle
resolution timed out; the final snapshot had zero highlights. Those snapshots
do not prove whether the class expired or the card was replaced. A deterministic
local scenario removes the highlight during diagnostic persistence, reproduces
the old locator timeout and verifies the same-card fresh-key path. Synthetic
replacement/removal and zero/two-match cases check rejection separately; these
checks do not by themselves establish acceptance in MAX.

# Own-message text and Lexical emoji

The saved before/after HTML confirms an existing `data-lexical-emoji` value
whose child subtree later gains an image and a technical space. The same
connected card and unchanged own text node can therefore have different raw
`innerText` and `textContent`. The precise lazy-loading trigger is not required
for this correction and has not been established.

`message_text.read_message_text` replaces each observed emoji widget with its
nonempty `data-lexical-emoji` value exactly once, without reading its children.
It preserves literal text-node whitespace, hard line breaks and text order;
block boundaries remain line boundaries. There is no trim, rstrip, Unicode
normalization or image-alt fallback. An empty descriptor fails with private
selector/count/attribute/DOM evidence. Fields without emoji retain their former
reading behavior.

BrowserAdapter fields (including HistoryAdapter), resolver lookup and strict
before/after comparisons use this same reader. The resulting TextReading is
saved through the existing public Store API. Real body/emoji changes still fail
the strict post-action comparison. Connected-node, date/time, full fresh key,
ambiguity and native-input safety checks are unchanged. Composer quote matching
uses the same widget semantics while retaining its existing framing-whitespace
comparison and separate raw/rendered diagnostic values.

This does not rewrite old records or a schema. If a previously confirmed record
omitted an emoji, a newly confirmed observation follows the existing version
history contract. Better extraction alone is not evidence of an author edit.
Historical preliminary UUIDs cannot be promoted by matching text or time after
their live node binding has been lost.

## Evidence and continuation boundary

The two fixtures are minimal anonymized real-shape before/after fragments.
Static browser tests reproduce the old raw-text difference and verify stable
semantic text, genuine spaces/newlines, ordering and actual edits. Dynamic
addressed tests separately check native copy, strict comparison, Store save,
repeat lookup, no extra versions and public reopen; actual edits must stop.
Synthetic tests do not establish success in MAX.

Independent review of the first correction found four remaining raw quote
comparisons in Reply ownership/missing-name/close checks. That SHA was not run
in MAX. All four now use the same semantic quote reader, without changing the
existing framing comparison, native ownership, panel identity or close checks.
Six additional complete synthetic Reply cases cover named/missing-name/wrong
emoji in both recovery modes: correct panels close, missing names can continue
after safe restoration, and an actual different emoji fails before close.

Only after independent review may the authorized addressed headless continuation
recheck the August window and remaining agreed windows/candidates. Existing
limits remain: 1800 seconds shared session, 80 copy calls, 12 explicit scrolls,
30000 ms shared operation budget, maximum three attempts. The checked September
seam and the full history traversal are not repeated. The existing DB, cutoff,
old diagnostics, profile and unresolved preliminary history are preserved.
The five historical deadline failures remain unexplained. Coverage remains
unknown; this correction is not proof of history continuity or completeness.

# Private evidence for addressed copy failures

Scope: observe existing copy/navigation/recovery operations, without changing
locators, identity acceptance, input, retries, parsing or time limits. The queue
of unfinished author/quote stages is built by public Store reads and the saved
failure ledger; successful stages are not queued. One address is visited once
per authorized job, with the existing three-attempt operation cap.

Copy evidence records the selected card's controls and `aria-controls` popup
before/after native input and immediately after the copy-item visibility wait,
including on error, before cleanup. Menu/dialog and actual Playwright exact-text
match counts are uncapped. Descriptors/HTML are bounded and explicitly marked
when truncated; a capped list must not be interpreted as an exhaustive census.
The observed NBSP label is matched using the same Playwright text rules.

Native event evidence includes trusted flags, pointer/button values, the actual
nearest input target and its operation-local physical token, plus the control
guard's error-state flags and the returned full key on successful copy. A
complete observed event cycle is diagnostic evidence, not permission to click
again. Missing events can mean interrupted propagation/capture rather than
absent input. Existing unknown-input and owned-popup guards remain authoritative.

Every inspected candidate records its returned full key (or explicit absence),
post-copy physical/field validation, expected-key comparison, error chain and
remaining budgets. A failed later candidate does not erase earlier evidence;
navigation appends these records even when no final lookup summary is reached.
Partial evidence does not become a successful lookup or bypass uniqueness.

Budget snapshots only read operation/attempt/recovery/session deadlines; they
never reset them or change Playwright defaults. Capture cost is measured and
counted. Copy snapshots and events are buffered until the existing operation
flush, keeping filesystem writes out of the input interval. Recovery records
whether it finished, whether it issued close input and its remaining pool.
Mandatory safety checks and three-attempt/session limits are unchanged.
Candidate/navigation JSON persistence remains inside the measured lookup wall
time; it is not subtracted or claimed to be free. Quote inspection also records
the exact own-author/text field counts behind an unresolved-fields result;
classification and permitted transitions do not change.

Capture skips authentication screens, stores no credential/input values, and
keeps all real IDs, popup fragments and full error chains outside Git. A failed
diagnostic adds an unavailable marker/note without masking the input exception.
Anonymized actual popover fixtures and synthetic state/error checks are distinct
from the subsequently authorized real run. Coverage remains unknown. Nothing
here claims to establish a historical timeout's cause or add unsupported quote
formats; a failed quote remains unfinished after the allowed attempts.


## Конкретный адресный отказ #47: запись после целого lookup

Сохранённые snapshots и ограниченный A/B показали: синхронные copy flush и navigation JSON/fsync расходовали общий attempt slice поиска двух одинаковых текстов. Тайм-ауты и общий deadline не повышаются. DOM и события захватываются в исходный момент, но существующая очередь диагностики удерживается на границе всего message_lookup; вложенные copy не сбрасывают её. Navigation summary сохраняется после bounded операции, все отложенные записи выполняются до возврата/закрытия браузера. Ошибка записи глобально прекращает workflow без повторного native ввода; первичная критическая ошибка сохраняется. Период действия измеряется отдельно от flush, session deadline не переносится.

В локальной navigation fixture исправлены role=menu и Escape semantics; прежняя plain-div модель оставляла старый copy item при recovery. Нельзя исправлять count2 через first()/nth() или выбирать сообщение по тексту. Требование двух свежих полных ключей и ровно двух copy calls в успешном scan сохранено. Это установленная причина конкретного synthetic отказа, не объяснение исторических реальных MAX deadline failures.

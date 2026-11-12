"""Derived view and writable session over an explicitly prepared demo copy."""
from dataclasses import replace

from .desktop_workspace import DesktopSession
from .saved_flights import classify, SavedFlight, SavedFlights, identity, message_clock, offset_value
from .storage.flight_decisions import checked_number, DecisionError


def project(messages, codes, decisions, *, ui_offset=None):
    base = classify(messages, codes, ui_offset=ui_offset)
    rows = {row.key: row for row in (*base.accepted, *base.clarification)}
    by_id = {r.id:r for r in messages}
    events = {d['id']:d for d in decisions['history']}
    for mid, state in decisions['states'].items():
        record = by_id.get(mid)
        if record is None or record.current_version.availability == 'deleted_confirmed':
            continue
        history = tuple(d for d in decisions['history'] if d['message_id']==mid)
        key = identity(record); row = rows.get(key)
        active = events.get(state['active_id'])
        if active is None:
            if row:
                rows[key] = replace(row, history=history)
            continue
        if row is None:
            _,day,time = message_clock(record.current_version,ui_offset)
            row = SavedFlight(record,(),(),None,day,time)
        correction = active['after']
        if record.current_version.revision != active['source_revision']:
            rows[key] = replace(row,reasons=tuple(dict.fromkeys(('decision_stale',*row.reasons))),
                                flight_date=None,correction=correction,history=history)
            continue
        try:
            checked = checked_number(record,active['number'],codes,ui_offset)
        except DecisionError as error:
            rows[key] = replace(row,reasons=('decision_invalid',),flight_date=None,
                                correction=correction,history=history,decision_note=str(error))
        else:
            rows[key] = replace(row,reasons=(),flight_date=checked.flight_date,
                                correction=correction,history=history)
    accepted = tuple(row for row in rows.values() if row.accepted)
    clarification = tuple(row for row in rows.values() if not row.accepted)
    # An active stale decision can retain a row that no longer has an own candidate.
    included_extra = len(rows)-len(base.accepted)-len(base.clarification)
    skipped = dict(base.not_included_reasons)
    for key in rows:
        if not any(r.key==key for r in (*base.accepted,*base.clarification)):
            reason = 'text_unavailable' if rows[key].record.current_version.text is None else 'no_candidate'
            skipped[reason] = skipped.get(reason,0)-1
    return SavedFlights(accepted,clarification,base.not_included-included_extra,{k:v for k,v in skipped.items() if v})


class CorrectionSession(DesktopSession):
    def __init__(self, workspace, *, ui_offset=None):
        offset_value(ui_offset)
        super().__init__(workspace)
        self.ui_offset = ui_offset
        if self.schema_version != 7:
            self.close()
            raise DecisionError('Для записи исправлений явно подготовьте отдельную копию v7.')

    def projection(self):
        messages = self.messages()
        return project(messages,[t.code for t in self.store.list_terminals()],self.store.flight_decision_snapshot(),ui_offset=self.ui_offset)

    def apply(self, entry, number, reason, operation_key):
        result = self.store.correct_flight(self._key(entry),number,reason=reason,operation_key=operation_key,
            source_revision=entry.record.current_version.revision,
            expected_decision=entry.correction['decision_id'] if entry.correction else None,
            ui_offset=self.ui_offset)
        return self.projection(),result

    def undo(self, entry, reason, operation_key):
        result = self.store.undo_flight_correction(self._key(entry),reason=reason,operation_key=operation_key,
            source_revision=entry.record.current_version.revision,
            expected_decision=entry.correction['decision_id'] if entry.correction else None)
        return self.projection(),result

    @staticmethod
    def _key(entry):
        from .storage import MessageKey
        return MessageKey(*entry.key)

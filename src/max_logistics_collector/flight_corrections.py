"""Derived view and writable session over an explicitly prepared demo copy."""
from dataclasses import replace

from .desktop_workspace import DesktopSession
from .saved_flights import classify, SavedFlight, SavedFlights, identity, message_clock, offset_value, candidate_fragments, flight_candidate_text
from .storage.flight_decisions import checked_number, DecisionError


def project(messages, codes, decisions, *, ui_offset=None, directory=None):
    base = classify(messages, codes, ui_offset=ui_offset)
    rows = {row.key: row for row in (*base.accepted, *base.clarification)}
    base_keys = set(rows)
    by_id = {record.id: record for record in messages}
    events = {event['id']: event for event in decisions['history']}
    for mid, state in decisions['states'].items():
        record = by_id.get(mid)
        if record is None:
            continue
        history = tuple(event for event in decisions['history'] if event['message_id']==mid)
        key = identity(record); row = rows.get(key)
        active = events.get(state['active_id'])
        if active is None:
            if row:
                rows[key] = replace(row, history=history)
            continue
        if row is None:
            _,day,time = message_clock(record.current_version,ui_offset)
            row = SavedFlight(record,candidate_fragments(flight_candidate_text(record.current_version), codes),(),None,day,time)
        is_excluded = active['kind']=='exclude'
        compatible = state.get('author_only_revisions', ())
        overlay = dict(correction=None if is_excluded else active['after'],
                       exclusion=active['after'] if is_excluded else None, history=history,
                       author_only_revisions=compatible)
        if (record.current_version.revision != active['source_revision'] and
                not (active['source_revision'] in compatible and record.current_version.revision in compatible)):
            rows[key] = replace(row,reasons=tuple(dict.fromkeys(('decision_stale',*row.reasons))),
                                flight_date=None,**overlay)
        elif is_excluded:
            rows[key] = replace(row,reasons=(),flight_date=None,**overlay)
        else:
            try:
                checked = checked_number(record,active['number'],codes,ui_offset)
            except DecisionError as error:
                rows[key] = replace(row,reasons=('decision_invalid',),flight_date=None,
                                    decision_note=str(error),**overlay)
            else:
                rows[key] = replace(row,reasons=(),flight_date=checked.flight_date,**overlay)
    if directory is not None:
        from .storage.directory import terminal_at
        from .saved_flights import STRICT
        for key,row in rows.items():
            if not row.accepted:continue
            match=STRICT.fullmatch(row.number_text)
            route=tuple(terminal_at(directory,match[name],row.flight_date) for name in ('departure','arrival')) if match else ()
            confirmed=bool(route) and all(t.confirmed for t in route)
            rows[key]=replace(row,route=route,organization_confirmed=confirmed,organization_note=
                'Историческая принадлежность подтверждена' if confirmed else
                'Принадлежность не определена; входит в общий итог, без распределения по регионам')
    excluded = tuple(row for row in rows.values() if row.exclusion and not row.reasons)
    accepted = tuple(row for row in rows.values() if row.accepted)
    clarification = tuple(row for row in rows.values() if row.reasons)
    # Retain stale manual decisions even if the new source has no own candidate.
    skipped = dict(base.not_included_reasons)
    extra = set(rows)-base_keys
    for key in extra:
        version = rows[key].record.current_version
        reason = ('deleted_confirmed' if version.availability=='deleted_confirmed' else
                  'text_unavailable' if version.text is None else 'no_candidate')
        skipped[reason] -= 1
    return SavedFlights(accepted,clarification,base.not_included-len(extra),
                        {key:value for key,value in skipped.items() if value},excluded)


def project_snapshot(state,*,ui_offset=None):
    return project(state.messages,state.terminal_codes,state.decisions,ui_offset=ui_offset,directory=state.directory)


class CorrectionSession(DesktopSession):
    def __init__(self, workspace, *, ui_offset=None):
        offset_value(ui_offset)
        super().__init__(workspace)
        self.ui_offset = ui_offset
        if self.schema_version not in (7,8,9,10,11):
            self.close()
            raise DecisionError('Для записи исправлений явно подготовьте отдельную копию v7/v8/v9/v10.')

    @property
    def can_exclude(self):
        return self.schema_version in (8,9,10,11)

    @staticmethod
    def _expected(entry):
        value = entry.correction or entry.exclusion
        return value['decision_id'] if value else None

    def saved_snapshot(self):
        from .refresh_state import with_backup_state
        return with_backup_state(self.store,self.store.saved_flight_snapshot())

    def projection(self):
        return project_snapshot(self.saved_snapshot(),ui_offset=self.ui_offset)

    @property
    def can_add_terminal(self):
        return self.schema_version in (10,11)

    def directory(self):
        return self.store.terminal_directory_snapshot()

    def add_terminal(self, **values):
        receipt=self.store.add_directory_terminal(**values)
        return self.projection(),receipt

    def manage_directory(self, **values):
        receipt=self.store.manage_directory(**values)
        return self.projection(),receipt

    def change_membership(self, **values):
        receipt=self.store.change_terminal_membership(**values)
        return self.projection(),receipt

    def author_suggestions(self):
        from .author_suggestions import unique_author_names
        return unique_author_names(self.store.author_names())

    def set_manual_author(self, entry, name):
        history = entry.record.manual_author_history
        self.store.set_manual_author(self._key(entry), name, expected_event=history[-1][0] if history else None)
        return self.projection()

    def number_suggestions(self, entry):
        from .saved_flights import STRICT

        state = self.saved_snapshot()
        codes = state.terminal_codes
        saved = classify(state.messages, codes, ui_offset=self.ui_offset).accepted
        suggestions = {}
        incomplete = []
        for fragment in entry.fragments:
            normalized = ''.join(fragment.split()).upper()
            try:
                checked_number(entry.record, normalized, codes, self.ui_offset)
            except DecisionError:
                matches = []
                for row in saved:
                    number = row.number_text
                    match = STRICT.fullmatch(number)
                    if match is None or number[:match.start('sequence')] != normalized:
                        continue
                    try:
                        checked = checked_number(entry.record, number, codes, self.ui_offset)
                    except DecisionError:
                        continue
                    if checked.flight_date == row.flight_date:
                        matches.append(number)
                for number in sorted(set(matches)):
                    suggestions.setdefault(number, 'Найден в сохранённых сообщениях')
                if not matches:
                    incomplete.append(normalized)
            else:
                suggestions[normalized] = 'Исправлено оформление' if fragment != normalized else 'Номер из сообщения'
        return tuple(suggestions.items()), tuple(dict.fromkeys(incomplete))

    def apply(self, entry, number, reason, operation_key):
        result = self.store.correct_flight(self._key(entry),number,reason=reason,operation_key=operation_key,
            source_revision=entry.record.current_version.revision,
            expected_decision=self._expected(entry),
            ui_offset=self.ui_offset)
        return self.projection(),result

    def undo(self, entry, reason, operation_key):
        result = self.store.undo_flight_correction(self._key(entry),reason=reason,operation_key=operation_key,
            source_revision=entry.record.current_version.revision,
            expected_decision=self._expected(entry))
        return self.projection(),result

    def exclude(self, entry, reason, operation_key):
        result = self.store.exclude_flight(self._key(entry),reason=reason,operation_key=operation_key,
            source_revision=entry.record.current_version.revision,
            expected_decision=self._expected(entry),ui_offset=self.ui_offset)
        return self.projection(),result

    def undo_exclusion(self, entry, reason, operation_key):
        result = self.store.undo_flight_exclusion(self._key(entry),reason=reason,operation_key=operation_key,
            source_revision=entry.record.current_version.revision,
            expected_decision=self._expected(entry))
        return self.projection(),result

    @staticmethod
    def _key(entry):
        from .storage import MessageKey
        return MessageKey(*entry.key)

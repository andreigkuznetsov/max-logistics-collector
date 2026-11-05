"""Чистое объединение принятого снимка по таблицам database.md."""

from dataclasses import asdict

from .models import _utc_text


def accepts_text(observation):
    """One rule for first insertion and merge; failed extraction stays in payload."""
    return (observation.text.state == 'complete'
            and observation.availability.reason_code != 'extraction_error')


def _time_fields(reading, prefix):
    return {prefix + '_' + name: getattr(reading, name)
            for name in ('raw', 'value', 'precision', 'zone')}


def _merge_time(snapshot, reading, conflicts):
    if reading is None or reading.precision == 'unknown':
        return
    old_precision = snapshot['message_time_precision']
    if old_precision == 'unknown':
        snapshot.update(_time_fields(reading, 'message_time'))
        return
    ranks = {'date': 1, 'minute': 2, 'second': 3}
    old_rank, new_rank = ranks[old_precision], ranks[reading.precision]
    old_zone, new_zone = snapshot['message_time_zone'], reading.zone
    length = min(len(snapshot['message_time_value']), len(reading.value))
    if (old_zone is not None and new_zone is not None and old_zone != new_zone
            or snapshot['message_time_value'][:length] != reading.value[:length]):
        conflicts.append('message_time_conflict')
        return
    if new_rank < old_rank:
        return
    if (old_zone is not None and new_zone is None
            or old_zone is None and not reading.same_context_confirmed):
        conflicts.append('message_time_ambiguous')
        return
    if new_rank > old_rank or old_zone is None and new_zone is not None:
        snapshot.update(_time_fields(reading, 'message_time'))


def merge_snapshot(current, observation, previous_event):
    """Вернуть новый снимок и диагностики; history lookup выполняет Store."""
    snapshot = dict(current)
    conflicts = []
    observed = _utc_text(observation.observed_at)
    if accepts_text(observation):
        if snapshot['text'] is not None and snapshot['text'] != observation.text.value:
            snapshot['last_content_change_detected_at'] = observed
        snapshot['text'] = observation.text.value
    author = observation.author
    if author is not None:
        if snapshot['author_name'] is None:
            snapshot.update(author_name=author.name, author_name_origin=author.origin)
        elif snapshot['author_name'] != author.name:
            conflicts.append('author_name_conflict')
    _merge_time(snapshot, observation.message_time, conflicts)
    state = observation.availability.state
    if state != 'not_in_selection' and not (
            state == 'unavailable' and snapshot['availability'] == 'deleted_confirmed'):
        snapshot['availability'] = state
    edit = observation.source_edit
    if edit is not None:
        if edit.event_key is None:
            conflicts.append('source_edit_unkeyed')
        elif previous_event is not None:
            # Сравнивается свидетельство первого принятого появления ключа,
            # а не последнее событие текущего снимка.
            if previous_event != asdict(edit):
                conflicts.append('source_edit_evidence_conflict')
        else:
            snapshot.update(source_edit_event_key=edit.event_key,
                            source_edit_evidence_raw=edit.raw,
                            last_source_edit_detected_at=observed)
            # Снимок хранит последнее известное время, а не обязательно время
            # нового события. Его неизвестная группа остаётся в payload.
            if edit.edited_time is not None and edit.edited_time.precision != 'unknown':
                snapshot.update(_time_fields(edit.edited_time, 'source_edited_at'))
    return snapshot, tuple(conflicts)

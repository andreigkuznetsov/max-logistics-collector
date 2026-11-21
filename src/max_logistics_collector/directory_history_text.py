"""Readable history from verified before/after catalog states."""
from datetime import datetime, timedelta, timezone


def period_label(start, end):
    def day(value):
        return datetime.fromisoformat(value).strftime('%d.%m.%Y')
    return ('С '+day(start) if start else 'С начала истории') + (
        ' до '+day(end)+' (не включая)' if end else '')


def _value(row):
    if row is None:
        return 'Записи ещё не было'
    fields = [row['name'], 'в архиве' if row['archived'] else 'действует']
    for key, title in (('country','страна'), ('region','регион')):
        if row.get(key):
            fields.append(title+' '+row[key])
    for period in row.get('periods', ()):
        names = [period[key] for key in ('country','region','division') if period[key]]
        if period['organization'] == 'unknown':
            names.append('принадлежность не определена')
        elif period['organization'] == 'region_direct':
            names.append('без дивизиона')
        fields.append(period_label(period['start'],period['end'])+' — '+', '.join(names))
    return ', '.join(fields)


def terminal_events(row):
    legacy = row.get('legacy_basis')
    if legacy:
        event = legacy['operation']
        request = event['request']
        region = legacy['regions'].get(request['region_code'], {})
        division = legacy['divisions'].get(request['division_code'], {})
        value = dict(name=request['name'], archived=False, periods=[
            dict(start=None, end=None, country=request['country'],
                 region=region.get('name'), division=division.get('name'),
                 organization=request['organization_state'])
        ])
        yield dict(event, display_change=(None, value), original_date=request['effective_from'])
    yield from row.get('history', ())


def history_lines(events):
    actions = {'add':'Добавление', 'edit':'Редактирование', 'archive':'Архивирование',
               'restore':'Восстановление', 'transfer':'Перевод с даты',
               'correct':'Исправление прежней принадлежности',
               'establish':'Установление принадлежности'}
    lines = ['', 'История изменений (время Москвы)']
    for event in events:
        if 'display_change' not in event:
            continue
        request = event['request']
        before, after = event['display_change']
        stamp = datetime.fromisoformat(event['recorded_at']).astimezone(timezone(timedelta(hours=3)))
        action = actions.get(request.get('mode'), 'Добавление')
        lines.extend(['', stamp.strftime('%d.%m.%Y %H:%M:%S')+' — '+action,
                      'Было: '+_value(before), 'Стало: '+_value(after),
                      'Причина: '+(request.get('reason') or 'не требовалась')])
        if event.get('original_date'):
            original = datetime.fromisoformat(event['original_date']).strftime('%d.%m.%Y')
            lines.append('При добавлении была указана дата '+original+
                         '. Действующие границы приведены выше.')
    if len(lines)==2:
        lines.append('Ручных изменений пока нет.')
    return lines

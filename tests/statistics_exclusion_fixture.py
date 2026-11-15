"""Synthetic service request and existing-format exclusion; no live MAX input."""
from pathlib import Path
from max_logistics_collector.desktop_workspace import create_copy,DesktopSession
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.storage import MessageObservation,TextReading,AuthorReading,MessageTimeReading
from tests.offline_fixture import populate,key,SCOPE,NOW
from tests.test_flight_corrections import entry,op

SERVICE_TEXT=('0711GOJMOI9\nПросьба прислать расписание прибытия автомобиля. '
              'Служебный запрос, не относится к качеству загрузки.')
LEGACY_REASON='Не является номером рейса - прежнее решение'


def prepare_workspace(root):
    root=Path(root);root.mkdir(parents=True,exist_ok=False)
    source=populate(root/'source.sqlite3');workspace=create_copy(source,root/'saved')
    with DesktopSession(workspace) as session:
        session.store.enable_flight_decisions(root/'before-v7.sqlite3')
        session.store.enable_flight_exclusions(root/'before-v8.sqlite3')
    with CorrectionSession(workspace) as session:
        run=session.store.start_run(SCOPE,'browser')
        session.store.observe(run,op(),MessageObservation(key('SERVICE'),NOW,TextReading('complete',SERVICE_TEXT),
            AuthorReading('Тестовый диспетчер','message_header'),
            MessageTimeReading('Синтетическое время','2026-11-07T09:10','minute','+03:00')))
        session.store.finish_run(run,'succeeded')
        session.exclude(entry(session,'YEAR'),LEGACY_REASON,op())
        session.store.enable_terminal_directory(root/'before-v9.sqlite3')
        session.store.enable_catalog_structure(root/'before-v10.sqlite3')
    return workspace

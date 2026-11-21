"""Independent, versioned source fixture; never derive source records from a DB."""
from importlib.resources import files
from datetime import datetime,UTC
import json
from hashlib import sha256


def chat_fixture():
    return json.loads(files('max_logistics_collector').joinpath('data/synthetic_chat_v1.json').read_text(encoding='utf8'))


def prepare_workspace(root, *, config=None, terminal_names=None, decision_reasons=None):
    from pathlib import Path
    from .private_files import private_directory
    from .storage import open_store
    from .managed import bootstrap_store,managed_open
    from .terminal_catalog import Terminal,CatalogSource
    from .refresh_sources import SyntheticSource
    from .desktop_workspace import create_copy,DesktopSession
    from .flight_corrections import CorrectionSession
    root=Path(root);private_directory(root,exclusive=True)
    config=chat_fixture() if config is None else config;source=SyntheticSource(config);database=root/'source.sqlite3'
    with open_store(database,create=True):pass
    sid=bootstrap_store(database,profile_dir=root/'source-control').storage_id
    with managed_open(sid,profile_dir=root/'source-control') as store:
        store.enable_reply_authors(root/'before-v1.sqlite3')
        store.enable_terminal_catalog(root/'before-v2.sqlite3')
        rows=tuple((i+2,Terminal(code,(terminal_names or {}).get(code,'Синтетический терминал '+code),None,None,'R',('Волжский округ' if terminal_names else 'Синтетический регион'))) for i,code in enumerate(('GOJ','MOI','LED','ROV','VGD')))
        source_hash=sha256(files('max_logistics_collector').joinpath('data/synthetic_chat_v1.json').read_bytes()).hexdigest()
        plan=store.preview_terminal_import(CatalogSource('synthetic_chat_v1.json',source_hash),rows)
        store.apply_terminal_import(plan,confirmation=plan.digest)
        store.enable_reply_relations(root/'before-v3.sqlite3')
        store.enable_cases(root/'before-v4.sqlite3')
        run=store.start_run(source.scope,'browser')
        for record in config['messages']:store.observe(run,'fixture-'+record['id'],source.observation(record,datetime.now(UTC)))
        # A preloaded DB is not proof that any requested interval was refreshed.
        store.finish_run(run,'succeeded')
    workspace=create_copy(database,root/'saved')
    with DesktopSession(workspace) as session:
        session.store.enable_flight_decisions(root/'before-v7.sqlite3')
        session.store.enable_flight_exclusions(root/'before-v8.sqlite3')
        session.store.enable_terminal_directory(root/'before-v9.sqlite3')
        session.store.enable_catalog_structure(root/'before-v10.sqlite3')
    with CorrectionSession(workspace,ui_offset='+03:00') as session:
        row=next(r for r in session.projection().clarification if r.record.source_message_id=='CORRECTED')
        session.apply(row,'0711GOJMOI5',(decision_reasons or {}).get('flight','Синтетическая ручная проверка номера'),'00000000-0000-4000-8000-000000001191')
        row=next(r for r in session.projection().accepted if r.record.source_message_id=='EXCLUDED')
        session.exclude(row,'Служебный запрос не относится к некачественной загрузке','00000000-0000-4000-8000-000000001192')
    (workspace/'refresh-source.json').write_text(json.dumps(config,ensure_ascii=False,indent=2),encoding='utf8')
    return workspace

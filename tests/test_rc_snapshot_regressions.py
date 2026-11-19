"""Регрессии релизного аудита: единый срез и безопасный контракт отказа."""
import json
import pytest
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.offline_snapshot import read_saved
from tests.test_terminal_structure import structure_copy
from tests.test_terminal_directory import directory_copy
from tests.test_flight_exclusions import exclusion_copy
from tests.test_flight_corrections import editable
from tests.offline_fixture import SCOPE


@pytest.mark.parametrize('published', (False, True))
def test_backup_metadata_uses_detached_runs_not_a_later_commit(structure_copy, monkeypatch, published):
    import max_logistics_collector.refresh_state as refresh
    original = refresh.with_backup_state
    with CorrectionSession(structure_copy) as session:
        if published:
            from max_logistics_collector.collection_workflow import CollectionSession
            CollectionSession(session.store).retry_backup()
        before = session.saved_snapshot()
        later = []
        def after_commit(store, snapshot):
            # The SQL snapshot is detached. A later commit must not leak into its metadata.
            run = store.start_run(SCOPE, 'browser')
            store.finish_run(run, 'succeeded')
            later.append(run)
            return original(store, snapshot)
        with monkeypatch.context() as patch:
            patch.setattr(refresh, 'with_backup_state', after_commit)
            detached = session.saved_snapshot()
        assert detached == before
        fresh = session.saved_snapshot()
        assert fresh.collection_runs[-1].id == later[0]
        assert later[0] in fresh.collection_backup['unbacked_run_ids']
        assert later[0] not in detached.collection_backup['unbacked_run_ids']


def test_reader_rejects_mismatched_identity_before_managed_open(structure_copy, monkeypatch):
    import max_logistics_collector.offline_snapshot as reader
    path = structure_copy/'workspace.json'
    data = json.loads(path.read_text(encoding='utf8'))
    data['storage_id'] = '00000000-0000-0000-0000-000000000000'
    path.write_text(json.dumps(data), encoding='utf8')
    database = structure_copy/'messages.sqlite3'
    before = database.read_bytes()
    def forbidden(*args, **kwargs):
        pytest.fail('managed_open must not receive mismatched identity')
    monkeypatch.setattr(reader, 'managed_open', forbidden)
    with pytest.raises(ValueError, match='^registration_outside_offline_workspace$'):
        read_saved(structure_copy)
    assert database.read_bytes() == before

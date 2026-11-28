from dataclasses import asdict, replace
import json
from uuid import uuid4

import pytest

from max_logistics_collector.backup_dialog import inspect_backups, restore_selected
from max_logistics_collector.desktop_workspace import DesktopSession
from max_logistics_collector.message_refresh import execute
from max_logistics_collector.network_read.observer import parse, token
from max_logistics_collector.network_read.source import PassiveSource, PERIOD
from max_logistics_collector.storage import MessageKey
from max_logistics_collector.synthetic_demo import prepare_workspace


@pytest.mark.parametrize('legacy', [False, True], ids=['different-sqlite', 'legacy-sidecar'])
def test_restore_does_not_reuse_sender_metadata(tmp_path, legacy):
    workspace = prepare_workspace(tmp_path / 'w')
    with DesktopSession(workspace) as session:
        session.store.enable_manual_authors(tmp_path / 'v10.sqlite3')

    stamp = int(PERIOD.requested_from.timestamp() * 1000) + 1000
    original = parse(dict(id=73, time=stamp, sender=11, text='Original text', attaches=[]))
    key = MessageKey('max', 'max_link', '42', token(73))
    sidecar = workspace / 'passive-network-private.json'

    def collect(message):
        source = PassiveSource(workspace, '42', lambda *_: ([[message]], None, 0), selectable=True)
        return execute(workspace, source, PERIOD)

    def saved_message(session):
        return next(row for row in session.store.saved_flight_snapshot().messages
                    if (row.source_system, row.identity_namespace, row.chat_id, row.source_message_id)
                    == ('max', 'max_link', '42', token(73)))

    assert collect(original).message_counts == {'inserted': 1}
    with DesktopSession(workspace) as session:
        assert session.schema_version == 11
        session.store.set_manual_author(key, 'Manual name', expected_event=None)
        before = saved_message(session)
        assert before.current_version.text == original.text
        assert before.current_version.author_name is None
        assert before.effective_author_name == 'Manual name'
        assert before.manual_author_history
        previous_path = session.active_database
        identity = session.store.storage_identity()
        descriptor = asdict(session.store._owner._descriptor)
        backup_id = str(uuid4())
        session.store.publish_backup(backup_id)
        _, choices = inspect_backups(session.store)
        choice = next(choice for choice in choices if choice.backup_id == backup_id)
        assert choice.verified

    old_metadata = json.loads(sidecar.read_bytes())
    assert old_metadata['database']['file_id'] == identity['active']['file_id']
    assert old_metadata['database']['storage_id'] == identity['storage_id']
    assert old_metadata['messages'][token(73)]['sender'] == 11
    old_metadata['messages'][token(73)]['sender'] = 99
    stale = json.dumps(old_metadata['messages'] if legacy else old_metadata).encode('utf8')
    sidecar.write_bytes(stale)

    assert restore_selected(workspace, identity['storage_id'], previous_path, choice, descriptor,
                            migrate=descriptor['format'] == 1,
                            confirm_cancel=lambda: False) == 'restored'
    assert sidecar.read_bytes() == stale
    with DesktopSession(workspace) as restored:
        assert restored.active_database != previous_path
        restored_identity = restored.store.storage_identity()
        assert restored_identity['storage_id'] == identity['storage_id']
        assert restored_identity['active']['file_id'] != identity['active']['file_id']
        assert saved_message(restored) == before

    def assert_saved_content(session):
        after = saved_message(session)
        assert after.current_version == before.current_version
        assert after.effective_author_name == before.effective_author_name
        assert after.manual_author_history == before.manual_author_history

    for sender, name in [(11, 'Known profile'), (99, 'Foreign profile')]:
        incoming = replace(original, sender=sender, name=name,
                           name_source='max_contact_browser_cache')
        result = collect(incoming)
        assert result.stop_reason == 'coverage_not_confirmed' and not result.checked
        assert result.message_counts == {'no_change': 1}
        assert result.source_details['quarantined'] == 0
        assert result.source_details['sender_unverified'] == 1
        assert sidecar.read_bytes() == stale
        with DesktopSession(workspace) as reopened:
            assert_saved_content(reopened)

    assert collect(replace(original, mid=74)).message_counts == {'inserted': 1}
    metadata = json.loads(sidecar.read_bytes())
    assert metadata['database']['file_id'] == restored_identity['active']['file_id']
    assert set(metadata['messages']) == {token(74)}
    assert metadata['messages'][token(74)]['sender'] == 11
    with DesktopSession(workspace) as reopened:
        assert_saved_content(reopened)
        new_key = MessageKey('max', 'max_link', '42', token(74))
        assert reopened.store.get_message(new_key).current_version.text == original.text


def test_cancelled_restore_keeps_sender_metadata_for_original_sqlite(tmp_path, monkeypatch):
    from max_logistics_collector import restore_activation

    workspace = prepare_workspace(tmp_path / 'w')
    stamp = int(PERIOD.requested_from.timestamp() * 1000) + 1000
    original = parse(dict(id=73, time=stamp, sender=11, text='Original text', attaches=[]))
    key = MessageKey('max', 'max_link', '42', token(73))

    def collect(message):
        source = PassiveSource(workspace, '42', lambda *_: ([[message]], None, 0), selectable=True)
        return execute(workspace, source, PERIOD)

    assert collect(original).message_counts == {'inserted': 1}
    with DesktopSession(workspace) as session:
        identity = session.store.storage_identity()
        descriptor = asdict(session.store._owner._descriptor)
        previous_path = session.active_database
        backup_id = str(uuid4())
        session.store.publish_backup(backup_id)
        _, choices = inspect_backups(session.store)
        choice = next(choice for choice in choices if choice.backup_id == backup_id)
        assert choice.verified

    publish = restore_activation._publish

    def lose_pending_response(owner, new, previous):
        publish(owner, new, previous)
        if new.phase == 'switch_pending':
            raise OSError('Synthetic lost response after pending registration')

    with monkeypatch.context() as fault:
        fault.setattr(restore_activation, '_publish', lose_pending_response)
        assert restore_selected(workspace, identity['storage_id'], previous_path, choice, descriptor,
                                migrate=descriptor['format'] == 1,
                                confirm_cancel=lambda: True) == 'unchanged'

    with DesktopSession(workspace) as reopened:
        current = reopened.store.storage_identity()
        assert current['active'] == identity['active']
        assert current['generation'] > identity['generation']

    matching = replace(original, name='Known profile', name_source='max_contact_browser_cache')
    result = collect(matching)
    assert result.message_counts == {'updated': 1}
    assert result.source_details['sender_unverified'] == 0
    with DesktopSession(workspace) as reopened:
        assert reopened.store.get_message(key).current_version.author_name == 'Known profile'

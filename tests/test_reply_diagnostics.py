"""Private diagnostic persistence with a legacy-length Windows pathname."""
import errno
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from max_logistics_collector.private_files import private_directory
from max_logistics_collector.reply_diagnostics import ReplyDiagnostics


@pytest.mark.skipif(os.name != 'nt', reason='Windows private diagnostics')
def test_flush_buffered_copy_snapshot_beyond_max_path(tmp_path, monkeypatch):
    directory = tmp_path / ('a' * (195 - len(str(tmp_path)) - 1))
    private_directory(directory, exclusive=True)
    diagnostics = ReplyDiagnostics(directory)
    diagnostics.copy_active = True
    page = SimpleNamespace(evaluate=lambda *_: False)
    node = SimpleNamespace(evaluate=lambda *_: {'copy_texts': [], 'target_connected': True})
    token = '00000000-0000-4000-8000-000000000001'
    diagnostics.copy_state('after_context_click', page, node, token=token)
    diagnostics.event('copy_complete')
    diagnostics.copy_active = False

    assert len(diagnostics.pending) == 1
    name, _ = diagnostics.pending[0]
    assert len(str(directory / name)) > 259
    original_open = Path.open

    def emulate_legacy_windows(path, *args, **kwargs):
        # Make the regression visible even on hosts with long paths enabled.
        if path.name == name and len(str(path)) > 259 and not str(path).startswith('\\\\?\\'):
            raise FileNotFoundError(errno.ENOENT, 'legacy Windows path limit')
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'open', emulate_legacy_windows)
    diagnostics.flush()

    expected = Path('\\\\?\\' + str(directory)) / name
    result = json.loads(expected.read_text(encoding='utf-8'))
    assert result['stage'] == 'after_context_click'
    assert result['token'] == token and result['target_connected']
    event = json.loads((directory / 'events.jsonl').read_text(encoding='utf-8'))
    assert event['stage'] == 'copy_complete'
    assert not diagnostics.pending and not diagnostics.events


@pytest.mark.parametrize('initial_failure', [False, True])
def test_deferred_persistence_retains_both_faults(tmp_path, monkeypatch, initial_failure):
    from playwright.sync_api import TimeoutError
    from max_logistics_collector.diagnostic_file import diagnostic_output
    from max_logistics_collector.refresh_process import outcome
    from max_logistics_collector.support_details import exception_record
    from max_logistics_collector.ui_recovery import UIUnsafe, recoverable

    directory = tmp_path / 'diagnostics'
    private_directory(directory, exclusive=True)
    diagnostics = ReplyDiagnostics(directory)
    path = tmp_path / 'missing' / 'synthetic.json'

    def flush():
        with diagnostic_output(path, 'x') as stream:
            stream.write('unused')

    monkeypatch.setattr(diagnostics, 'flush', flush)
    with pytest.raises(UIUnsafe, match='diagnostic_persistence_unconfirmed') as raised:
        with diagnostics.deferred_writes():
            if initial_failure:
                raise TimeoutError('DO_NOT_EXPORT')

    failure = raised.value
    assert not recoverable(failure) and not outcome(failure)['retryable']
    record = exception_record(failure)
    assert record['type'] == ('TimeoutError' if initial_failure else 'UIUnsafe')
    secondary, = record['secondary_diagnostic_errors']
    assert secondary['type'] == 'FileNotFoundError'
    assert secondary['diagnostic_file']['parent_is_directory'] is False
    assert secondary['diagnostic_file']['errno'] == errno.ENOENT
    assert 'DO_NOT_EXPORT' not in json.dumps(record) and str(path) not in json.dumps(record)


def test_buffered_copy_persistence_fault_disallows_retry(tmp_path):
    from playwright.sync_api import TimeoutError
    from max_logistics_collector.reply_diagnostics import BufferedCopyMixin
    from max_logistics_collector.ui_recovery import recoverable

    class Browser:
        def _copy_key(self, _node):
            raise TimeoutError('synthetic first copy')

    directory = tmp_path / 'diagnostics'
    private_directory(directory, exclusive=True)

    class Adapter(BufferedCopyMixin, Browser):
        diagnostics = ReplyDiagnostics(directory)

    adapter = Adapter()
    adapter.diagnostics.directory = tmp_path / 'missing'
    adapter.diagnostics.pending.append(('copy-state-synthetic.json', '{}'))
    with pytest.raises(TimeoutError) as raised:
        adapter._copy_key(None)
    assert not recoverable(raised.value)
    secondary, = raised.value.diagnostic_failures
    assert type(secondary) is FileNotFoundError

def test_direct_diagnostic_write_timeout_is_not_retryable(tmp_path, monkeypatch):
    from max_logistics_collector.diagnostic_file import diagnostic_output
    from max_logistics_collector.refresh_process import outcome

    original_open = Path.open
    path = tmp_path / 'synthetic-events.jsonl'

    def timeout(output, *args, **kwargs):
        if output == path:
            raise TimeoutError(errno.ETIMEDOUT, 'synthetic storage timeout')
        return original_open(output, *args, **kwargs)

    monkeypatch.setattr(Path, 'open', timeout)
    with pytest.raises(TimeoutError) as raised:
        with diagnostic_output(path, 'a'):
            pass
    assert raised.value.diagnostic_file['parent_is_directory'] is True
    assert not outcome(raised.value)['retryable']

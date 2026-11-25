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


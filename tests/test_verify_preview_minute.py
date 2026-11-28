from contextlib import contextmanager
from types import SimpleNamespace
import json

import pytest

from max_logistics_collector.message_refresh import Batch
from tools.verify_preview_minute import END, START, run_minute


@pytest.mark.parametrize('missing', [None, 'coverage', 'skip', 'errors'])
def test_minute_gate_requires_coverage_without_skips(tmp_path, missing):
    events = tmp_path/'reports/refresh-supervised-local/browser-01/events.jsonl'
    events.parent.mkdir(parents=True)
    events.write_text(json.dumps(dict(stage='read_window_rescan',
                        reason='media_preview_materialized',private='PRIVATE_CANARY'))+'\n',encoding='utf8')

    class Source:
        root = tmp_path
        stop_reason = None

        @contextmanager
        def open(self, period, cancel, progress):
            assert period.requested_from.isoformat().startswith('2026-11-23T11:06:00')
            assert period.requested_to.isoformat().startswith('2026-11-23T11:07:00')
            obs = SimpleNamespace(key='MSG-PRIVATE-CANARY')
            yield iter((Batch(observations=(obs,obs),
                              checked=() if missing=='coverage' else ((period.requested_from,period.requested_to),),
                              card_problems=({'id':'CARD-PRIVATE-CANARY','identity':'confirmed','result':'skipped'},)
                                if missing=='skip' else (),
                              errors=('OTHER-PRIVATE-CANARY',) if missing=='errors' else ()),))
    assert START.endswith('14:06:00+03:00') and END.endswith('14:07:00+03:00')
    result=run_minute(Source())
    assert result['period_fully_checked'] is (missing is None)
    assert result['unique_messages']==1 and result['repeated_observations']==1
    assert result['preview_reenumerations']==1 and 'PRIVATE-CANARY' not in json.dumps(result)

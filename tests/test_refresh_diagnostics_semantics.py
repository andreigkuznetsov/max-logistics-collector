"""Counters have two explicit units; tests use only synthetic Store data."""
from pathlib import Path
from dataclasses import replace
import math
import pytest
from tests.test_message_refresh import saved,Script,obs,P
from max_logistics_collector.message_refresh import execute,Batch
from max_logistics_collector import support_export as support
from max_logistics_collector.support_details import safe_attempt


def test_four_attempt_equivalent_replays_keep_unique_and_observation_counts_distinct(saved):
    execute(saved,Script([Batch(tuple(obs('READ-'+str(i)) for i in range(7)),((P.requested_from,P.requested_to),))]),P)
    repeated=tuple(obs('READ-'+str(i)) for i in range(15))
    progress=[]
    result=execute(saved,Script([Batch(repeated) for _ in range(4)]),P,progress=progress.append)
    assert result.status=='incomplete' and not result.checked
    assert result.counts=={'no_change':52,'inserted':8}
    assert result.message_counts=={'no_change':7,'inserted':8} and result.messages_read==15
    records,missing=support.read(saved);assert not missing
    record=records[-1]
    assert record['diagnostic_version']==3
    assert record['counts']==record['observation_counts']==result.counts
    assert record['observations_total']==60
    assert record['message_counts']==result.message_counts
    assert record['counts_scope']=='committed_observations'
    assert record['message_counts_scope']=='unique_read_messages_per_operation'
    assert record['message_counts_unavailable'] is None
    reads=[v for v in progress if v['stage']=='Чтение и проверка истории']
    assert len(reads)==4 and reads[-1]['message_counts']==result.message_counts
    assert reads[-1]['messages_read']==15
    assert support._record(record)==record


def test_legacy_observation_count_does_not_invent_unique_outcomes():
    from uuid import uuid4
    value=dict(operation=str(uuid4()),time='2026-11-20T00:00:00Z',status='cancelled',
               counts=dict(no_change=52,inserted=8),messages_read=15,diagnostic_version=2)
    record=support._record(value)
    assert record['observations_total']==60 and record['messages_read']==15
    assert record['message_counts'] is None and record['message_counts_unavailable']=='not_recorded'
    assert support._record(record)==record


@pytest.mark.parametrize('elapsed',[float('nan'),float('inf'),-1,True,'PRIVATE_PATH',7*24*3600])
def test_attempt_duration_is_strictly_numeric_finite_and_bounded(elapsed):
    value=safe_attempt(dict(number=1,stage='period_reading',reason='reading_not_advancing',elapsed_s=elapsed))
    assert value['elapsed_s'] is None and value['elapsed_s_unavailable']=='not_recorded'
    assert 'PRIVATE_PATH' not in str(value)


def test_duration_survives_restart_reprojection_without_inventing_old_timing():
    current=safe_attempt(dict(stage='period_reading',reason='reading_not_advancing',elapsed_s=250.7289725))
    assert current['elapsed_s']==250.729 and current['elapsed_s_unavailable'] is None
    assert safe_attempt(current)==current
    assert safe_attempt(dict(stage='period_reading',reason='cancelled'))['elapsed_s'] is None

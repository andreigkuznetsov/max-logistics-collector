"""Real-shape anonymized control HTML; semantic evidence, not CSS alone."""
from pathlib import Path
import json
import pytest
from max_logistics_collector.service_events import classify_control

FIXTURES=json.loads((Path(__file__).parent/'fixtures/service_events.json').read_text(encoding='utf-8'))

@pytest.mark.parametrize('event',list(FIXTURES))
def test_observed_action_and_shape(event):
    result=classify_control(FIXTURES[event])
    assert result['kind']=='service_event' and result['event_type']==event
    assert result['identity']=='unconfirmed_event_observation'
    assert 'source_message_id' not in result
    assert len(result['evidence_sha256'])==64
    if event=='members_added':assert result['participant_displays']==['Member A','Member B','Member C','Member D']

@pytest.mark.parametrize('change',[
    lambda s:s.replace('messageWrapper--control','ordinary'),
    lambda s:s.replace('presentation','article'),
    lambda s:s.replace('class="message"','class="bubble"'),
    lambda s:s.replace('class="container">','class="container">unexpected text'),
    lambda s:s[:-6],
    lambda s:s.replace('class="message">','class="message"><span>Unknown wrapper</span>'),
])
def test_class_only_truncated_or_unexpected_content_stays_unknown(change):
    assert classify_control(change(FIXTURES['member_left']))['kind']=='unknown'

def test_user_body_containing_event_words_is_not_a_service_event():
    assert classify_control('<div class="messageWrapper"><div class="bubble"><div class="text">Member A left</div></div></div>')['kind']=='unknown'

def test_evidence_hash_does_not_deduplicate_observations():
    first=classify_control(FIXTURES['member_joined']);second=classify_control(FIXTURES['member_joined'])
    assert first==second and first['identity']=='unconfirmed_event_observation'
"""Bounded graph scalability, including the previous 1000-node failure."""
from types import SimpleNamespace as NS
import pytest
from max_logistics_collector.reply_reporting import snapshot_relations
from max_logistics_collector.message_register import RegisterError
from max_logistics_collector.storage import MessageKey

def key(number):return MessageKey('max','max_link','TEST',str(number))

class EmptyReader:
    def get_reply_relation(self,k):return None
    def list_reply_observations(self,k):return ()
    def list_reply_versions(self,k):return ()
    def get_message(self,k):return None

@pytest.mark.parametrize('count',[1000,1001,10000])
def test_explicit_full_scope_graph_budget(count):
    keys=tuple(key(i) for i in range(count))
    result=snapshot_relations(EmptyReader(),keys,max_nodes=max(1000,2*count))
    assert set(result['records'])==set(keys) and len(result['observations'])==count

def test_legacy_defensive_limit_remains_explicit():
    with pytest.raises(RegisterError,match='reply_graph_limit'):
        snapshot_relations(EmptyReader(),tuple(key(i) for i in range(1001)))

def test_external_sources_and_cycles_are_bounded():
    class Reader(EmptyReader):
        def get_reply_relation(self,k):
            n=int(k.source_message_id)
            if n<1001:return NS(current=NS(source=key(n+1001)))
            return None
    keys=tuple(key(i) for i in range(1001))
    result=snapshot_relations(Reader(),keys,max_nodes=2002)
    assert len(result['records'])==2002 and len(result['contexts'])==1001
    with pytest.raises(RegisterError,match='reply_graph_limit'):snapshot_relations(Reader(),keys,max_nodes=2001)
    class Cycle(EmptyReader):
        def get_reply_relation(self,k):return NS(current=NS(source=key(1-int(k.source_message_id))))
    assert len(snapshot_relations(Cycle(),(key(0),),max_nodes=2)['records'])==2

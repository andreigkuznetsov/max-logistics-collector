"""An unobserved native trigger is unknown, never permission for blind retry."""
import pytest
from tests.test_full_history import setup
from tests.test_history_reply import scenario
from tests.test_preliminary_links import local,collect


@pytest.mark.parametrize('block_all',[False,True])
def test_recovery_unwitnessed_trigger_stops_after_one_input(setup,block_all):
    with local(setup,recovery=True) as (adapter,handler,store,run,root,progress):
        adapter.page.evaluate("""blockAll=>{
          window.unwitnessedInputs=0;
          for(const type of (blockAll?['pointerdown','pointerup','click']:['click']))document.addEventListener(type,e=>{
            if(e.target.closest('[data-key=SOURCE] .messageControls')){
              if(type===(blockAll?'pointerdown':'click'))window.unwitnessedInputs++;
              e.preventDefault();e.stopImmediatePropagation();
            }
          },true);
        }""",block_all)
        error=None
        try:collect(adapter,store,run)
        except Exception as caught:error=caught
        assert adapter.page.evaluate('window.unwitnessedInputs')==1, {'error':str(error),'pending':handler.journal.pending()}
        assert error is not None
        assert not handler.journal.pending()
        assert {o.source_message_id for o in store.list_run_observations(run)}=={'REPLY'}

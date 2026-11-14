"""Backend regressions; remain collectable without the optional desktop dependency."""
import pytest
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.terminal_catalog import CatalogError
from tests.test_directory_editor import manage
from tests.test_terminal_structure import structure_copy
from tests.test_terminal_directory import directory_copy
from tests.test_flight_exclusions import exclusion_copy
from tests.test_flight_corrections import editable,op



EXPECTED='Нельзя архивировать: есть активные зависимости - регион TEST-REG, дивизион TEST-DIV, терминал Z99'


def acceptance_chain(s):
    manage(s,'country','add','ZZ',dict(name='Synthetic country'))
    manage(s,'region','add','TEST-REG',dict(name='Synthetic region',country_ref='ZZ'))
    manage(s,'division','add','TEST-DIV',dict(name='Synthetic division',region_code='TEST-REG'))
    s.add_terminal(operation_key=op(),code='Z99',name='Synthetic terminal',country_ref='ZZ',
        organization_state='division',region_code='TEST-REG',division_code='TEST-DIV')


def test_archive_country_lists_all_active_dependencies(structure_copy):
    with CorrectionSession(structure_copy) as s:
        acceptance_chain(s);before=s.directory()
        with pytest.raises(CatalogError) as caught:manage(s,'country','archive','ZZ')
        assert str(caught.value)==EXPECTED
        assert s.directory()==before


def test_dependencies_direct_indirect_periods_archive_and_no_duplicates(structure_copy):
    from copy import deepcopy
    from max_logistics_collector.storage.structure import state_at,_validate_state
    from max_logistics_collector.storage.directory_editor import dependencies
    with CorrectionSession(structure_copy) as s:
        acceptance_chain(s);before=s.directory();state=state_at(s.store)[0]
        original=state['terminals']['Z99']
        for code in ('C97','D98','E98','A98'):
            state['terminals'][code]=dict(deepcopy(original),code=code)
        direct=state['terminals']['C97'];direct['country_ref']=None;direct['source']='import'
        direct['periods'][0].update(organization_state='region_direct',division_code=None)
        future=state['terminals']['D98'];future['periods'][0]['end']='2026-11-20'
        future['periods'].append(dict(deepcopy(original['periods'][0]),id=2,start='2026-11-20'))
        expired=state['terminals']['E98'];expired['periods'][0]['end']='2026-11-10'
        expired['periods'].append(dict(id=2,start='2026-11-10',end=None,country_ref='BY',organization_state='region_direct',region_code='BY1',division_code=None))
        state['terminals']['A98']['archived']=True;_validate_state(state)
        result=dependencies(state,'country','ZZ','2026-11-14')
        assert result==['регион TEST-REG','дивизион TEST-DIV','терминал C97','терминал D98','терминал Z99']
        assert dependencies(state,'region','TEST-REG','2026-11-14')==result[1:]
        assert len(result)==len(set(result))
        historic=dependencies(state,'region','TEST-REG','2026-11-14',historical=True)
        assert 'терминал A98' in historic and 'терминал E98' in historic
        assert s.directory()==before

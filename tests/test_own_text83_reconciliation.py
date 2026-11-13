"""Only exact independently reviewed pre-native bootstrap proof may admit retry."""
from pathlib import Path
from types import SimpleNamespace
from copy import deepcopy
import pytest
import own_text83 as task
from tests.test_own_text83 import key,rows

ERROR="'NoneType' object has no attribute 'copy_active' and no __dict__ for setting new attributes"
OLD='4769afdba177cfea52a5a33137910da741f6fa4c'
NEW='a'*40


@pytest.fixture
def evidence(tmp_path):
    from max_logistics_collector.private_files import private_directory
    root=tmp_path/'proof';private_directory(root,exclusive=True)
    out=root/'sessions'/'synthetic-session';out.mkdir(parents=True);(out/'diagnostics').mkdir()
    writer=task.core.Writer(root)
    report=dict(runtime_sha=OLD,queue_sha256='hash',status='stopped',safe_to_resume=False,browser_closed=True,sources_unchanged=True,source_profile_unchanged=True,headless=True,processed=0,read=0,error_notes=[],error_type='AttributeError',error=ERROR)
    nav=dict(actions=['goto'],confirmed=False,message_confirmed=False,expected_message_id='0',error_type='AttributeError',error=ERROR,candidate_results=[dict(expected_key=key(0),obtained_key=None,identity_checks_passed=False,matches_expected=False,error_chain=[dict(type='AttributeError',message=ERROR)])])
    watch=dict(runtime_sha=OLD,queue_sha256='hash',exit_code=1)
    task.core.Writer(out).write('report.json',report);task.core.Writer(out/'diagnostics').write('00001-navigation.json',nav)
    name='watch-'+('a'*32)+'.json';writer.write(name,watch)
    proof=dict(classification='diagnostics_missing_before_native',session_id='synthetic-session',previous_runtime_sha=OLD,approved_runtime_sha=NEW,queue_sha256='hash',reviewer='independent-test-reviewer',independent_review_url='https://github.com/andreigkuznetsov/max-logistics-collector/pull/1#issuecomment-1',watch_name=name,report_sha256=task.core.digest(out/'report.json'),navigation_sha256=task.core.digest(out/'diagnostics'/'00001-navigation.json'),watch_sha256=task.core.digest(root/name))
    writer.write('reconciliation.json',proof);(root/'records').mkdir();ledger=task.Ledger(root,rows(),'hash')
    return root,dict(session_id='synthetic-session'),ledger,root/'reconciliation.json',proof,report,nav,watch


def test_exact_reviewed_bootstrap_proof_keeps_old_false_report(evidence):
    root,previous,ledger,path,*rest=evidence;before=(root/'sessions'/'synthetic-session'/'report.json').read_bytes()
    assert task.reconcile_preinput(root,previous,ledger,path,NEW)['previous_session']=='synthetic-session'
    assert (root/'sessions'/'synthetic-session'/'report.json').read_bytes()==before


@pytest.mark.parametrize('change',['no_proof','new_sha','old_sha','review_url','nonzero_read','wrong_error','source_change','notes','finalization','hard_stop','candidate_key','obtained_key','extra_action','extra_candidate','nonempty_ledger','digest'])
def test_other_unsafe_or_changed_evidence_never_admitted(evidence,change):
    root,previous,ledger,path,proof,report,nav,watch=evidence;out=root/'sessions'/'synthetic-session'
    if change=='no_proof':path=None
    elif change=='new_sha':proof['approved_runtime_sha']='b'*40
    elif change=='old_sha':report['runtime_sha']='b'*40
    elif change=='review_url':proof['independent_review_url']=''
    elif change=='nonzero_read':report['read']=1
    elif change=='wrong_error':report['error_type']='UIUnsafe'
    elif change=='source_change':report['sources_unchanged']=False
    elif change=='notes':report['error_notes']=['unconfirmed input']
    elif change=='finalization':report['finalization_error']='failed close'
    elif change=='hard_stop':watch['hard_stop']=True
    elif change=='candidate_key':nav['candidate_results'][0]['expected_key']=key(1)
    elif change=='obtained_key':nav['candidate_results'][0]['obtained_key']=key(0)
    elif change=='extra_action':nav['actions'].append('controls_click')
    elif change=='extra_candidate':nav['candidate_results'].append(deepcopy(nav['candidate_results'][0]))
    elif change=='nonempty_ledger':ledger.results['some_result']={}
    elif change=='digest':proof['report_sha256']='changed'
    if path is not None:
        task.core.Writer(out).write('report.json',report);task.core.Writer(out/'diagnostics').write('00001-navigation.json',nav);task.core.Writer(root).write(proof['watch_name'],watch)
        if change!='digest':
            proof['report_sha256']=task.core.digest(out/'report.json');proof['navigation_sha256']=task.core.digest(out/'diagnostics'/'00001-navigation.json');proof['watch_sha256']=task.core.digest(root/proof['watch_name'])
        task.core.Writer(root).write(path.name,proof)
    with pytest.raises(task.core.Stop):task.reconcile_preinput(root,previous,ledger,path,NEW)

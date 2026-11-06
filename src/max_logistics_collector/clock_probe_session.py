"""One authorized clock-only browser experiment, no Store and no collection runs."""
from dataclasses import replace
import json
import os
from pathlib import Path
import time
from uuid import uuid4

from .access import session_gate
from .chat_navigation import ChatNavigator
from .experiment import ExperimentError,_Parser
from .history_probe import _outside,workspace_path,load_probe_config
from .max_browser import BrowserAdapter,browser_session,parse_day,message_key
from .private_diagnostics import PrivateDiagnostics
from .private_files import check_private,private_directory


def _save(path,value):
    pending=path.with_suffix('.pending')
    pending.write_text(json.dumps(value,ensure_ascii=True,indent=2),encoding='utf-8')
    os.replace(pending,path)


def diagnose(page,workspace,directory,plan,prep_deadline,*,command=input,emit=print):
    config,contract,scope,offset=load_probe_config(workspace)
    if (plan['chat_id']!=scope.chat_id or plan['chat_title']!=config['chat_title']
            or plan['ui_offset']!=config['ui_offset']):raise ExperimentError('clock_probe_scope_mismatch')
    guides=plan['guides']
    if not 1<=len(guides)<=2:raise ExperimentError('clock_probe_guide_limit')
    for guide in guides:message_key(guide,contract.link_pattern,scope)
    adapter=BrowserAdapter(page,replace(contract,timeout_ms=min(1500,contract.timeout_ms)),scope,None,offset,
                           expected_title=config['chat_title'],deadline=prep_deadline,ui_zone=plan['ui_zone'])
    nav=ChatNavigator(adapter,deadline=prep_deadline,save=lambda r:_save(directory/'navigation.json',r),initial_transitions=1)
    def manual_auth():
        if nav.report.get('auth_waits'):raise ExperimentError('clock_probe_auth_not_completed')
        nav.report['auth_waits']=1;nav.save(nav.report)
        # No DOM capture or credentials in stdin during manual authentication.
        emit('{"code":"manual_auth_required"}')
        waiting=time.monotonic()
        if command().strip()!='auth-ready':raise ExperimentError('clock_probe_auth_cancelled')
        nav.deadline+=time.monotonic()-waiting
        adapter.deadline=nav.deadline
    if nav.auth_required():manual_auth()
    try:nav.open(guides[0])
    except ExperimentError as error:
        if str(error)!='manual_auth_required':raise
        manual_auth()
        nav.open(guides[0])
    def section():
        nav._remaining()
        labels=adapter._timeline().locator(contract.day).all_inner_texts()
        if len(labels)>100:raise ExperimentError('clock_probe_day_limit')
        days=[parse_day(label,adapter.clock().astimezone(offset),contract.calendar_year).isoformat() for label in labels]
        nav.report['guide_day_present']=plan['guide_day'] in days
        nav.report['day_labels']=labels
        nav.save(nav.report)
        return nav.report['guide_day_present']
    if not section():
        if len(guides)<2:raise ExperimentError('clock_probe_section_not_found')
        nav.go_to_guide(guides[1])
        if not section():raise ExperimentError('clock_probe_section_not_found')
    nav.report['remaining_prep_ms']=nav._remaining(60000);nav.save(nav.report)
    diagnostics=PrivateDiagnostics(directory)
    adapter.diagnostics=diagnostics
    adapter.deadline=time.monotonic()+30
    _save(directory/'outcome.json',{'stage':'clock_window','coverage':'unknown','store_opened':False,
          'historical_target_identity':'unconfirmed','source_order':'fresh_loaded_DOM_not_timestamp_sort'})
    result=adapter.inspect_time_window()
    _save(directory/'outcome.json',result)
    return result


def main(argv=None):
    parser=_Parser(description='One bounded clock-only MAX diagnosis; no Store.',allow_abbrev=False,color=False)
    for name in ('workspace','output-root','plan','browsers','source-sha'):parser.add_argument('--'+name,required=True)
    args=parser.parse_args(argv)
    directory=None
    try:
        if os.environ.get('DEBUG') or os.environ.get('PWDEBUG'):raise ExperimentError('debug_logging_forbidden')
        if len(args.source_sha)!=40 or any(c not in '0123456789abcdef' for c in args.source_sha):
            raise ExperimentError('source_sha_required')
        workspace=workspace_path(args.workspace);root=_outside(args.output_root);check_private(root)
        check_private(root/'reports')
        plan_path=_outside(args.plan);check_private(plan_path.parent)
        plan=json.loads(plan_path.read_text(encoding='utf-8'))
        with session_gate(profile_dir=workspace,mode='maintenance',timeout=0):
            # A separate diagnostic workspace cannot silently create a second session.
            with (root/'launch-once.json').open('x',encoding='utf-8') as stream:
                json.dump({'source_sha':args.source_sha,'authorized_sessions':1},stream)
            directory=root/'reports'/str(uuid4());private_directory(directory,exclusive=True)
            _save(directory/'plan.json',{**plan,'source_sha':args.source_sha,'prep_budget_s':60,
                'diagnostic_budget_s':30,'max_cards':100,'max_navigation_transitions':4,'explicit_scrolls':0})
            os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(Path(args.browsers).resolve(strict=True))
            emit={'code':'clock_probe_session','directory':str(directory)};print(json.dumps(emit),flush=True)
            deadline=time.monotonic()+60
            try:
                with browser_session(workspace/'browser-profile','https://web.max.ru',deadline=deadline) as page:
                    diagnose(page,workspace,directory,plan,deadline)
            except BaseException as error:
                PrivateDiagnostics(directory).failure('clock_probe_session',error)
                _save(directory/'stop.json',{'error_type':type(error).__name__,'stage':'stopped',
                    'reason':str(error) if isinstance(error,ExperimentError) else 'browser_or_io_error',
                    'coverage':'unknown','automatic_retry':False})
                raise
        print('{"code":"clock_probe_closed"}');return 0
    except BaseException:
        print('{"code":"clock_probe_stopped_preserve_files"}');return 1


if __name__=='__main__':raise SystemExit(main())

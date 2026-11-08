"""Small headless capability gate, using existing navigation/extraction only."""
import time
from datetime import datetime,UTC
from dataclasses import asdict
from .ui_recovery import run_ui,UIUnsafe,UIExhausted
from .reply_author import ReplyAuthorResolver
from .chat_navigation import ChatNavigator
from .history_reply import confirm_relation
from .history_reply_probe import require_authenticated
from .max_browser import parse_day,message_key

def check(adapter,control,*,save,budget_s=300):
    if not 30<=budget_s<=900:raise UIUnsafe('headless_gate_budget')
    previous=adapter.deadline;adapter.deadline=min(previous,time.monotonic()+budget_s)
    try:return _check(adapter,control,save=save)
    except BaseException as error:
        save('headless-error.json',{'status':'failed','error_type':type(error).__name__,'error':str(error)})
        raise
    finally:adapter.deadline=previous

def _check(adapter,control,*,save):
    report={'status':'running','stage':'headless_navigation','headless':True}
    def stage(name):
        report['stage']=name;save('headless-check.json',report)
    require_authenticated(adapter.page)
    stage('headless_navigation')
    deadline=adapter.deadline
    nav=ChatNavigator(adapter,deadline=min(adapter.deadline,time.monotonic()+getattr(adapter,'navigation_budget_s',30)),save=lambda d:save('headless-navigation.json',d))
    nav.open(control['reply_link']);adapter.deadline=deadline
    report['chat_id_confirmed']=True
    resolver=ReplyAuthorResolver(adapter,save=lambda n,d:save('headless-'+n,d))
    def days():
        now=adapter.clock().astimezone(adapter.offset)
        return [parse_day(x,now,adapter.contract.calendar_year) for x in adapter._timeline().locator(adapter.contract.day).all_inner_texts()]
    stage('headless_history_load')
    before=days()
    if not before:raise UIUnsafe('headless_no_date_context')
    oldest=min(before);evidence={}
    def probe(wait_ms=0):
        end=time.monotonic()+wait_ms/1000
        while True:
            after=days()
            if after and min(after)<oldest:
                evidence.update(before_oldest=oldest.isoformat(),after_oldest=min(after).isoformat(),
                  meaning='older_date_content_added_beyond_entire_pre_scroll_DOM_not_continuity_proof')
                return True
            if time.monotonic()>=end:return None
            adapter.page.wait_for_timeout(min(50,max(1,(end-time.monotonic())*1000)))
    run_ui(adapter,'headless_history_load',lambda:adapter._scroll(adapter._timeline()),probe,
        lambda error:(require_authenticated(adapter.page),resolver.safe()),budget_ms=adapter._transition_budget())
    nodes=adapter._timeline().locator(adapter.contract.message).element_handles()
    loaded=None
    try:
        for node in nodes:
            if adapter._day_for(node)<oldest:
                day=adapter._day_for(node)
                fields,reading,local=adapter._read_card_recovering(node,day,day.isoformat())
                loaded={'day':day.isoformat(),'text_state':fields[0].state,'raw_clock':fields[2],'message_time':reading.value}
                break
    finally:
        for node in nodes:node.dispose()
    if loaded is None:raise UIUnsafe('headless_added_message_content_unconfirmed')
    evidence['added_message_DOM_reading']=loaded
    evidence['identity_limit']='Added content observation is not a stable message ID; own full-link capability is checked on the fixed control below.'
    report['history_loading']=evidence
    stage('headless_message_fields')
    nav=ChatNavigator(adapter,deadline=min(adapter.deadline,time.monotonic()+getattr(adapter,'navigation_budget_s',30)))
    nav.open(control['reply_link']);adapter.deadline=deadline
    expected=message_key(control['reply_link'],adapter.contract.link_pattern,adapter.scope)
    node=resolver.find(expected,control['text'])
    try:
        day=adapter._day_for(node);text,_,raw=adapter._fields(node,day=day)
        reading,_=adapter._message_time(node,day,raw)
        save('headless-control-reading.json',{'key':asdict(expected),'observed_at':datetime.now(UTC).isoformat(),
            'text':asdict(text),'message_time':asdict(reading)})
        if text.value!=control['text'] or reading.value!=control['message_time']:
            raise UIUnsafe('headless_visible_baseline_fields_mismatch')
        if adapter._copy_key(node)!=expected:raise UIUnsafe('headless_reply_identity_mismatch')
    finally:node.dispose()
    report['text_date_fresh_link_match_visible_baseline']=True
    stage('headless_reply_panel_author')
    result=resolver.resolve(expected,control['text'],force_panel=True)
    if result.author is None:raise UIUnsafe('headless_author_unconfirmed:'+str(result.unknown_reason))
    if result.author.name!=control['author']:raise UIUnsafe('headless_author_baseline_mismatch')
    save('headless-author-reading.json',{'key':asdict(expected),'author':asdict(result.author),'observed_at':datetime.now(UTC).isoformat()})
    resolver.safe()
    report['reply_panel_author_matches_visible_baseline']=True
    report['reply_panel_closed']=True
    stage('headless_quote')
    relation=confirm_relation(adapter,expected,control['text'],guard=lambda:require_authenticated(adapter.page),
        save=lambda n,d:save('headless-'+n,d))
    source=message_key(control['source_link'],adapter.contract.link_pattern,adapter.scope)
    if relation['state']!='confirmed' or relation['source']!=source:
        raise UIUnsafe('headless_known_quote_pair_unconfirmed:'+str(relation['reason']))
    save('headless-relation-reading.json',{'reply':asdict(expected),'source':asdict(relation['source']),'observed_at':datetime.now(UTC).isoformat()})
    resolver.safe();report.update(known_quote_pair_matches_visible_baseline=True,status='passed',stage='headless_passed')
    save('headless-check.json',report)
    return report

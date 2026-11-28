def correlate(request,response):
    return bool(request and response and request.get('direction')=='out' and response.get('direction')=='in' and
        request.get('event')==response.get('paired_outgoing_event') and
        type(request.get('event')) is int and type(response.get('event')) is int and request['event']<response['event'] and
        request.get('sequence') and request.get('sequence')==response.get('sequence') and
        request.get('socket')==response.get('socket') and request.get('code')==response.get('code')==49 and
        request.get('target_chat_fields')==['chatId'] and response.get('request_target_chat_confirmed') is True)

def stitch_states(previous,current,cursor,paired,capacity=30):
    shared=set(k for k,_ in previous)&set(k for k,_ in current)
    evidence={'state':'unconfirmed','shared_keys':sorted(shared),'strict_progress':False,
              'matching_cursor_edges':False,'ordered':False}
    if not paired:
        return dict(evidence,state='unpaired')
    if not previous or not current or type(cursor) is not int:
        return dict(evidence,state='missing_page_or_cursor')
    if any(len({k for k,_ in a})!=len(a) for a in (previous,current)):
        return dict(evidence,state='duplicate_id_within_page')
    if not all(all(a[1]<=b[1] for a,b in zip(p,p[1:])) for p in (previous,current)):
        return dict(evidence,state='order_disputed')
    evidence['ordered']=True
    if current[0][1]>=previous[0][1]:
        same_time={k for k,t in current if t==cursor}|{k for k,t in previous if t==cursor}
        return dict(evidence,state='equal_time_ambiguous' if len(same_time)>1 else 'no_progress')
    evidence['strict_progress']=True
    if not shared:
        return dict(evidence,state='missing_overlap')
    if not (previous[0][1]==current[-1][1]==cursor):
        return dict(evidence,state='cursor_mismatch')
    evidence['matching_cursor_edges']=True
    boundary={k for k,t in previous+current if t==cursor}
    if len(boundary)!=1 or len(current)>=capacity and all(t==cursor for _,t in current):
        return dict(evidence,state='equal_time_ambiguous')
    if shared!={previous[0][0]} or previous[0]!=current[-1]:
        return dict(evidence,state='overlap_not_canonical')
    return dict(evidence,state='confirmed_contact')

def revision(a,b,x,y):
    if a==b:
        return 'same_text'
    if type(x) is not int or type(y) is not int:
        return 'unknown_version_conflict'
    if x==y:
        return 'same_version_conflict'
    return 'candidate_stale' if x>y else 'candidate_newer'

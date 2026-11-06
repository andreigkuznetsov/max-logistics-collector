"""Explicit private post-login diagnostics, never a public or credential log."""
import json
import os
from pathlib import Path
import time
import traceback

from .private_files import check_private


class PrivateDiagnostics:
    def __init__(self, directory):
        self.directory=Path(directory)
        check_private(self.directory)
        numbers=[int(p.stem.split('-')[-1]) for p in self.directory.glob('failure-*.txt')
                 if p.stem.split('-')[-1].isdigit()]
        self.failures=max(numbers,default=0)

    def event(self, stage, **details):
        with (self.directory/'events.jsonl').open('a',encoding='utf-8') as stream:
            stream.write(json.dumps({'monotonic':time.monotonic(),'stage':stage,**details})+'\n')

    def clock_failure(self, *, stage, selector, raw, count, context, rule, node):
        """Persist the original parser input BEFORE auxiliary live DOM queries.

        Separate exclusive files survive the outer failure logger and browser close.
        Only the configured clock nodes are serialized, never the whole card.
        """
        numbers=[int(p.stem.split('-')[-1]) for p in self.directory.glob('clock-*.json')
                 if p.stem.split('-')[-1].isdigit()]
        path=self.directory/f'clock-{max(numbers,default=0)+1}.json'
        value={'stage':stage,'selector':selector,'match_count_at_read':count,
               'raw':raw,'raw_ascii':ascii(raw),
               'unicode_code_points':None if raw is None else [f'U+{ord(c):04X}' for c in raw],
               'context':context,'failed_rule':rule,'dom_status':'not_captured'}
        with path.open('x',encoding='utf-8') as stream:
            json.dump(value,stream,ensure_ascii=True,indent=2);stream.flush();os.fsync(stream.fileno())
        try:
            # Native CSS query stays inside the original pinned card. A detached
            # card is reported; a replacement/neighbor is never substituted.
            value['dom']=node.evaluate('''(node,selector)=>{
                const elements=[...node.querySelectorAll(selector)];
                return {card_connected:node.isConnected,match_count_at_capture:elements.length,
                    elements:elements.slice(0,4).map(n=>{
                        const clone=n.cloneNode(true);
                        clone.querySelectorAll('input,textarea,script,style,iframe').forEach(x=>x.remove());
                        for(const x of [clone,...clone.querySelectorAll('*')])
                            for(const a of [...x.attributes])if(!['class','role','datetime'].includes(a.name))x.removeAttribute(a.name);
                        const html=clone.outerHTML;
                        return {tag:n.tagName,html:html.slice(0,8192),html_truncated:html.length>8192};
                    })};
            }''',selector)
            value['dom_status']='captured'
        except BaseException as error:
            value['dom_status']='unavailable';value['dom_error_type']=type(error).__name__
        pending=path.with_suffix('.pending')
        with pending.open('x',encoding='utf-8') as stream:
            json.dump(value,stream,ensure_ascii=True,indent=2);stream.flush();os.fsync(stream.fileno())
        os.replace(pending,path)

    def failure(self, stage, error, page=None, timeline=None, node=None):
        """Call only after manual authentication. Full exception may contain chat data."""
        self.failures+=1
        prefix=self.directory/f'failure-{self.failures}'
        with prefix.with_suffix('.txt').open('x',encoding='utf-8') as stream:
            stream.write(f'stage={stage}\n'+''.join(traceback.format_exception(error)))
        self.event('failure',failed_stage=stage,error_type=type(error).__name__)
        context={'stage':stage,'error_type':type(error).__name__}
        # Auxiliary reads must not replace the original exception.
        try:
            if timeline is not None:
                context['timeline']=timeline.evaluate('n=>({top:n.scrollTop,height:n.clientHeight,extent:n.scrollHeight})')
            if node is not None:
                context['target']=node.evaluate('''n=>{const r=n.getBoundingClientRect();
                    const x=r.left+r.width/2,y=r.top+r.height/2,hit=document.elementFromPoint(x,y);
                    return {connected:n.isConnected,top:r.top,left:r.left,width:r.width,height:r.height,
                        viewport_width:innerWidth,viewport_height:innerHeight,
                        center_hit:hit?{tag:hit.tagName,classes:[...hit.classList],inside_target:n.contains(hit)}:null};}''')
            if timeline is not None:
                timeline.screenshot(path=str(prefix.with_suffix('.png')),timeout=1000)
        except BaseException as diagnostic_error:
            context['auxiliary_error_type']=type(diagnostic_error).__name__
        prefix.with_suffix('.json').write_text(json.dumps(context,indent=2),encoding='utf-8')

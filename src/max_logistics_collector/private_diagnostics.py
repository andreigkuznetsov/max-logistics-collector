"""Explicit private post-login diagnostics, never a public or credential log."""
import json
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

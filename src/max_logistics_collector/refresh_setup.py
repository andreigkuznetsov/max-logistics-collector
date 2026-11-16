"""Explicit existing-profile configuration; does not start MAX or change the profile."""
import argparse
import json
from pathlib import Path


def configure(workspace,browser_workspace,*,diagnostic_period=None):
    from .desktop_workspace import outside
    from .history_probe import workspace_path,load_probe_config
    from .private_files import check_private
    workspace=outside(workspace);check_private(workspace)
    root=workspace_path(Path(browser_workspace).resolve(strict=True))
    config,contract,scope,offset=load_probe_config(root)
    if config['ui_offset']!='+03:00':raise ValueError('Требуется подтверждённый пояс проекта Москва UTC+03:00.')
    value=dict(format=1,kind='max',chat_id=scope.chat_id,browser_workspace=str(root))
    if diagnostic_period is not None:
        from .storage import RequestedPeriod
        p=RequestedPeriod(*diagnostic_period)
        value['diagnostic_period']=[p.requested_from.isoformat(),p.requested_to.isoformat()]
    with (workspace/'refresh-source.json').open('x',encoding='utf8') as stream:
        json.dump(value,stream,ensure_ascii=False,indent=2)
    return value


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace',type=Path,required=True)
    parser.add_argument('--browser-workspace',type=Path,required=True)
    args=parser.parse_args(argv);configure(args.workspace,args.browser_workspace)
    print('Настройка сохранена. MAX не запускался; существующая настройка не перезаписывается.')


if __name__=='__main__':main()

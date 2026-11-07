"""Explicit catalog preview/apply CLI. No collector/browser imports or activity."""
import argparse
import json
from pathlib import Path
from .terminal_catalog import read_workbook, CatalogError
from .managed import managed_open
from .history_probe import _outside
from .private_files import check_private


def preview_file(store, workbook):
    return store.preview_terminal_import(*read_workbook(workbook))


def save_plan(plan, destination):
    destination=_outside(destination)
    check_private(destination.parent)
    with destination.open('x',encoding='utf-8') as stream:
        json.dump(plan.payload(),stream,ensure_ascii=False,indent=2)
    return destination


def apply_file(store, workbook, plan_path, confirmation):
    receipt=json.loads(Path(plan_path).read_text(encoding='utf-8'))
    plan=preview_file(store,workbook)
    # Preview is rebuilt from the actual file and current state. Private receipt
    # is not trusted as input data; no hidden normalization at application time.
    if receipt!=json.loads(json.dumps(plan.payload())) or confirmation!=plan.digest:
        raise CatalogError('file_or_state_changed_since_preview')
    return store.apply_terminal_import(plan,confirmation=confirmation)


class _Parser(argparse.ArgumentParser):
    def error(self,message):raise CatalogError('invalid_cli_arguments')


def main(argv=None):
    parser=_Parser(allow_abbrev=False)
    parser.add_argument('action',choices=('preview','apply','enable'))
    parser.add_argument('--storage-id',required=True)
    parser.add_argument('--control',type=Path,required=True)
    parser.add_argument('--workbook',type=Path)
    parser.add_argument('--plan',type=Path)
    parser.add_argument('--confirmation')
    parser.add_argument('--backup',type=Path)
    try:
        args=parser.parse_args(argv)
        if args.action=='enable':
            if args.backup is None:raise CatalogError('backup_required')
            args.backup=_outside(args.backup)
            check_private(args.backup.parent)
        with managed_open(args.storage_id,profile_dir=args.control) as store:
            if args.action=='enable':
                store.enable_terminal_catalog(args.backup)
                result={'status':'enabled'}
            elif args.action=='preview':
                if args.workbook is None or args.plan is None:raise CatalogError('workbook_and_plan_required')
                plan=preview_file(store,args.workbook);save_plan(plan,args.plan)
                result={'status':'preview','additions':len(plan.additions),'changes':len(plan.changes),
                        'unchanged':len(plan.unchanged),'errors':plan.errors,'confirmation':plan.digest}
            else:
                if args.workbook is None or args.plan is None or args.confirmation is None:raise CatalogError('explicit_apply_required')
                applied=apply_file(store,args.workbook,args.plan,args.confirmation)
                result={'status':'applied' if applied is not None else 'unchanged','import_id':applied}
        print(json.dumps(result,ensure_ascii=True));return 0
    except (Exception,KeyboardInterrupt,BaseExceptionGroup):
        print(json.dumps({'status':'failed','code':'catalog_import_failed'}));return 1


if __name__=='__main__':raise SystemExit(main())

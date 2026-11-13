"""Explicit preview/confirm of the user-approved 13 November directory data."""
from importlib.resources import files
import json


def approved_structure():
    return json.loads(files('max_logistics_collector').joinpath('data/approved-structure-2026-11-13.json').read_text(encoding='utf8'))


def main(argv=None):
    import argparse
    from pathlib import Path
    from .flight_corrections import CorrectionSession
    p=argparse.ArgumentParser(description='Явная сверка согласованного справочника на подготовленной копии v10')
    p.add_argument('--workspace',type=Path,required=True);p.add_argument('--confirm')
    args=p.parse_args(argv)
    with CorrectionSession(args.workspace) as session:
        plan=session.store.preview_catalog_baseline(approved_structure())
        print(json.dumps(plan,ensure_ascii=True,indent=2))
        if args.confirm:
            receipt=session.store.apply_catalog_baseline(plan,confirmation=args.confirm)
            print(json.dumps(receipt,ensure_ascii=True,indent=2))
    return 0


if __name__=='__main__':raise SystemExit(main())

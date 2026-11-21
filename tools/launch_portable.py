"""Guarded entrypoint for the autonomous Windows directory layout.

Windows multiprocessing imports this file as __mp_main__; that import must have
no argument parsing, data preparation, Qt or browser side effects.
"""


def main():
    from pathlib import Path
    import sys,os,argparse,multiprocessing
    hidden=Path(sys.executable).with_name('pythonw.exe')
    if sys.platform=='win32' and hidden.is_file():multiprocessing.set_executable(str(hidden))
    root=Path(__file__).resolve().parent
    sys.path.insert(0,str(root/'runtime'))
    from importlib.util import spec_from_file_location,module_from_spec
    spec=spec_from_file_location('pinned_launcher',root/'runtime/launch-demo.py');module=module_from_spec(spec);spec.loader.exec_module(module)
    manifest,modules,origins=module.pin_runtime(root)
    os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(root/'browsers')
    parser=argparse.ArgumentParser()
    parser.add_argument('--workspace',type=Path)
    args=parser.parse_args()
    options=[]
    if args.workspace is None:
        from max_logistics_collector.synthetic_demo import prepare_workspace
        data=root.parent/'user-data'
        workspace=data/'saved'
        if not data.exists():workspace=prepare_workspace(data)
        options.append('--synthetic-refresh-only')
        label='Синтетический стенд'
    else:
        workspace=args.workspace.resolve(strict=True)
        if workspace.is_relative_to(root):raise ValueError('Данные должны находиться вне каталога программы')
        label='Явно выбранная отдельная рабочая копия'
    label+=' — '+manifest['version']+' — '+manifest['build']
    return modules['offline_desktop'].main(['--workspace',str(workspace),'--ui-offset','+03:00','--edit-flights','--demo-label',label,*options])


if __name__ == '__main__':
    import multiprocessing
    multiprocessing.freeze_support()
    try:
        code=main()
    except Exception:
        import ctypes,sys
        if sys.platform=='win32':
            ctypes.windll.user32.MessageBoxW(None,
                'Не удалось открыть приложение. Проверьте комплект программы и путь к хранилищу. Данные не удалялись.',
                'MAX Logistics Collector',0x10)
        else:raise
        code=1
    raise SystemExit(code)

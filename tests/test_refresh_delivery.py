"""Fail closed before allocation/startup when an offline demo is changed to MAX."""
from pathlib import Path
import importlib.util
import json,sys

import pytest


def test_offline_entry_rejects_live_config_before_open(tmp_path,monkeypatch):
    from max_logistics_collector import offline_desktop
    from max_logistics_collector import flight_corrections
    (tmp_path/'refresh-source.json').write_text(json.dumps(dict(format=1,kind='max',chat_id='SYNTHETIC',browser_workspace=str(tmp_path))),encoding='utf8')
    calls=[]
    monkeypatch.setattr(flight_corrections,'CorrectionSession',lambda *a,**k:calls.append(1))
    assert offline_desktop.main(['--workspace',str(tmp_path),'--edit-flights','--synthetic-refresh-only'])==1
    assert not calls


def test_demo_preparation_rejects_max_before_git_or_allocator(tmp_path):
    repo=Path(__file__).resolve().parents[1]
    spec=importlib.util.spec_from_file_location('refresh_demo_prepare',repo/'tools/prepare_offline_demo.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    config=tmp_path/'max.json';config.write_text('{"format":1,"kind":"max","chat_id":"SYNTHETIC"}',encoding='utf8')
    with pytest.raises(ValueError,match='синтетический'):
        module.prepare_demo(repo,tmp_path,tmp_path/'output',Path(sys.executable),synthetic_refresh_source=config)
    assert not (tmp_path/'output').exists()

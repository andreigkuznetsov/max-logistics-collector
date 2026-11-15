"""Preparation on synthetic files only; no actual profile or browser startup."""
from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from prepare_refresh_stand import copy_profile,inventory
from max_logistics_collector.private_files import private_directory
from max_logistics_collector.synthetic_demo import prepare_workspace
from max_logistics_collector.desktop_workspace import create_copy


def test_prepared_runtime_inspects_without_browser_from_foreign_directory(tmp_path):
    """Exercise exported launcher and the complete browser-workspace contract."""
    import json,os,subprocess
    from dataclasses import asdict
    from prepare_refresh_stand import prepare,REPO
    from max_logistics_collector.history_probe import prepare as prepare_browser
    from max_logistics_collector.max_browser import DomContract
    source=prepare_workspace(tmp_path/'source')
    original=(source/'messages.sqlite3').read_bytes()
    browser=tmp_path/'browser-source';prepare_browser(browser)
    (browser/'browser-profile/Local State').write_bytes(b'synthetic-profile-not-authorization')
    contract=DomContract('.history','.message','.day','.own','.clock',None,
        r'https://max\.ru/c/(?P<chat>[^/]+)/(?P<message>[^/]+)',chat_title='#title',calendar_year=2026)
    (browser/'dom-contract.json').write_text(json.dumps(dict(format=1,**asdict(contract))),encoding='utf8')
    config=dict(chat_id='SYNTHETIC-CHAT-V1',chat_title='Некачественная загрузка',
        chat_url='https://web.max.ru/c/SYNTHETIC-CHAT-V1',ui_offset='+03:00',dom_contract=str(browser/'dom-contract.json'))
    (browser/'config.json').write_text(json.dumps(config,ensure_ascii=False),encoding='utf8')
    root=tmp_path/'stand';browsers=tmp_path/'unused-browsers';browsers.mkdir()
    value=prepare(REPO,root,source/'messages.sqlite3',browser,Path(sys.executable),browsers=browsers,
        expected=dict(messages=24,versions=24,active=2))
    foreign=tmp_path/'foreign';foreign.mkdir()
    env=dict(os.environ,PATH=str(Path(os.environ['SystemRoot'])/'System32'),PYTHONUTF8='1')
    result=subprocess.run(['cmd.exe','/d','/c',str(root/'diagnostic.cmd'),'inspect'],cwd=foreign,
        env=env,capture_output=True,text=True,encoding='utf8',timeout=15)
    assert result.returncode==0,result.stderr
    inspected=json.loads(result.stdout)
    assert inspected['source_commit']==value['source_commit'] and inspected['live_started'] is False
    assert inspected['limits']==dict(seconds=300,scrolls=8,unique=40,copies=50)
    assert (root/'browser/reports').is_dir() and not (root/'live-attempt.json').exists()
    assert not list((root/'attempts').iterdir())
    assert (source/'messages.sqlite3').read_bytes()==original
    assert (browser/'browser-profile/Local State').read_bytes()==b'synthetic-profile-not-authorization'


def fake_profile(tmp_path):
    source=tmp_path/'profile';private_directory(source,exclusive=True)
    private_directory(source/'empty',exclusive=True)
    (source/'Local State').write_bytes(b'synthetic-not-a-token')
    private_directory(source/'Default',exclusive=True)
    (source/'Default/cache').write_bytes(b'synthetic-cache')
    return source


def test_profile_exact_copy_includes_empty_directories_and_no_alias(tmp_path):
    source=fake_profile(tmp_path);target=tmp_path/'copy'
    value=copy_profile(source,target)
    assert value['files']==2 and value['directories']==2 and value['copy_exact'] and value['original_unchanged']
    assert (target/'empty').is_dir()
    (target/'Local State').write_bytes(b'changed-only-copy')
    assert (source/'Local State').read_bytes()==b'synthetic-not-a-token'
    with pytest.raises(ValueError):copy_profile(source,target)


def test_profile_busy_refuses_before_copy_without_touching_writer(tmp_path):
    source=fake_profile(tmp_path);target=tmp_path/'copy'
    with (source/'Local State').open('r+b') as writer:
        with pytest.raises(OSError):copy_profile(source,target)
        assert not writer.closed
    assert not target.exists() and (source/'Local State').read_bytes()==b'synthetic-not-a-token'


def test_database_copy_inventory_is_exact_and_original_unchanged(tmp_path):
    source=prepare_workspace(tmp_path/'source')
    database=source/'messages.sqlite3';before=database.read_bytes()
    expected=inventory(database)
    copied=create_copy(database,tmp_path/'isolated')
    assert inventory(copied/'messages.sqlite3')==expected
    assert database.read_bytes()==before
    assert expected['messages']==24 and expected['versions']==24 and expected['active']==2

"""Preparation on synthetic files only; no actual profile or browser startup."""
from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from prepare_refresh_stand import copy_profile,inventory
from max_logistics_collector.private_files import private_directory
from max_logistics_collector.synthetic_demo import prepare_workspace
from max_logistics_collector.desktop_workspace import create_copy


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

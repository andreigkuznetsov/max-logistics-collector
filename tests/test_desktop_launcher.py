"""Windows launcher contract, installed interpreter, no MAX or source DB access."""
import os
from pathlib import Path
import subprocess
import sys
import pytest

pytestmark=pytest.mark.skipif(os.name!='nt',reason='Windows command file')


@pytest.mark.parametrize('mode',['help','missing_workspace'])
def test_launcher_from_other_directory_preserves_arguments_and_exit_code(tmp_path,mode):
    launcher=Path(__file__).resolve().parents[1]/'start-desktop.cmd'
    workspace=tmp_path/'not created workspace'
    environment=dict(os.environ,MAX_COLLECTOR_PYTHON=sys.executable,MAX_COLLECTOR_NO_PAUSE='1',PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1')
    arguments=['--help'] if mode=='help' else ['--workspace',str(workspace)]
    result=subprocess.run(['cmd.exe','/d','/c',str(launcher),*arguments],cwd=tmp_path,env=environment,capture_output=True,text=True,encoding='utf8',timeout=20)
    if mode=='help':assert result.returncode==0 and '--workspace' in result.stdout
    else:assert result.returncode==1 and 'Не удалось открыть рабочую копию' in result.stderr and 'unrecognized arguments' not in result.stderr
    assert not workspace.exists()

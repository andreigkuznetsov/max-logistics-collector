"""Synthetic acceptance of safe ZIP, native refresh outcomes and owned retention."""
from dataclasses import replace
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import pytest
from max_logistics_collector import support_export as support
from max_logistics_collector.message_refresh import execute, Batch, RefreshResult
from tests.test_message_refresh import Script, P, obs
from tests.statistics_exclusion_fixture import prepare_workspace


def unpack(data, target):
    with ZipFile(BytesIO(data)) as z:
        assert z.testzip() is None
        assert set(z.namelist()) == {'metadata.json', 'operations.jsonl', 'README.txt'}
        z.extractall(target)
    meta = json.loads((target/'metadata.json').read_text())
    rows = [json.loads(line) for line in (target/'operations.jsonl').read_text().splitlines()]
    assert (target/'README.txt').read_text()
    return meta, rows


@pytest.mark.parametrize('case,events,status', [
    ('success', [Batch((obs(),), ((P.requested_from, P.requested_to),))], 'success'),
    ('partial', [Batch((obs(),))], 'incomplete'),
    ('error', [RuntimeError('PRIVATE_MESSAGE token=SECRET')], 'error'),
])
def test_real_collection_export_after_restart(tmp_path, case, events, status):
    workspace = prepare_workspace(tmp_path/'saved')
    result = execute(workspace, Script(events), P)
    assert result.status == status and result.technical_journal_saved
    # Deliberate canaries: none are material for ordinary export.
    for name in ('messages-copy.sqlite3','conversation.txt','photo.png','DOM.html','cookies.json','token.txt'):
        (workspace/name).write_text('PRIVATE_MESSAGE SECRET C:/Users/PRIVATE_USER/chat')
    (workspace/'browser-profile').mkdir()
    (workspace/'browser-profile'/'Cookies').write_text('SECRET')
    dest=tmp_path/(case+'.zip')
    subprocess.run([sys.executable,'-c',
        'from max_logistics_collector.support_export import save; import sys; save(sys.argv[1],sys.argv[2])',
        str(workspace),str(dest)],check=True)
    meta,rows=unpack(dest.read_bytes(),tmp_path/'unpacked')
    assert len(rows)==1 and rows[0]['status']==status
    assert rows[0]['checked_intervals']==(1 if case=='success' else 0)
    assert meta['data_directory']=='<DATA>'
    all_text=''.join(p.read_text() for p in (tmp_path/'unpacked').iterdir())
    assert not any(secret in all_text for secret in ('PRIVATE_MESSAGE','SECRET','PRIVATE_USER',str(workspace)))


def test_rotation_is_bounded_owned_and_preserves_other_material(tmp_path,monkeypatch):
    from max_logistics_collector.private_files import private_directory
    workspace=tmp_path/'saved';private_directory(workspace)
    monkeypatch.setattr(support,'SLOTS',2);monkeypatch.setattr(support,'SLOT_BYTES',1024)
    keep={workspace/'messages.sqlite3':b'DB',workspace/'backup.sqlite3':b'BACKUP',workspace/'export.zip':b'EXPORT'}
    for p,b in keep.items():p.write_bytes(b)
    result=RefreshResult('success',P)
    support.append(workspace,result)
    foreign=workspace/support.DIRECTORY/'unrelated.txt';foreign.write_bytes(b'KEEP');keep[foreign]=b'KEEP'
    for i in range(40):support.append(workspace,replace(result,messages_read=i))
    root=workspace/support.DIRECTORY
    assert len(list(root.glob('slot-*.jsonl')))==2
    assert all(p.stat().st_size<=1024 for p in root.glob('slot-*.jsonl'))
    assert all(p.read_bytes()==b for p,b in keep.items())
    _,rows=unpack(support.export_bytes(workspace),tmp_path/'unpacked')
    assert rows[-1]['messages_read']==39 and len(rows)<40


def test_missing_corrupt_and_injected_material_never_exports_raw_bytes(tmp_path):
    from max_logistics_collector.private_files import private_directory
    workspace=tmp_path/'saved';private_directory(workspace)
    meta,rows=unpack(support.export_bytes(workspace),tmp_path/'empty')
    assert not rows and meta['warning']
    support.append(workspace,RefreshResult('error',P))
    p=workspace/support.DIRECTORY/'slot-0.jsonl'
    lines=p.read_text().splitlines();row=json.loads(lines[1]);row['text']='SECRET';row['stop_reason']='SECRET'
    p.write_text(lines[0]+'\n'+json.dumps(row)+'\n')
    _,rows=unpack(support.export_bytes(workspace),tmp_path/'filtered')
    assert 'text' not in rows[0] and rows[0]['stop_reason'] is None
    p.write_text('SECRET invalid diagnostic material')
    meta,rows=unpack(support.export_bytes(workspace),tmp_path/'corrupt')
    assert not rows and meta['unavailable_slots']==['slot-0']
    with pytest.raises((ValueError,KeyError,TypeError)):
        support.append(workspace,RefreshResult('success',P))
    assert p.read_text()=='SECRET invalid diagnostic material'


def test_unknown_owner_and_hardlink_are_never_overwritten(tmp_path):
    from max_logistics_collector.private_files import private_directory
    w=tmp_path/'saved';private_directory(w);private_directory(w/support.DIRECTORY)
    other=w/support.DIRECTORY/'slot-0.jsonl';other.write_text('USER FILE')
    with pytest.raises((OSError,ValueError)):support.append(w,RefreshResult('success',P))
    assert other.read_text()=='USER FILE'
    w2=tmp_path/'owned';private_directory(w2);support.append(w2,RefreshResult('error',P))
    slot=w2/support.DIRECTORY/'slot-0.jsonl';alias=tmp_path/'alias';os.link(slot,alias);before=alias.read_bytes()
    with pytest.raises(ValueError):support.append(w2,RefreshResult('success',P))
    assert alias.read_bytes()==before


def test_existing_destination_and_unavailable_folder_are_safe(tmp_path):
    from max_logistics_collector.private_files import private_directory
    w=tmp_path/'saved';private_directory(w)
    old=tmp_path/'existing.zip';old.write_bytes(b'EXISTING')
    with pytest.raises(FileExistsError):support.save(w,old)
    assert old.read_bytes()==b'EXISTING'
    with pytest.raises(OSError):support.save(w,tmp_path/'missing'/'export.zip')


def test_gui_cancel_and_write_failure(tmp_path,monkeypatch):
    from PySide6.QtWidgets import QApplication,QWidget,QFileDialog,QMessageBox
    from max_logistics_collector.support_dialog import export_support
    app=QApplication.instance() or QApplication([])
    parent=QWidget();calls=[]
    monkeypatch.setattr(QMessageBox,'warning',lambda *a:calls.append('warning'))
    monkeypatch.setattr(QMessageBox,'information',lambda *a:calls.append('information'))
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a:('',''))
    export_support(parent,tmp_path)
    assert not calls
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a:(str(tmp_path/'missing'/'file.zip'),''))
    export_support(parent,tmp_path)
    assert calls==['warning']
    parent.close()


def test_hung_worker_is_reaped_and_exportable(tmp_path):
    from tests.test_refresh_process import source,fault,attempts
    from tests.test_grouped_refresh_author import PERIOD
    from max_logistics_collector.synthetic_demo import prepare_workspace as prepare
    s=source(tmp_path,fault('before'));w=prepare(tmp_path/'data')
    result=execute(w,s,PERIOD)
    assert result.status=='incomplete' and not result.checked and result.technical_journal_saved
    assert all(json.loads(p.read_text())['worker_reaped'] for p in attempts(s))
    _,rows=unpack(support.export_bytes(w),tmp_path/'unpacked')
    assert rows[-1]['status']=='incomplete'


def test_busy_journal_fails_without_wait_and_reports_unavailable(tmp_path):
    from max_logistics_collector.private_files import private_directory
    w=tmp_path/'saved';private_directory(w);support.append(w,RefreshResult('error',P))
    with support._guard(w/support.DIRECTORY):
        with pytest.raises(OSError):support.append(w,RefreshResult('success',P))
        meta,rows=unpack(support.export_bytes(w),tmp_path/'busy')
        assert not rows and meta['unavailable_slots']==['journal_unavailable']
    _,rows=unpack(support.export_bytes(w),tmp_path/'released')
    assert len(rows)==1


def test_journal_failure_does_not_change_committed_collection(tmp_path,monkeypatch):
    w=prepare_workspace(tmp_path/'saved')
    def fail(*args):raise OSError('SECRET')
    monkeypatch.setattr(support,'append_bounded',fail)
    result=execute(w,Script([Batch(checked=((P.requested_from,P.requested_to),))]),P)
    assert result.status=='success' and result.checked and result.technical_journal_saved is False
    from tests.test_message_refresh import state
    assert state(w)['frontier']==P.requested_to


def test_native_header_button_exports_synthetic_workspace(tmp_path,monkeypatch):
    from PySide6.QtWidgets import QApplication,QFileDialog,QMessageBox
    from PySide6.QtTest import QTest
    from PySide6.QtCore import Qt
    from max_logistics_collector.flight_corrections import CorrectionSession
    from max_logistics_collector.offline_desktop import make_window
    from max_logistics_collector.offline_snapshot import read_saved
    app=QApplication.instance() or QApplication([])
    saved=prepare_workspace(tmp_path/'saved')
    execute(saved,Script([Batch(checked=((P.requested_from,P.requested_to),))]),P)
    controller=CorrectionSession(saved,ui_offset='+03:00')
    projection=controller.projection()
    w=make_window(projection,controller=controller);w.resize(1000,720);w.show();app.processEvents()
    dest=tmp_path/'native.zip'
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *args:(str(dest),''))
    notices=[];monkeypatch.setattr(QMessageBox,'information',lambda *args:notices.append(True))
    assert w.support_button.isVisible()
    QTest.mouseClick(w.support_button,Qt.MouseButton.LeftButton);app.processEvents()
    assert notices and dest.is_file()
    _,rows=unpack(dest.read_bytes(),tmp_path/'native-unpacked');assert rows[-1]['status']=='success'
    assert w.grab().save(str(tmp_path/'native-support-window.png'))
    w.close();controller.close();app.processEvents()


def test_writer_startup_deadline_leaves_collection_and_foreign_files_untouched(tmp_path):
    import time
    from max_logistics_collector.private_files import private_directory
    w=tmp_path/'saved';private_directory(w)
    foreign=w/'messages.sqlite3';foreign.write_bytes(b'UNCHANGED')
    start=time.monotonic()
    assert support.append_bounded(w,RefreshResult('error',P),timeout=0) is False
    assert time.monotonic()-start<3
    assert foreign.read_bytes()==b'UNCHANGED'


@pytest.mark.parametrize('remaining', ['older', 'newer'])
def test_known_missing_slot_is_reported_without_removing_files(tmp_path,monkeypatch,remaining):
    from max_logistics_collector.private_files import private_directory
    w=tmp_path/'saved';private_directory(w)
    monkeypatch.setattr(support,'SLOTS',2);monkeypatch.setattr(support,'SLOT_BYTES',1024)
    for n in range(8):support.append(w,replace(RefreshResult('error',P),messages_read=n))
    original=w/support.DIRECTORY
    owner,generation=support._owner(original)
    latest=generation % 2
    index=(latest+1)%2 if remaining=='older' else latest
    # Construct another partial operation directory; no deletion/move of originals.
    copy=tmp_path/'partial';private_directory(copy);private_directory(copy/support.DIRECTORY)
    for name in ('owner.json','lock.bin','slot-'+str(index)+'.jsonl'):
        (copy/support.DIRECTORY/name).write_bytes((original/name).read_bytes())
    meta,rows=unpack(support.export_bytes(copy),tmp_path/'partial-unpacked')
    assert meta['unavailable_slots']==['slot-'+str((index+1)%2)]
    assert rows and meta['operations']==len(rows)
    assert all(p.is_file() for p in original.glob('slot-*.jsonl'))


def test_writer_does_not_reexecute_portable_host_main(tmp_path):
    # A portable GUI host is not a safe multiprocessing __mp_main__ module.
    # Journal writing must not re-enter its argument parsing, login or Qt loop.
    script=tmp_path/'portable_host.py'
    script.write_text("""import sys
from pathlib import Path
from max_logistics_collector.support_export import append_bounded
from max_logistics_collector.message_refresh import RefreshResult
from max_logistics_collector.private_files import private_directory
if __name__ != '__main__':
    raise RuntimeError('portable_host_must_not_be_reexecuted')
w=Path(sys.argv[1]);private_directory(w)
assert append_bounded(w,RefreshResult('error',None)) is True
""",encoding='utf8')
    result=subprocess.run([sys.executable,str(script),str(tmp_path/'saved')],capture_output=True,text=True,timeout=10)
    assert result.returncode==0,result.stderr
    _,rows=unpack(support.export_bytes(tmp_path/'saved'),tmp_path/'unpacked')
    assert rows[-1]['status']=='error'


def test_portable_entrypoint_is_inert_for_actual_windows_spawn_fixup(tmp_path):
    launcher=Path(__file__).resolve().parents[1]/'tools/launch_portable.py'
    probe=tmp_path/'spawn_probe.py'
    probe.write_text("""from multiprocessing.spawn import _fixup_main_from_path
import sys
from pathlib import Path
# Real stdlib preparation must return without source path pinning or Qt main.
_fixup_main_from_path(sys.argv[1])
assert hasattr(sys.modules['__mp_main__'], 'main')
assert 'PySide6.QtWidgets' not in sys.modules
assert not (Path(sys.argv[1]).parent/'user-data').exists()
""",encoding='utf8')
    result=subprocess.run([sys.executable,'-I','-B',str(probe),str(launcher)],capture_output=True,text=True,timeout=10)
    assert result.returncode==0,result.stderr

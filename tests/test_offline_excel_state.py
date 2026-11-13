"""Real SQLite decisions and consistent read snapshots through the export boundary."""
from datetime import timedelta
import threading,time,sqlite3
from contextlib import closing
from max_logistics_collector.storage.sqlite import Store
import pytest
from openpyxl import load_workbook
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.offline_excel import prepare_export,write_export
from max_logistics_collector.storage import MessageObservation,TextReading,AuthorReading,MessageTimeReading,open_store
from tests.test_terminal_structure import structure_copy
from tests.test_terminal_directory import directory_copy
from tests.test_flight_exclusions import exclusion_copy
from tests.test_flight_corrections import editable,entry,op
from tests.offline_fixture import key,SCOPE,NOW


def export(s,name):
    database=s.workspace/'messages.sqlite3';before=(database.read_bytes(),database.stat().st_mtime_ns)
    snapshot=s.saved_snapshot();b=prepare_export(snapshot,ui_offset='+03:00');path=write_export(b,s.workspace/name)
    assert (database.read_bytes(),database.stat().st_mtime_ns)==before
    return b,load_workbook(path)


def find(ws,link):
    return next(row for row in list(ws.values)[1:] if row[-1]==link)


def test_real_correction_export_undo_export_reopen_preserves_source(structure_copy):
    with CorrectionSession(structure_copy) as s:
        original=entry(s,'MSQ_LOWER');text=original.record.current_version.text
        s.apply(original,'0711GOJMSQ1','Подтверждённое исправление',op())
        b,wb=export(s,'corrected.xlsx')
        try:
            row=find(wb['Принятые'],original.link);assert row[1]=='0711GOJMSQ1' and row[15]==text
            assert wb['Принятые'].max_row-1==len(s.projection().accepted)
            same=[r for r in b.projection.accepted if r.key[-1] in ('A','B')];assert len(same)==2
            assert find(wb['Принятые'],same[0].link)!=find(wb['Принятые'],same[1].link)
        finally:wb.close()
        s.undo(entry(s,'MSQ_LOWER',True),'Отмена исправления',op());b,wb=export(s,'correction-undone.xlsx')
        try:assert find(wb['Требуют уточнения'],original.link)[3]==text
        finally:wb.close()
    with CorrectionSession(structure_copy) as s:
        assert entry(s,'MSQ_LOWER').history[-1]['kind']=='undo'
        b,wb=export(s,'correction-reopened.xlsx');wb.close()


def test_real_exclusion_export_undo_export_reopen_only_active_manual(structure_copy):
    with CorrectionSession(structure_copy) as s:
        original=entry(s,'MSQ_LOWER');s.exclude(original,'Это не рейс, подтверждено',op())
        b,wb=export(s,'excluded.xlsx')
        try:
            row=find(wb['Исключённые вручную'],original.link);assert row[5]=='Это не рейс, подтверждено'
            assert len(b.projection.excluded)==wb['Исключённые вручную'].max_row-1
            assert all('EMPTY' not in row[-1] for row in list(wb['Исключённые вручную'].values)[1:])
        finally:wb.close()
    with CorrectionSession(structure_copy) as s:
        excluded=next(r for r in s.projection().excluded if r.key[-1]=='MSQ_LOWER');s.undo_exclusion(excluded,'Возврат в уточнение',op())
        b,wb=export(s,'exclusion-undone.xlsx')
        try:
            assert find(wb['Требуют уточнения'],original.link)
            assert all(row[-1]!=original.link for row in list(wb['Исключённые вручную'].values)[1:])
        finally:wb.close()
    with CorrectionSession(structure_copy) as s:assert entry(s,'MSQ_LOWER').history[-1]['kind']=='undo'


def test_source_change_keeps_stale_correction_out_of_accepted(structure_copy):
    with CorrectionSession(structure_copy) as s:
        accepted=entry(s,'LOWER',True);run=s.store.start_run(SCOPE,'browser')
        s.store.observe(run,op(),MessageObservation(key('LOWER'),NOW+timedelta(minutes=1),TextReading('complete','Новый исходный текст без номера')));s.store.finish_run(run,'succeeded')
        b,wb=export(s,'stale.xlsx')
        try:
            row=find(wb['Требуют уточнения'],accepted.link);assert 'Исходная версия изменилась' in row[5]
            assert all(row[-1]!=accepted.link for row in list(wb['Принятые'].values)[1:])
        finally:wb.close()


def test_unknown_org_and_future_transfer_use_flight_date(structure_copy):
    with CorrectionSession(structure_copy) as s:
        s.add_terminal(operation_key=op(),code='Z99',name='Неполная карточка',country_ref='BY')
        s.add_terminal(operation_key=op(),code='Z98',name='Другая карточка',country_ref='RU',drafts=dict(region=[dict(code='NEW-REG',name='Новый регион',country_ref='RU')]))
        s.store.change_terminal_membership(operation_key=op(),code='GOJ',mode='transfer',from_date='2030-01-01',organization_state='region_direct',region_code='NEW-REG',reason='Подтверждённый будущий перевод')
        run=s.store.start_run(SCOPE,'browser')
        for name,text,day in [('ORG_UNKNOWN','0711GOJZ991','2026-11-07T10:00'),('FUTURE','0711GOJMOI1','2030-11-07T10:00')]:
            s.store.observe(run,op(),MessageObservation(key(name),NOW,TextReading('complete',text),message_time=MessageTimeReading('Синтетическое время',day,'minute','+03:00')))
        s.store.finish_run(run,'succeeded');b,wb=export(s,'historical.xlsx')
        try:
            a=entry(s,'A',True);old=find(wb['Принятые'],a.link);assert old[5]=='Демонстрационный регион'
            unknown=find(wb['Принятые'],entry(s,'ORG_UNKNOWN',True).link);assert unknown[10:12]==('Принадлежность не определена','Принадлежность не определена')
            future=find(wb['Принятые'],entry(s,'FUTURE',True).link);assert future[5]=='Новый регион' and future[6]=='Без дивизиона'
        finally:wb.close()


def test_snapshot_remains_consistent_while_an_independent_sqlite_writer_waits(structure_copy,monkeypatch):
    import max_logistics_collector.storage.directory as directory
    with CorrectionSession(structure_copy) as s:
        original=s.saved_snapshot();started=threading.Event();finished=threading.Event();errors=[]
        def writer():
            try:
                # An independent SQLite client does not run the managed-open preflight.
                with closing(sqlite3.connect(structure_copy/'messages.sqlite3',autocommit=True,timeout=5)) as db:
                    db.execute('PRAGMA foreign_keys=ON');store=Store(db)
                    started.set();run=store.start_run(SCOPE,'browser')
                    store.observe(run,op(),MessageObservation(key('A'),NOW+timedelta(minutes=2),TextReading('complete','0711GOJMOI1 Новый текст')))
                    store.finish_run(run,'succeeded')
            except BaseException as exc:errors.append(exc)
            finally:finished.set()
        real=directory.snapshot;threads=[]
        def hook(store):
            thread=threading.Thread(target=writer);threads.append(thread);thread.start()
            assert started.wait(3),errors
            time.sleep(.1);assert not finished.is_set(),errors  # COMMIT cannot pass the reader's snapshot.
            return real(store)
        with monkeypatch.context() as m:
            m.setattr(directory,'snapshot',hook);detached=s.saved_snapshot()
        for thread in threads:thread.join(10);assert not thread.is_alive()
        assert not errors and finished.is_set()
        assert detached==original
        fresh=s.saved_snapshot();assert fresh.messages[0].current_version.text=='0711GOJMOI1 Новый текст'
        old_book=prepare_export(detached,ui_offset='+03:00');new_book=prepare_export(fresh,ui_offset='+03:00')
        assert old_book.sheets['Принятые'][1][15]!=new_book.sheets['Принятые'][1][15]
        write_export(old_book,structure_copy/'coherent-old-snapshot.xlsx')

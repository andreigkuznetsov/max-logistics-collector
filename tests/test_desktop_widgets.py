"""Presentation contracts: layouts, keyboard details, source cards and 255-char reasons."""
from dataclasses import replace
import pytest
pytest.importorskip('PySide6',reason='Install desktop extra for native Qt tests')
from PySide6.QtCore import Qt,QPoint
from PySide6.QtGui import QDesktopServices
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLineEdit,QLabel,QPlainTextEdit,QPushButton
from max_logistics_collector.desktop_widgets import ActionDialog,MessageCard
from max_logistics_collector.desktop_workspace import DesktopSession
from tests.test_desktop import app,workspace,show,select,click,perform,details


def test_main_window_resizes_table_and_wraps_whole_buttons(app,workspace):
    _,target=workspace
    with DesktopSession(target,enable_cases=True) as s:
        w=show(app,s)
        try:
            assert w.findChild(QLineEdit,'reason') is None and w.findChild(QPlainTextEdit,'actionReason') is None
            assert w.findChild(QLabel,'fullText') is None and not w.details_windows
            buttons=[w.link_button,w.merge_button,w.reload_button,w.split_button,w.unlink_button]
            w.resize(1600,900);QTest.qWait(100)
            assert len({b.y() for b in buttons})==1 and [b.x() for b in buttons]==sorted(b.x() for b in buttons)
            assert buttons[0].x()==w.table.x()
            for mode in ('normal','maximized','small','taller'):
                if mode=='maximized':w.showMaximized()
                else:w.showNormal();w.resize(650 if mode in ('small','taller') else 1500,900 if mode=='taller' else 650)
                QTest.qWait(120);app.processEvents()
                for button in buttons:
                    assert button.isVisible() and w.centralWidget().rect().contains(button.geometry())
                    assert button.width()>=button.sizeHint().width()
                assert w.undo_button.y()>w.table.geometry().bottom()
                assert w.undo_button.y()-w.table.geometry().bottom()<35
                assert all(w.table.rowHeight(r)<60 for r in range(w.table.rowCount()))
                if mode=='small':
                    assert len({b.y() for b in buttons})>1;assert w.table.columnWidth(3)==180;small=w.table.height()
                if mode=='taller':assert w.table.height()-small>=230
            w.showNormal();w.resize(1500,800);QTest.qWait(80)
            assert sum(w.table.columnWidth(c) for c in range(6))==w.table.viewport().width()
        finally:w.close()


def test_details_doubleclick_enter_full_text_replies_history_and_card_links(app,workspace,monkeypatch):
    opened=[];monkeypatch.setattr(QDesktopServices,'openUrl',lambda url:opened.append(url.toString()) or True)
    original=DesktopSession.messages
    def varied(s):
        return [replace(r,current_version=replace(r.current_version,text=('Zebra '+('Long line\n'*80)+'UNIQUE TAIL' if r.source_message_id=='A' else 'Alpha '+r.source_message_id),author_name=r.source_message_id)) for r in original(s)]
    monkeypatch.setattr(DesktopSession,'messages',varied)
    _,target=workspace
    with DesktopSession(target,enable_cases=True) as s:
        w=show(app,s)
        try:
            select(w,['A','B']);perform(w,w.link_button,'Example event')
            for column in (2,3,5):
                for order in (Qt.SortOrder.AscendingOrder,Qt.SortOrder.DescendingOrder):
                    w.search.clear();w.table.sortItems(column,order);w.search.setText('https://max.ru/c/TEST/A')
                    assert w.table.rowCount()==1;select(w,['A']);rect=w.table.visualItemRect(w.table.item(0,3))
                    QTest.mouseDClick(w.table.viewport(),Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,rect.center());app.processEvents()
                    d=next(iter(w.details_windows.values()));cards=d.findChildren(MessageCard)
                    assert cards[0].key[3]=='A' and cards[0].text.text().endswith('UNIQUE TAIL')
                    assert {c.key[3] for c in cards}=={'A','REPLY'}
                    assert d.tabs.count()==2 and 'Example event' in d.history.toPlainText()
                    assert not d.toggle.isChecked() and not d.technical.isVisible()
                    for card in cards:
                        click(card.copy_button);assert app.clipboard().text()==card.link.text() and card.feedback.text()=='Скопировано'
                        click(card.open_button);assert opened[-1]==card.link.text() and d.isVisible()
                    click(d.toggle);assert d.technical.isVisible() and 'Полный ключ' in d.technical.toPlainText()
                    d.close();app.processEvents()
            w.search.setText('UNIQUE TAIL');d=details(w,'A');assert d.isVisible() and not d.toggle.isChecked()
        finally:w.close();app.processEvents()


@pytest.mark.parametrize('kind',['link','merge','split','unlink','undo'])
def test_all_action_dialogs_reason_boundaries_and_cancel(app,workspace,kind):
    _,target=workspace
    with DesktopSession(target,enable_cases=True,enable_case_adjustments=True) as s:
        w=show(app,s)
        try:
            if kind=='merge':
                for value in ('A','B'):select(w,[value]);perform(w,w.link_button,'Independent')
                select(w,['A','B']);button=w.merge_button
            elif kind in ('split','unlink','undo'):
                select(w,['A','B','C','REPLY']);perform(w,w.link_button,'Whole event');select(w,['A','B'])
                button={'split':w.split_button,'unlink':w.unlink_button,'undo':w.undo_button}[kind]
            else:select(w,['A','B']);button=w.link_button
            before=s.cases()
            def check(d):
                assert d.reason.toPlainText()=='' and d.counter.text()=='0/255'
                assert d.findChildren(MessageCard) and not d.apply_button.isEnabled()
                for value in ('','   ','x'*256):
                    d.reason.setPlainText(value);assert not d.apply_button.isEnabled()
                    d.accept();assert d.isVisible() and s.cases()==before
                assert d.counter.text()=='256/255' and d.counter.width()>=d.counter.fontMetrics().horizontalAdvance('256/255')
            perform(w,button,'Cancel',accept=False,check=check);assert s.cases()==before
            perform(w,button,'x'*255,check=lambda d:assert_blank(d))
            assert s.cases()['decisions'][-1]['reason']=='x'*255
        finally:w.close()


def assert_blank(d):assert d.reason.toPlainText()==''


def test_many_cards_scroll_independently_and_browser_copy_keep_reason(app,monkeypatch):
    opened=[];monkeypatch.setattr(QDesktopServices,'openUrl',lambda url:opened.append(url.toString()) or True)
    messages=[dict(key=('max','max_link','TEST',str(i)),date='2026-11-12 10:00',author='Test author '+str(i),text='Test text '+str(i),link='https://max.ru/c/TEST/'+str(i)) for i in range(50)]
    d=ActionDialog('Тест действия','50 тестовых сообщений',messages);d.setModal(True);d.resize(640,600);d.show()
    try:
        assert QTest.qWaitForWindowExposed(d,5000);app.processEvents()
        d.reason.setPlainText('Keep this reason');cards=d.findChildren(MessageCard)
        assert d.cards.verticalScrollBar().maximum()>0
        for index in (0,49):
            card=cards[index];d.cards.ensureWidgetVisible(card);app.processEvents()
            assert card.link.isReadOnly()
            click(card.copy_button);assert app.clipboard().text()==messages[index]['link'] and card.feedback.text()=='Скопировано'
            click(card.open_button);assert opened[-1]==messages[index]['link'] and d.isVisible()
            assert d.reason.toPlainText()=='Keep this reason'
            assert d.rect().contains(d.reason.geometry()) and d.rect().contains(d.buttons.geometry())
        d.reason.setPlainText('😀'*255);assert d.counter.text()=='255/255' and d.apply_button.isEnabled()
        d.reason.setPlainText('😀'*256);assert d.counter.text()=='256/255' and not d.apply_button.isEnabled()
    finally:d.close();app.processEvents()


def test_new_action_starts_empty_and_link_cards_include_existing_members(app,workspace):
    _,target=workspace
    with DesktopSession(target,enable_cases=True) as s:
        w=show(app,s)
        try:
            select(w,['A','B']);perform(w,w.link_button,'First')
            select(w,['A','C'])
            def check(d):
                assert_blank(d);assert {c.key[3] for c in d.findChildren(MessageCard)}=={'A','B','C'}
            perform(w,w.link_button,'Second',check=check)
            perform(w,w.undo_button,'Undo second',check=assert_blank)
        finally:w.close()


def test_write_and_refresh_failure_disable_every_action(app,workspace,monkeypatch):
    from max_logistics_collector.storage import StorageError
    _,target=workspace
    with DesktopSession(target,enable_cases=True,enable_case_adjustments=True) as s:
        w=show(app,s)
        try:
            select(w,['A','B'])
            monkeypatch.setattr(s.store,'link_case_messages',lambda *a,**kw:(_ for _ in ()).throw(StorageError('write fault')))
            monkeypatch.setattr(s,'cases',lambda:(_ for _ in ()).throw(StorageError('read fault')))
            perform(w,w.link_button,'Reason')
            assert 'перечитать БД не удалось' in w.status.text()
            assert all(not b.isEnabled() for b in (w.link_button,w.merge_button,w.split_button,w.unlink_button,w.undo_button))
        finally:w.close()


def test_cancelled_action_dialogs_release_cards_and_clipboard_timers(app,workspace):
    from PySide6.QtCore import QCoreApplication,QEvent
    _,target=workspace
    with DesktopSession(target,enable_cases=True) as s:
        w=show(app,s)
        try:
            select(w,['A','B']);before=s.cases()
            for _ in range(5):
                perform(w,w.link_button,'Unsaved draft',accept=False)
                QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);app.processEvents()
                assert not w.findChildren(ActionDialog)
            assert s.cases()==before
        finally:w.close()


@pytest.mark.parametrize('kind',['link','split'])
def test_stale_refusal_discards_old_preview_and_new_command_uses_current_members(app,workspace,kind):
    from tests.test_cases import KEYS
    _,target=workspace
    with DesktopSession(target,enable_cases=True,enable_case_adjustments=True) as s:
        w=show(app,s)
        try:
            if kind=='split':
                select(w,['A','B','C','REPLY']);perform(w,w.link_button,'Original four')
            select(w,['A','B']);button=w.link_button if kind=='link' else w.split_button
            revision=s.cases()['revision']
            def external_change(d):
                if kind=='link':s.store.link_case_messages([KEYS[0],KEYS[2]],reason='Concurrent state change',operation_key='external',expected_revision=revision)
                else:s.store.unlink_case_messages([KEYS[2]],reason='Concurrent state change',operation_key='external',expected_revision=revision)
            perform(w,button,'Original request',check=external_change)
            assert 'Состав изменился' in w.status.text() and w.pending is None and w.pending_context is None
            assert s.cases()['revision']==revision+1
            def current(d):
                assert_blank(d);assert d.findChild(QLabel,'retryNotice') is None
                if kind=='link':
                    assert {c.key[3] for c in d.findChildren(MessageCard)}=={'A','B','C'}
                    assert 'Будет создан' not in d.summary.text()
                else:assert 'выбрано 2 из 3; останется 1' in d.summary.text()
            perform(w,button,'Reviewed current composition',check=current)
            assert s.cases()['revision']==revision+2
        finally:w.close()

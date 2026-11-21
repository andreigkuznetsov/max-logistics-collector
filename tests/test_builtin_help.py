"""Offline help behavior and delivered content, with no live MAX or user workspace."""
from pathlib import Path
import hashlib
import importlib.util
import json
import re
import pytest
from max_logistics_collector.help_dialog import help_root, local_resource, read_help, HelpContentError, make_help_dialog


def test_all_agreed_chapters_scenarios_and_real_images():
    root=help_root();sections,html=read_help(root)
    assert len(sections)==13
    data=json.loads((root/'content.json').read_text(encoding='utf8'))
    cases=[case for section in data['sections'] for case in section['scenarios']]
    assert len(cases)==25
    for case in cases:
        assert all(case.get(key) for key in ('id','title','start','steps','result','cancel'))
        assert len(case['steps'])>=2
    assert {'catalog-correct','catalog-transfer','catalog-drafts','catalog-archive','catalog-restore'} <= {c['id'] for c in cases}
    media=json.loads((root/'screenshots.json').read_text(encoding='utf8'))
    assert media['fixture']=='SYNTHETIC-CHAT-V1' and len(media['screens'])==20
    declared={s['file']:s for s in media['screens']}
    referenced=set(re.findall(r'src="images/([^"<>]+)"',html))
    assert referenced==declared.keys()
    for name in referenced:
        path=local_resource(root,'images/'+name)
        assert hashlib.sha256(path.read_bytes()).hexdigest()==declared[name]['sha256']
        assert path.read_bytes().startswith(b'\x89PNG\r\n\x1a\n')
        assert declared[name]['elements']
    assert not re.search(r'(?:src|href)="(?:https?:|//|data:)',html,re.I)
    assert not re.search(r'<(?:script|iframe|object)\b',html,re.I)


@pytest.mark.parametrize('name',['../AGENTS.md','/guide.html','images/../../a','file:guide.html','https://example.org/a','images\\x.png','images//x.png','./guide.html','images/./x.png','a\x00b'])
def test_resource_cannot_escape_package(name):
    with pytest.raises(HelpContentError):local_resource(help_root(),name)


def test_missing_resource_and_corrupt_contents(tmp_path):
    with pytest.raises(HelpContentError):read_help(tmp_path)
    (tmp_path/'toc.json').write_text('[]',encoding='utf8')
    (tmp_path/'guide.html').write_text('<html></html>',encoding='utf8')
    with pytest.raises(HelpContentError):read_help(tmp_path)


def test_generated_documents_match_one_source():
    source=Path(__file__).resolve().parents[1]
    spec=importlib.util.spec_from_file_location('build_help_content',source/'tools/build_help_content.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    root=help_root();data=json.loads((root/'content.json').read_text(encoding='utf8'))
    html,toc,text=module.render(data)
    assert (root/'guide.html').read_text(encoding='utf8')==html
    assert (root/'toc.json').read_text(encoding='utf8')==toc
    assert (source/'docs/customer/USER-GUIDE-RU.txt').read_text(encoding='utf8')==text
    package=(source/'pyproject.toml').read_text(encoding='utf8')
    assert all(pattern in package for pattern in ('data/help/*.json','data/help/*.html','data/help/images/*.png'))


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    instance=QApplication.instance() or QApplication([])
    yield instance
    instance.processEvents()


def test_native_contents_global_cyrillic_search_navigation_and_internal_zoom(app):
    from PySide6.QtCore import QUrl,Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QPushButton
    dialog=make_help_dialog();dialog.show();app.processEvents()
    try:
        assert dialog.toc.topLevelItemCount()==13
        item=dialog.toc.topLevelItem(8)
        assert item.childCount()==11
        dialog.toc.setCurrentItem(item.child(4));app.processEvents()
        assert dialog.browser.verticalScrollBar().value()>0
        dialog.search.setText('ПРИЧИН');app.processEvents()
        assert dialog.browser.textCursor().selectedText().casefold()=='причин'
        first=dialog.browser.textCursor().selectionStart()
        QTest.keyClick(dialog.search,Qt.Key.Key_Return);app.processEvents()
        assert dialog.browser.textCursor().selectionStart()!=first
        dialog.findChild(QPushButton,'helpFindPrevious').click()
        assert dialog.browser.textCursor().selectionStart()==first
        dialog.search.setText('абракадабра_несуществующая')
        assert 'не найдено' in dialog.result.text()
        dialog.activate_link(QUrl('images/terminal-correct.png'));app.processEvents()
        viewer=dialog.image_dialog
        assert viewer is not None and viewer.isVisible() and viewer.parent()==dialog
        factor=viewer.factor
        viewer.findChild(QPushButton,'helpImageZoomIn').click();assert viewer.factor>factor
        viewer.findChild(QPushButton,'helpImageActual').click();assert viewer.factor==1
        viewer.findChild(QPushButton,'helpImageFit').click();assert viewer.factor<=1
        viewer.reject()
        for url in ('https://example.org','file:///C:/Windows/win.ini','../guide.html','images/terminal-correct.png?x=1'):
            dialog.activate_link(QUrl(url));assert 'недоступен' in dialog.result.text()
        QTest.keyClick(dialog,Qt.Key.Key_Escape);assert not dialog.isVisible()
    finally:dialog.close()


def test_main_button_f1_reuses_help_and_leaves_synthetic_database_unchanged(app,tmp_path):
    from max_logistics_collector.synthetic_demo import prepare_workspace
    from max_logistics_collector.flight_corrections import CorrectionSession
    from max_logistics_collector.offline_desktop import make_window
    from PySide6.QtWidgets import QPushButton
    from PySide6.QtGui import QShortcut
    workspace=prepare_workspace(tmp_path/'synthetic')
    database=workspace/'messages.sqlite3'
    with CorrectionSession(workspace) as controller:
        before=hashlib.sha256(database.read_bytes()).hexdigest()
        decisions=controller.store.flight_decision_snapshot()
        window=make_window(controller.projection(),controller);window.show();app.processEvents()
        try:
            window.findChild(QPushButton,'openHelp').click();app.processEvents()
            help=window._help_dialog;assert help.isVisible()
            help.search.setText('перевод');help.reject()
            shortcuts=[s for s in window.findChildren(QShortcut) if s.key().toString()=='F1']
            assert len(shortcuts)==1
            shortcuts[0].activated.emit();app.processEvents()
            assert window._help_dialog is help and help.isVisible()
            assert controller.store.flight_decision_snapshot()==decisions
            assert hashlib.sha256(database.read_bytes()).hexdigest()==before
            help.reject()
        finally:window.close()


def test_missing_help_warns_without_changing_main(app,tmp_path,monkeypatch):
    from max_logistics_collector import help_dialog
    from max_logistics_collector.offline_desktop import make_window
    from PySide6.QtWidgets import QMessageBox
    from types import SimpleNamespace
    projection=SimpleNamespace(accepted=(),clarification=(),excluded=(),not_included=0)
    notices=[]
    monkeypatch.setattr(help_dialog,'help_root',lambda:tmp_path/'missing')
    monkeypatch.setattr(QMessageBox,'warning',lambda *args:notices.append(args))
    window=make_window(projection)
    try:
        window.open_help()
        assert window._help_dialog is None
        assert notices and 'Помощь недоступна' in notices[0][1]
    finally:window.close()

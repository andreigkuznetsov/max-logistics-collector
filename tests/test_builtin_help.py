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
    assert len(sections)==14
    data=json.loads((root/'content.json').read_text(encoding='utf8'))
    cases=[case for section in data['sections'] for case in section['scenarios']]
    assert len(cases)==34
    for case in cases:
        assert all(case.get(key) for key in ('id','title'))
        if case['id'] in {'problem-about-report', 'problem-max-login'}:
            assert case['paragraphs']
        else:
            assert case['start'] and len(case['steps']) >= 2
            if case['id'] != 'problem-refresh-report':
                assert case['result'] and case['trouble']
    assert {'catalog-correct','catalog-transfer','catalog-drafts','catalog-archive','catalog-restore'} <= {c['id'] for c in cases}
    media=json.loads((root/'screenshots.json').read_text(encoding='utf8'))
    assert media['fixture']=='SYNTHETIC-CHAT-V1' and len(media['screens'])==27
    declared={s['file']:s for s in media['screens']}
    referenced=set(re.findall(r'src="images/([^"<>]+)"',html))
    assert referenced==declared.keys()
    for name in referenced:
        path=local_resource(root,'images/'+name)
        assert hashlib.sha256(path.read_bytes()).hexdigest()==declared[name]['sha256']
        assert path.read_bytes().startswith(b'\x89PNG\r\n\x1a\n')
        image = declared[name]
        assert image['elements']
        assert [mark['number'] for mark in image['annotations']]==list(range(1,len(image['elements'])+1))
        for mark in image['annotations']:
            x,y,w,h=mark['rect']
            assert w>0 and h>0 and 0<=x<=image['width']-w and 0<=y<=image['height']-h
            assert mark['text']
            bx,by,bw,bh = mark['badge']
            assert 0<=bx<=image['width']-bw and 0<=by<=image['height']-bh
            assert bx+bw<=x or x+w<=bx or by+bh<=y or y+h<=by
            sx,sy,ex,ey = mark['line']
            assert (sx==ex or sy==ey) and abs(sx-ex)+abs(sy-ey)<=34
            assert x<=ex<x+w and y<=ey<y+h
            assert ex in (x,x+w-1) or ey in (y,y+h-1)
    assert not re.search(r'(?:src|href)="(?:https?:|//|data:)',html,re.I)
    assert not re.search(r'<(?:script|iframe|object)\b',html,re.I)
    assert html.count('На изображении — ')==len(referenced)
    assert html.index('images/flight-action.png') < html.index('images/flight-correction.png')
    assert html.index('images/author-suggestions.png') < html.index('images/author-edit.png')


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
        assert dialog.toc.topLevelItemCount()==14
        item=dialog.toc.topLevelItem(9)
        assert item.childCount()==14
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

@pytest.mark.parametrize('pictures', [False, True])
def test_all_headings_and_text_blocks_reflow_at_standard_and_narrow_sizes(app,tmp_path,pictures):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QTextCursor
    from PySide6.QtWidgets import QPushButton
    root = help_root()
    if not pictures:
        index = (root/'toc.json').read_bytes()
        html = re.sub(r'<a href="images/[^"]+"><img [^>]+></a>', '', (root/'guide.html').read_text(encoding='utf8'))
        root = tmp_path
        (root/'toc.json').write_bytes(index)
        (root/'guide.html').write_text(html,encoding='utf8')
    dialog = make_help_dialog(root=root)
    dialog.show()
    try:
        document = dialog.browser.document()
        expected = document.toPlainText()
        nodes = []
        for index in range(dialog.toc.topLevelItemCount()):
            chapter = dialog.toc.topLevelItem(index)
            nodes.extend([chapter, *(chapter.child(i) for i in range(chapter.childCount()))])
        heights = []
        for width in (dialog.width(), 710, 1100, 710):
            dialog.resize(width, min(dialog.height(), 640))
            app.processEvents()
            layout = document.documentLayout()
            layout.documentSize()
            assert document.toPlainText() == expected
            assert dialog.browser.horizontalScrollBar().maximum() == 0
            heights.append(layout.documentSize().height())
            for item in nodes:
                dialog.toc.setCurrentItem(item)
                app.processEvents()
                heading = document.find(item.text(0), QTextCursor(document)).block()
                while heading.isValid() and heading.text() != item.text(0):
                    heading = heading.next()
                assert heading.isValid(), item.text(0)
                center = layout.blockBoundingRect(heading).center().y()
                viewport_top = dialog.browser.verticalScrollBar().value()
                assert viewport_top <= center <= viewport_top + dialog.browser.viewport().height(), item.text(0)
            block = document.begin()
            previous = 0
            while block.isValid():
                bounds = layout.blockBoundingRect(block)
                assert bounds.top() >= previous - 1, block.text()
                if block.text():
                    assert bounds.height() > 0, block.text()
                if block.text().strip() != '\ufffc':
                    lines = block.layout()
                    for line_index in range(lines.lineCount()):
                        line = lines.lineAt(line_index)
                        assert line.naturalTextRect().right() <= dialog.browser.viewport().width() + 1, block.text()
                previous = bounds.bottom()
                block = block.next()
        assert heights[1] > heights[2]
        assert heights[1] == heights[3]
    finally:
        dialog.close()

def test_each_illustration_opens_from_the_visible_document(app):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QTextCursor
    from PySide6.QtTest import QTest
    dialog = make_help_dialog()
    dialog.show()
    app.processEvents()
    browser = dialog.browser
    document = browser.document()
    links = []
    block = document.begin()
    while block.isValid():
        iterator = block.begin()
        while not iterator.atEnd():
            fragment = iterator.fragment()
            fmt = fragment.charFormat()
            if fmt.isImageFormat():
                links.append((fragment.position(), fmt.anchorHref()))
            iterator += 1
        block = block.next()
    try:
        assert len(links) == 27
        for position, link in links:
            cursor = QTextCursor(document)
            cursor.setPosition(position)
            browser.setTextCursor(cursor)
            browser.ensureCursorVisible()
            app.processEvents()
            corner = browser.cursorRect(cursor)
            # The cursor is at the left edge of the linked image.
            point = QPoint(corner.x()+12, max(3, corner.center().y()))
            assert browser.anchorAt(point).endswith(link), link
            QTest.mouseClick(browser.viewport(), Qt.MouseButton.LeftButton, pos=point)
            app.processEvents()
            viewer = dialog.image_dialog
            assert viewer is not None and viewer.isVisible(), link
            QTest.keyClick(viewer, Qt.Key.Key_Escape)
            assert not viewer.isVisible()
    finally:
        dialog.close()

def test_problem_report_routes_have_separate_headings_and_search_entries(app):
    dialog = make_help_dialog()
    dialog.show()
    app.processEvents()
    try:
        nodes = dialog.toc_items
        chapter = nodes['chapter-12']
        routes = {
            'problem-refresh-report': 'Сохранить отчёт из окна обновления',
            'problem-about-report': 'Сохранить отчёт через «О программе»',
            'problem-max-login': 'Если приложение просит войти в MAX',
        }
        assert [chapter.child(i).text(0) for i in range(chapter.childCount())] == list(routes.values())
        for anchor, title in routes.items():
            dialog.search.setText(title)
            assert dialog.result.text() == 'Найдено: 1'
            assert dialog.toc.currentItem() is nodes[anchor]
            assert not chapter.isHidden()
            assert all(nodes[key].isHidden() == (key != anchor) for key in routes)

        dialog.search.setText('Передайте сам ZIP-файл в поддержку')
        assert dialog.result.text() == 'Найдено: 1'
        assert dialog.toc.currentItem() is nodes['problem-refresh-report']
        dialog.search.clear()
        assert all(not nodes[key].isHidden() for key in routes)
    finally:
        dialog.close()


def test_search_count_parent_scope_and_reset(app):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtGui import QTextCursor
    dialog = make_help_dialog()
    dialog.show()
    try:
        tree = dialog.toc
        nodes = dialog.toc_items
        dialog.search.setText('ПЛОМБА')
        doc = dialog.browser.document()
        cursor = QTextCursor(doc)
        total = 0
        while not (cursor := doc.find('пломба',cursor)).isNull():
            total += 1
        assert total > 1
        assert dialog.result.text()==f'Найдено: {total}'
        assert not nodes['application-interface'].isHidden()
        assert not nodes['main-window'].isHidden()
        assert nodes['window-controls'].isHidden()
        assert nodes['chapter-1'].isHidden()
        QTest.keyClick(dialog.search,Qt.Key.Key_Return)
        assert dialog.result.text()==f'Найдено: {total}'
        assert dialog.match_index==1
        dialog.search_buttons[0].click()
        dialog.search_buttons[0].click()
        assert dialog.result.text()==f'Найдено: {total}'
        assert dialog.match_index==total-1
        dialog.search_buttons[1].click()
        assert dialog.result.text()==f'Найдено: {total}'
        assert dialog.match_index==0
        dialog.search.setText('Интерфейс приложения')
        assert not nodes['application-interface'].isHidden()
        assert nodes['window-controls'].isHidden()
        dialog.search.setText('несуществующая строка abc123')
        assert 'Совпадений не найдено' in dialog.result.text()
        assert all(node.isHidden() for node in nodes.values())
        assert not dialog.browser.textCursor().hasSelection()
        dialog.search.clear()
        assert all(not node.isHidden() for node in nodes.values())
        assert not any(button.isEnabled() for button in dialog.search_buttons)
    finally:
        dialog.close()


def test_native_maximize_restore_and_fit_when_owner_is_at_screen_edge(app):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QWidget
    owner = QWidget()
    area = owner.screen().availableGeometry()
    owner.setGeometry(area.right()-480, area.top()+30, 460, 350)
    owner.show()
    dialog = make_help_dialog(owner)
    try:
        dialog.show()
        app.processEvents()
        assert dialog.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint
        original = dialog.geometry()
        assert area.contains(dialog.frameGeometry()), (area,dialog.frameGeometry())
        dialog.showMaximized()
        app.processEvents()
        assert dialog.isMaximized()
        assert abs(dialog.width()-area.width()) <= 20
        assert dialog.browser.horizontalScrollBar().maximum() == 0
        dialog.showNormal()
        app.processEvents()
        assert not dialog.isMaximized()
        assert dialog.geometry()==original
        assert area.contains(dialog.frameGeometry())
    finally:
        dialog.close()
        owner.close()

def test_image_viewer_starts_on_image_then_tab_focuses_zoom_button(app):
    from PySide6.QtCore import QUrl, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QPushButton
    dialog = make_help_dialog()
    dialog.show()
    try:
        dialog.activate_link(QUrl('images/refresh-period.png'))
        viewer = dialog.image_dialog
        viewer.activateWindow()
        app.processEvents()
        assert viewer.focusWidget() is viewer.scroll
        assert not any(b.isDefault() for b in viewer.findChildren(QPushButton))
        QTest.keyClick(viewer.scroll, Qt.Key.Key_Tab)
        button = viewer.findChild(QPushButton,'helpImageZoomOut')
        assert viewer.focusWidget() is button
        before = viewer.factor
        QTest.keyClick(button, Qt.Key.Key_Space)
        assert viewer.factor < before
        viewer.close()
    finally:
        dialog.close()

"""Actual Qt geometry, font growth and responsive controls; synthetic data only."""
import json
import os
import pytest
pytest.importorskip('PySide6')
from PySide6.QtCore import Qt,QPoint
from PySide6.QtGui import QFont
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (QAbstractSpinBox,QComboBox,QDialog,QLineEdit,
    QPushButton,QDateEdit,QVBoxLayout,QWidget,QApplication,QStyle,
    QStyleOptionFrame,QStyleOptionComboBox)
from tests.test_offline_desktop import app
from tests.test_terminal_desktop import terminal_window
from tests.test_terminal_structure import structure_copy
from tests.test_terminal_directory import directory_copy
from tests.test_flight_exclusions import exclusion_copy
from tests.test_flight_corrections import editable
from tests.test_button_style112 import exposed
from tests.test_desktop import workspace


def controls(dialog):
    return [c for c in dialog.findChildren(QWidget)
        if isinstance(c,(QPushButton,QLineEdit,QComboBox,QAbstractSpinBox)) and c.isVisible()
        and not (isinstance(c,QLineEdit) and isinstance(c.parentWidget(),(QComboBox,QAbstractSpinBox)))]


def check_controls(dialog,expected_height=None):
    found=controls(dialog);assert found
    buttons=[c for c in found if isinstance(c,QPushButton)]
    assert buttons
    height=expected_height or buttons[0].height()
    for c in found:
        assert c.height()==height,(dialog.objectName(),c.objectName(),type(c).__name__,c.height(),height,c.sizeHint().height(),c.fontMetrics().height(),c.font().toString())
        assert c.height()>=c.sizeHint().height(),(c.objectName(),c.height(),c.sizeHint().height())
        assert c.maximumHeight()==16777215
        assert c.font()==buttons[0].font(),(c.objectName(),c.font().toString(),buttons[0].font().toString())
        if isinstance(c,QPushButton):
            assert c.width()>=c.sizeHint().width(),(dialog.objectName(),c.text())
            assert c.width()>=c.fontMetrics().horizontalAdvance(c.text().replace('&',''))+18
        else:
            # Text fields may scroll horizontally; their vertical text must fit.
            editor=c.lineEdit() if isinstance(c,(QComboBox,QAbstractSpinBox)) else c
            if editor:
                assert editor.contentsRect().height()>=editor.fontMetrics().height()
            if isinstance(c,QLineEdit):
                option=QStyleOptionFrame();c.initStyleOption(option)
                area=c.style().subElementRect(QStyle.SubElement.SE_LineEditContents,option,c)
                assert area.height()>=c.fontMetrics().height()
            elif isinstance(c,QComboBox):
                option=QStyleOptionComboBox();c.initStyleOption(option)
                area=c.style().subControlRect(QStyle.ComplexControl.CC_ComboBox,option,QStyle.SubControl.SC_ComboBoxEditField,c)
                assert area.height()>=c.fontMetrics().height()
    return height


def test_native_main_sizes_wrap_and_table_space(terminal_window,tmp_path):
    from max_logistics_collector.terminal_desktop import make_directory_dialog
    w,s=terminal_window
    from max_logistics_collector.terminal_desktop import unknown_codes
    w.tabs.setCurrentIndex(1)
    table=w.tables[1]
    codes={r['code'] for r in s.directory()['entries']}
    row=next(i for i in range(table.rowCount()) if unknown_codes(table.item(i,0).data(Qt.ItemDataRole.UserRole),codes))
    table.setCurrentCell(row,0);table.selectRow(row);QTest.qWait(20)
    assert w.windowHandle().screen() is not None
    assert w.windowHandle().devicePixelRatio()==pytest.approx(float(os.environ.get('QT_SCALE_FACTOR','1')))
    if os.name=='nt':assert app_platform(w)=='windows'
    rows=[t.verticalHeader().defaultSectionSize() for t in w.tables]
    expected=check_controls(w)
    assert expected==36
    actions=[b for b in (w.add_terminal_button,w.correct_button,w.exclude_button,w.undo_button,w.undo_exclusion_button) if b.isVisible()]
    observations=[]
    for width in (1280,560,1280):
        w.resize(width,820);QTest.qWait(60)
        check_controls(w,expected)
        assert width<=w.width()<=max(width,w.minimumSizeHint().width())
        assert w.tables[0].height()>300
        assert [t.verticalHeader().defaultSectionSize() for t in w.tables]==rows==[32,32,32]
        points=[b.mapTo(w,b.rect().topLeft()) for b in actions]
        if width==1280:assert len({p.y() for p in points})==1
        for b in actions:assert w.rect().contains(b.mapTo(w,b.rect().bottomRight()))
        observations.append(dict(requested_width=width,actual_width=w.width(),height=expected,table_height=w.tables[0].height()))
        assert w.grab().save(str(tmp_path/('main-'+str(width)+'.png')))
    d=make_directory_dialog(w,s,lambda *_:pytest.fail('visual check must not save'))
    exposed(d);assert check_controls(d)==expected;d.reject()
    (tmp_path/'native-metrics.json').write_text(json.dumps(dict(platform=app_platform(w),dpr=w.devicePixelRatioF(),widths=observations),indent=2))


def app_platform(widget):
    from PySide6.QtWidgets import QApplication
    return QApplication.platformName()


def test_native_focus_disabled_keep_height_and_caption(app,tmp_path):
    from max_logistics_collector.desktop_style import CONTROL_STYLE
    d=QDialog();d.setStyleSheet(CONTROL_STYLE);layout=QVBoxLayout(d)
    first=QPushButton('Первая кнопка');second=QPushButton('Изменить принадлежность')
    layout.addWidget(first);layout.addWidget(second);exposed(d)
    first.setFocus();QTest.keyClick(first,Qt.Key.Key_Tab);QTest.qWait(20)
    assert second.hasFocus();assert check_controls(d)==36
    assert second.grab().toImage().pixelColor(1,second.height()//2).name()=='#2563eb'
    assert d.grab().save(str(tmp_path/'focus.png'))
    second.setEnabled(False);QTest.qWait(20);assert check_controls(d)==36
    assert second.grab().toImage().pixelColor(second.width()//2,5).name()=='#eeeeee'
    assert d.grab().save(str(tmp_path/'disabled.png'))
    second.setEnabled(True);first.setFocus();QTest.keyClick(first,Qt.Key.Key_Tab)
    assert second.hasFocus();assert check_controls(d)==36;d.reject()


def test_native_case_window_and_owned_input_share_control_sizes(app,workspace):
    from max_logistics_collector.desktop import make_window
    from max_logistics_collector.desktop_workspace import DesktopSession
    from PySide6.QtWidgets import QInputDialog
    with DesktopSession(workspace[1]) as session:
        w=make_window(session);exposed(w);assert check_controls(w)==36
        d=QInputDialog(w);d.setLabelText('Причина отмены');d.setTextValue('Только проверка вида')
        exposed(d);assert check_controls(d)==36;d.reject();w.close()


@pytest.mark.parametrize('font_scale',[1.5,2])
def test_native_large_font_controls_grow_without_fixed_height(app,font_scale,tmp_path):
    from max_logistics_collector.desktop_style import CONTROL_STYLE
    d=QDialog();d.setStyleSheet(CONTROL_STYLE);layout=QVBoxLayout(d)
    button=QPushButton('Изменить принадлежность');line=QLineEdit('Однострочное поле')
    combo=QComboBox();combo.addItem('Выпадающий список')
    editable_combo=QComboBox();editable_combo.setEditable(True);editable_combo.addItem('Редактируемый список')
    date=QDateEdit()
    for c in (button,line,combo,editable_combo,date):layout.addWidget(c)
    font=QFont(app.font());font.setPointSizeF(font.pointSizeF()*font_scale)
    for c in d.findChildren(QWidget):
        if isinstance(c,(QPushButton,QLineEdit,QComboBox,QAbstractSpinBox)):c.setFont(font)
    exposed(d);d.adjustSize();app.processEvents()
    height=check_controls(d);assert height>36
    assert height>=button.fontMetrics().height()+20
    assert d.grab().save(str(tmp_path/('font-'+str(font_scale)+'.png')))
    d.reject()


@pytest.mark.parametrize('font_scale',[1.5,2])
def test_real_directory_header_grows_with_startup_and_control_font(terminal_window,font_scale,tmp_path):
    from max_logistics_collector.offline_desktop import make_window
    from max_logistics_collector.terminal_desktop import make_directory_dialog
    original,s=terminal_window;app=QApplication.instance();prior=QFont(app.font())
    font=QFont(prior);font.setPointSizeF(prior.pointSizeF()*font_scale)
    before=s.directory();decisions=s.store.flight_decision_snapshot()
    for mode in ('startup','explicit'):
        w=d=None
        try:
            app.setFont(font if mode=='startup' else prior)
            w=make_window(s.projection(),s);exposed(w)
            d=make_directory_dialog(w,s,lambda *_:pytest.fail('visual check must not save'));exposed(d)
            if mode=='explicit':
                for owner in (w,d):
                    for c in owner.findChildren(QWidget):
                        if isinstance(c,(QPushButton,QLineEdit,QComboBox,QAbstractSpinBox)):c.setFont(font)
            for width in (1650,560,1650):
                d.resize(width,900);QTest.qWait(40)
                height=check_controls(d);assert height>36
                assert check_controls(w)==height
                kind=d.findChild(QComboBox,'directoryKind');search=d.findChild(QLineEdit,'terminalSearch')
                assert kind.font().pointSizeF()==search.font().pointSizeF()==pytest.approx(font.pointSizeF())
                assert d.grab().save(str(tmp_path/(mode+'-'+str(width)+'.png')))
                close=d.findChild(QPushButton,'closeDirectory');box=d.findChild(QWidget,'directoryActions')
                assert close.geometry().left()>box.geometry().right()
                assert close.geometry().bottom()==d.height()-d.layout().contentsMargins().bottom()-1
                table=d.findChild(__import__('PySide6.QtWidgets',fromlist=['QTableWidget']).QTableWidget,'terminalTable')
                # At DPR1.5 plus a doubled font, Windows bounds the dialog to
                # the available screen height. Keep full data rows reachable;
                # the normal-font main-table check separately requires >300px.
                assert table.viewport().height()>=2*table.rowHeight(0)
        finally:
            if d:d.reject()
            if w:w.close()
            app.setFont(prior)
    assert s.directory()==before and s.store.flight_decision_snapshot()==decisions

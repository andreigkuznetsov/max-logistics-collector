"""Native Qt About/link/identity/icons and compact main header. No MAX activity."""
from pathlib import Path
import pytest
pytest.importorskip('PySide6')
from PySide6.QtCore import Qt,QPoint
from PySide6.QtGui import QDesktopServices,QImage,QFont
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QDialog,QLabel,QPushButton,QLineEdit,QMessageBox,QWidget
from tests.test_offline_desktop import app,window
from tests.test_offline_snapshot import saved_copy
from max_logistics_collector.about_dialog import make_about_dialog
from max_logistics_collector.app_identity import PRODUCT_NAME,AUTHOR,TELEGRAM_URL,DESCRIPTION,Identity,resource_bytes


def show(dialog):
    dialog.move(80,80);dialog.show();dialog.activateWindow()
    assert QTest.qWaitForWindowExposed(dialog,5000)
    QApplication.processEvents();QTest.qWait(30)


def assert_native_window_icon(window):
    import sys
    if sys.platform!='win32':return
    import ctypes
    user=ctypes.windll.user32
    user.SendMessageW.argtypes=[ctypes.c_void_p,ctypes.c_uint,ctypes.c_size_t,ctypes.c_ssize_t]
    user.SendMessageW.restype=ctypes.c_void_p
    user.GetClassLongPtrW.argtypes=[ctypes.c_void_p,ctypes.c_int]
    user.GetClassLongPtrW.restype=ctypes.c_void_p
    hwnd=int(window.winId())
    small=user.SendMessageW(hwnd,0x007F,0,0) or user.SendMessageW(hwnd,0x007F,2,0) or user.GetClassLongPtrW(hwnd,-34)
    big=user.SendMessageW(hwnd,0x007F,1,0) or user.GetClassLongPtrW(hwnd,-14)
    assert small and big,(window.objectName(),small,big)


def test_exact_about_copy_layout_and_all_close_routes(window,tmp_path):
    assert window.about_button.text()=='О программе'
    assert window.about_button.mapTo(window,QPoint(0,0)).x()>window.catalog_button.mapTo(window,QPoint(0,0)).x()
    baseline=window.tables[0].height();window.resize(1280,820);QTest.qWait(30)
    assert window.tables[0].height()>=baseline-2
    assert window.findChild(QWidget,'mainHeaderActions').height()==36
    for route in ('button','escape','window'):
        d=make_about_dialog(window,identity=Identity('0.1.0','123-g0123456789ab'))
        show(d)
        assert d.findChild(QLabel,'aboutProductName').text()==PRODUCT_NAME
        assert d.findChild(QLabel,'aboutAuthor').text()=='Автор: '+AUTHOR
        assert d.findChild(QLabel,'aboutDescription').text()==DESCRIPTION
        assert d.findChild(QLabel,'aboutVersion').text()=='Версия: 0.1.0'
        assert d.findChild(QLabel,'aboutBuild').text()=='Сборка: 123-g0123456789ab'
        all_text=' '.join(c.text() for c in d.findChildren(QLabel))
        assert 'Отчёты по сообщениям MAX' not in all_text and 'демонстрационн' not in all_text
        assert '—' not in all_text and '–' not in all_text
        logo=d.findChild(QLabel,'aboutLogo');name=d.findChild(QLabel,'aboutProductName')
        assert logo.mapTo(d,QPoint()).x()<name.mapTo(d,QPoint()).x()
        close=d.findChild(QPushButton,'closeAbout')
        assert close.height()==window.about_button.height()==36
        if route=='button':QTest.mouseClick(close,Qt.MouseButton.LeftButton)
        elif route=='escape':QTest.keyClick(d,Qt.Key.Key_Escape)
        else:
            import sys
            if sys.platform=='win32':
                import ctypes
                assert ctypes.windll.user32.PostMessageW(int(d.winId()),0x0112,0xF060,0)
                QTest.qWait(60)  # Native SC_CLOSE, the title-bar X command.
            else:d.close()
        assert not d.isVisible() and window.isVisible()


def test_telegram_mouse_and_keyboard_exact_url_without_sending(window,monkeypatch):
    opened=[];monkeypatch.setattr(QDesktopServices,'openUrl',lambda url:opened.append(url.toString()) or True)
    d=make_about_dialog(window);show(d);label=d.findChild(QLabel,'aboutTelegram')
    assert not label.openExternalLinks()
    close=d.findChild(QPushButton,'closeAbout');close.setFocus()
    QTest.keyClick(close,Qt.Key.Key_Tab);assert label.hasFocus()
    for key in (Qt.Key.Key_Return,Qt.Key.Key_Enter,Qt.Key.Key_Space):
        QTest.keyClick(label,key);QTest.qWait(20)
        assert d.isVisible()
    assert opened==[TELEGRAM_URL]*3
    # Rich text starts with the plain prefix, followed by the only anchor.
    pos=QPoint(label.fontMetrics().horizontalAdvance('Telegram: ')+18,label.height()//2)
    QTest.mouseClick(label,Qt.MouseButton.LeftButton,pos=pos)
    assert opened==[TELEGRAM_URL]*4
    d.reject()


def test_resources_icons_transparency_and_responsive_about(window,tmp_path):
    sizes={s.width() for s in QApplication.windowIcon().availableSizes()}
    assert {16,24,32,48,64,128,256,512}<=sizes
    for size in sizes:
        image=QImage.fromData(resource_bytes(f'data/identity/logo-{size}.png'),'PNG')
        assert image.width()==image.height()==size and image.hasAlphaChannel()
        assert image.pixelColor(0,0).alpha()==0
    for factory in (lambda:QDialog(window),lambda:QMessageBox(QMessageBox.Icon.Warning,'Проверка','Только вид',QMessageBox.StandardButton.Ok,window),lambda:make_about_dialog(window)):
        d=factory();show(d)
        assert d.windowIcon().cacheKey()==window.windowIcon().cacheKey()==QApplication.windowIcon().cacheKey()
        assert_native_window_icon(d)
        d.reject()
    assert_native_window_icon(window)
    d=make_about_dialog(window,identity=Identity('0.1.0','123-g0123456789ab'));show(d)
    for width in (740,460,740):
        d.resize(width,d.height());QTest.qWait(40)
        for label in d.findChildren(QLabel):
            if label.objectName()=='aboutLogo':continue
            assert label.height()>=label.heightForWidth(label.width()),(label.objectName(),label.size(),label.heightForWidth(label.width()))
        close=d.findChild(QPushButton,'closeAbout')
        assert close.geometry().right()==d.width()-d.layout().contentsMargins().right()-1
        assert close.geometry().bottom()==d.height()-d.layout().contentsMargins().bottom()-1
        assert d.grab().save(str(tmp_path/('about-'+str(width)+'.png')))
    assert d.devicePixelRatioF()==window.devicePixelRatioF()
    d.reject()

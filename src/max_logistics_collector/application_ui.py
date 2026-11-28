"""Shared application icon, Windows identity and compact header actions."""
import sys
from .app_identity import PRODUCT_NAME,WINDOWS_APP_ID,load_identity,resource_bytes


def configure_process_identity():
    if sys.platform=='win32':
        import ctypes
        function=ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        function.argtypes=[ctypes.c_wchar_p];function.restype=ctypes.c_long
        result=function(WINDOWS_APP_ID)
        if result:raise OSError(result,'Не удалось задать идентификатор приложения Windows')


def application_icon():
    from PySide6.QtGui import QIcon,QPixmap
    icon=QIcon()
    for size in (16,24,32,48,64,128,256,512):
        pixmap=QPixmap()
        if not pixmap.loadFromData(resource_bytes(f'data/identity/logo-{size}.png'),'PNG'):
            raise ValueError('Не удалось прочитать значок приложения')
        icon.addPixmap(pixmap)
    return icon


def configure_application():
    from PySide6.QtWidgets import QApplication
    configure_process_identity()
    app=QApplication.instance()
    if app is None:raise RuntimeError('Для значка приложения нужен QApplication')
    app.setApplicationName(PRODUCT_NAME)
    app.setApplicationVersion(load_identity().version or '')
    if not hasattr(app,'_loading_quality_icon'):app._loading_quality_icon=application_icon()
    app.setWindowIcon(app._loading_quality_icon)


def about_button(owner,*,open_backups=None,open_support=None,open_login=None,can_login=lambda:False,can_backups=lambda:True,identity=None):
    from PySide6.QtWidgets import QPushButton
    from .about_dialog import make_about_dialog
    button=QPushButton('О программе');button.setObjectName('openAbout')
    button.clicked.connect(lambda:make_about_dialog(owner,identity=identity,open_backups=open_backups,open_support=open_support,open_login=open_login,can_login=can_login,can_backups=can_backups).exec())
    return button


def header_actions(buttons):
    from PySide6.QtCore import QSize
    from PySide6.QtWidgets import QWidget
    from .directory_widgets import ActionFlow
    class HeaderFlow(ActionFlow):
        def sizeHint(self):
            sizes=[item.sizeHint() for item in self._items if not item.isEmpty()]
            return QSize(sum(s.width() for s in sizes)+max(0,len(sizes)-1)*self.spacing(),
                         max((s.height() for s in sizes),default=0))
    box=QWidget();box.setObjectName('mainHeaderActions');flow=HeaderFlow(box)
    for button in buttons:flow.addWidget(button)
    return box

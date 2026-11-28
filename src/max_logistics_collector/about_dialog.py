"""Application About dialog. Only an explicit link activation opens Telegram."""
from .app_identity import PRODUCT_NAME,AUTHOR,TELEGRAM,TELEGRAM_URL,DESCRIPTION,load_identity


def make_about_dialog(parent,*,identity=None,open_backups=None,open_support=None,open_login=None,can_login=lambda:False,can_backups=lambda:True):
    from PySide6.QtCore import Qt,QSize,QEvent,QUrl
    from PySide6.QtGui import QDesktopServices,QFont
    from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QLabel,QFrame,QPushButton
    from .application_ui import application_icon
    value=identity if identity is not None else load_identity()
    d=QDialog(parent);d.setObjectName('aboutApplication');d.setWindowTitle('О программе')
    d.resize(740,370)
    layout=QVBoxLayout(d);layout.setContentsMargins(24,24,24,20);layout.setSpacing(18)
    row=QHBoxLayout();row.setSpacing(24);layout.addLayout(row,1)
    class Logo(QLabel):
        def __init__(self):
            super().__init__();self.setObjectName('aboutLogo');self.setFixedSize(160,160)
            self.setAccessibleName('Логотип приложения');self.refresh()
        def refresh(self):self.setPixmap(application_icon().pixmap(QSize(160,160),self.devicePixelRatioF()))
        def event(self,event):
            if event.type()==QEvent.Type.DevicePixelRatioChange:self.refresh()
            return super().event(event)
    logo=Logo();row.addWidget(logo,0,Qt.AlignmentFlag.AlignTop)
    details=QVBoxLayout();details.setSpacing(9);row.addLayout(details,1)
    def text(name,content):
        label=QLabel(content);label.setObjectName(name);label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True);details.addWidget(label);return label
    title=text('aboutProductName',PRODUCT_NAME)
    font=QFont(title.font());font.setPointSizeF(font.pointSizeF()*1.8);font.setBold(True);title.setFont(font)
    text('aboutVersion','Версия: '+(value.version or 'нет данных'))
    text('aboutBuild','Сборка: '+(value.build or 'нет данных'))
    separator=QFrame();separator.setFrameShape(QFrame.Shape.HLine);details.addWidget(separator)
    text('aboutAuthor','Автор: '+AUTHOR)
    class TelegramLink(QLabel):
        def keyPressEvent(self,event):
            if event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter,Qt.Key.Key_Space):
                self.linkActivated.emit(TELEGRAM_URL);event.accept();return
            super().keyPressEvent(event)
    telegram=TelegramLink('Telegram: <a href="'+TELEGRAM_URL+'">'+TELEGRAM+'</a>')
    telegram.setObjectName('aboutTelegram');telegram.setTextFormat(Qt.TextFormat.RichText)
    telegram.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse|Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
    telegram.setFocusPolicy(Qt.FocusPolicy.StrongFocus);telegram.setOpenExternalLinks(False)
    telegram.setAccessibleName('Telegram: '+TELEGRAM)
    telegram.linkActivated.connect(lambda url:QDesktopServices.openUrl(QUrl(url)))
    telegram.setStyleSheet('QLabel{padding:2px;border:1px solid transparent;border-radius:3px} QLabel:focus{border-color:#2563eb}')
    details.addWidget(telegram)
    text('aboutDescription',DESCRIPTION);details.addStretch()
    from .desktop_style import ACTION_SPACING
    footer=QHBoxLayout();footer.setSpacing(ACTION_SPACING)
    if open_backups is not None:
        backups=QPushButton('Резервные копии');backups.setObjectName('openBackups')
        backups.setEnabled(can_backups())
        def show_backups():
            if open_backups(d):
                d.accept()
        backups.clicked.connect(show_backups);footer.addWidget(backups)
    if open_support is not None:
        support=QPushButton('Сохранить диагностику');support.setObjectName('exportSupportDiagnostics')
        support.clicked.connect(lambda:open_support(d));footer.addWidget(support)
    if open_login is not None:
        login=QPushButton('Войти в MAX');login.setObjectName('loginMax')
        login.setEnabled(can_login())
        def show_login():
            if can_login():open_login(d)
            login.setEnabled(can_login())
        login.clicked.connect(show_login);footer.addWidget(login)
    footer.addStretch()
    close=QPushButton('Закрыть');close.setObjectName('closeAbout');close.clicked.connect(d.reject)
    footer.addWidget(close);layout.addLayout(footer)
    close.setFocus()
    return d

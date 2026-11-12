"""Qt presentation widgets: wrapping actions, source cards and reason dialogs."""
from PySide6.QtCore import Qt,QRect,QSize,QTimer,QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication,QDialog,QDialogButtonBox,QFrame,QHBoxLayout,
    QLabel,QLayout,QLineEdit,QPlainTextEdit,QPushButton,QScrollArea,QSizePolicy,QTabWidget,
    QTextEdit,QToolButton,QVBoxLayout,QWidget)


class ActionFlow(QLayout):
    """Keep natural button widths and wrap whole buttons when space runs out."""
    def __init__(self,parent=None):
        super().__init__(parent);self.items=[];self.setContentsMargins(0,0,0,0);self.setSpacing(8)
    def addItem(self,item):self.items.append(item)
    def count(self):return len(self.items)
    def itemAt(self,index):return self.items[index] if 0<=index<len(self.items) else None
    def takeAt(self,index):return self.items.pop(index) if 0<=index<len(self.items) else None
    def expandingDirections(self):return Qt.Orientation(0)
    def hasHeightForWidth(self):return True
    def heightForWidth(self,width):return self._place(QRect(0,0,width,0),False)
    def setGeometry(self,rect):super().setGeometry(rect);self._place(rect,True)
    def minimumSize(self):
        size=QSize()
        for item in self.items:size=size.expandedTo(item.minimumSize())
        return size
    def sizeHint(self):return self.minimumSize()
    def _place(self,rect,apply):
        x=rect.x();y=rect.y();line=0
        for item in self.items:
            size=item.sizeHint()
            if x>rect.x() and x+size.width()>rect.right()+1:
                x=rect.x();y+=line+self.spacing();line=0
            if apply:item.setGeometry(QRect(x,y,size.width(),size.height()))
            x+=size.width()+self.spacing();line=max(line,size.height())
        return y-rect.y()+line


class MessageCard(QFrame):
    def __init__(self,message,parent=None):
        super().__init__(parent);self.setObjectName('messageCard');self.key=message['key']
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setStyleSheet('QFrame#messageCard{border:1px solid #bfced4;border-radius:5px;background:white;}')
        layout=QVBoxLayout(self);layout.setContentsMargins(12,10,12,10);layout.setSpacing(8)
        heading=QLabel(message['date']+' · '+message['author']);heading.setTextFormat(Qt.TextFormat.PlainText)
        heading.setWordWrap(True);layout.addWidget(heading)
        if message.get('role'):
            role=QLabel(message['role']);role.setTextFormat(Qt.TextFormat.PlainText);role.setWordWrap(True);layout.addWidget(role)
        self.text=QLabel(message['text']);self.text.setObjectName('messageText');self.text.setTextFormat(Qt.TextFormat.PlainText)
        self.text.setWordWrap(True);self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse|Qt.TextInteractionFlag.TextSelectableByKeyboard)
        layout.addWidget(self.text)
        self.link=QLineEdit(message['link']);self.link.setReadOnly(True);self.link.setObjectName('messageLink');layout.addWidget(self.link)
        actions=QHBoxLayout();self.open_button=QPushButton('Открыть в MAX');self.open_button.setObjectName('cardOpenMax')
        self.copy_button=QPushButton('Копировать ссылку');self.copy_button.setObjectName('cardCopyLink')
        actions.addWidget(self.open_button);actions.addWidget(self.copy_button)
        self.feedback=QLabel();self.feedback.setObjectName('copyFeedback');actions.addWidget(self.feedback);actions.addStretch();layout.addLayout(actions)
        self.open_button.clicked.connect(lambda:QDesktopServices.openUrl(QUrl(message['link'])))
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self.feedback.clear)
        self.copy_button.clicked.connect(self.copy_link)
    def copy_link(self):
        QApplication.clipboard().setText(self.link.text());self.feedback.setText('Скопировано');self.timer.start(2500)


def card_list(messages,parent=None):
    scroll=QScrollArea(parent);scroll.setObjectName('messageCards');scroll.setWidgetResizable(True)
    body=QWidget();layout=QVBoxLayout(body);layout.setContentsMargins(4,4,4,4);layout.setSpacing(12)
    for message in messages:layout.addWidget(MessageCard(message))
    layout.addStretch();scroll.setWidget(body);return scroll


class ActionDialog(QDialog):
    def __init__(self,title,description,messages,*,previous_reason=None,parent=None):
        super().__init__(parent);self.setObjectName('caseAction');self.setWindowTitle(title);self.resize(760,730)
        layout=QVBoxLayout(self);layout.setSpacing(10)
        self.summary=QLabel(description);self.summary.setObjectName('affectedSummary');self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True);layout.addWidget(self.summary)
        if previous_reason is not None:
            retry=QLabel('Повтор неподтверждённой команды. Прежняя причина сохраняет ключ операции; новая причина означает новый запрос.')
            retry.setWordWrap(True);retry.setObjectName('retryNotice');layout.addWidget(retry)
        self.cards=card_list(messages);layout.addWidget(self.cards,1)
        row=QHBoxLayout();row.addWidget(QLabel('Причина (обязательна):'));row.addStretch()
        self.counter=QLabel();self.counter.setObjectName('reasonCount');self.counter.setMinimumWidth(self.counter.fontMetrics().horizontalAdvance('255/255')+4);self.counter.setAlignment(Qt.AlignmentFlag.AlignRight);row.addWidget(self.counter);layout.addLayout(row)
        self.reason=QPlainTextEdit();self.reason.setObjectName('actionReason');self.reason.setPlaceholderText('Укажите причину действия, до 255 символов')
        self.reason.setFixedHeight(76);layout.addWidget(self.reason)
        self.error=QLabel();self.error.setObjectName('reasonError');layout.addWidget(self.error)
        self.buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        self.apply_button=self.buttons.button(QDialogButtonBox.StandardButton.Ok);self.apply_button.setText('Применить');self.apply_button.setObjectName('applyAction')
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('Отмена')
        self.buttons.accepted.connect(self.accept);self.buttons.rejected.connect(self.reject);layout.addWidget(self.buttons)
        self.reason.textChanged.connect(self.validate_reason)
        self.reason.setPlainText(previous_reason if previous_reason is not None else '');self.validate_reason()
    def validate_reason(self):
        value=self.reason.toPlainText();n=len(value);valid=bool(value.strip()) and n<=255
        self.counter.setText(f'{n}/255');self.apply_button.setEnabled(valid)
        self.error.setText('Максимум 255 символов.' if n>255 else ('Укажите причину.' if not value.strip() else ''))
        return valid
    def accept(self):
        if self.validate_reason():super().accept()


class DetailsDialog(QDialog):
    def __init__(self,parent=None):
        super().__init__(parent);self.setObjectName('messageDetails');self.setWindowTitle('Сообщение, ответы и история решений')
        self.resize(850,780);self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        layout=QVBoxLayout(self);self.tabs=QTabWidget();layout.addWidget(self.tabs,1)
        self.page=QWidget();self.page_layout=QVBoxLayout(self.page);self.page_layout.setContentsMargins(0,0,0,0)
        self.cards=None;self.toggle=QToolButton();self.toggle.setText('Технические сведения');self.toggle.setObjectName('technicalToggle')
        self.toggle.setCheckable(True);self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon);self.toggle.setArrowType(Qt.ArrowType.RightArrow)
        self.technical=QTextEdit();self.technical.setObjectName('technicalDetails');self.technical.setReadOnly(True);self.technical.setMaximumHeight(180);self.technical.hide()
        self.page_layout.addWidget(self.toggle);self.page_layout.addWidget(self.technical)
        self.toggle.toggled.connect(self.technical.setVisible)
        self.toggle.toggled.connect(lambda checked:self.toggle.setArrowType(Qt.ArrowType.DownArrow if checked else Qt.ArrowType.RightArrow))
        self.history=QTextEdit();self.history.setObjectName('decisionHistory');self.history.setReadOnly(True)
        self.tabs.addTab(self.page,'Полный текст и ответы');self.tabs.addTab(self.history,'История решений')
        close=QDialogButtonBox(QDialogButtonBox.StandardButton.Close);close.rejected.connect(self.close);layout.addWidget(close)
    def set_content(self,messages,technical,history):
        if self.cards is not None:self.page_layout.removeWidget(self.cards);self.cards.deleteLater()
        self.cards=card_list(messages);self.page_layout.insertWidget(0,self.cards,1)
        self.technical.setPlainText(technical);self.history.setPlainText(history)

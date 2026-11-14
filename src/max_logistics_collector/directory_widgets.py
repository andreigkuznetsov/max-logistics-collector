"""Presentation helpers shared by the directory dialogs; no persistence here."""
import re
from PySide6.QtCore import QEvent,QPoint,QRect,QSize,Qt
from PySide6.QtWidgets import (QLayout,QLabel,QScrollArea,QSizePolicy,QFrame,QLineEdit,
    QComboBox,QDateEdit,QStyle,QStyleOption,QStyleOptionComboBox,QApplication)
from PySide6.QtGui import QPainter


class DirectoryKindCombo(QComboBox):
    """Keep the standard Qt arrow when the shared button frame is styled."""
    def paintEvent(self,event):
        super().paintEvent(event)
        combo=QStyleOptionComboBox();self.initStyleOption(combo)
        rect=self.style().subControlRect(QStyle.ComplexControl.CC_ComboBox,combo,QStyle.SubControl.SC_ComboBoxArrow,self)
        arrow=QStyleOption();arrow.initFrom(self);arrow.rect=QRect(rect.center()-QPoint(5,5),QSize(10,10))
        painter=QPainter(self)
        QApplication.style().drawPrimitive(QStyle.PrimitiveElement.PE_IndicatorArrowDown,arrow,painter,self)


class ActionFlow(QLayout):
    """Stable action order, wrapping only where the available width requires it."""
    def __init__(self,parent=None):
        super().__init__(parent);self._items=[];self.setContentsMargins(0,0,0,0);self.setSpacing(8)

    def addItem(self,item):self._items.append(item)
    def count(self):return len(self._items)
    def itemAt(self,index):return self._items[index] if 0<=index<len(self._items) else None
    def takeAt(self,index):return self._items.pop(index) if 0<=index<len(self._items) else None
    def expandingDirections(self):return Qt.Orientation(0)
    def hasHeightForWidth(self):return True
    def heightForWidth(self,width):return self._arrange(QRect(0,0,width,0),True)
    def sizeHint(self):return self.minimumSize()
    def minimumSize(self):
        size=QSize()
        for item in self._items:
            if not item.isEmpty():size=size.expandedTo(item.minimumSize())
        margins=self.contentsMargins()
        return size+QSize(margins.left()+margins.right(),margins.top()+margins.bottom())
    def setGeometry(self,rect):
        super().setGeometry(rect);self._arrange(rect,False)
    def _arrange(self,rect,test):
        m=self.contentsMargins();area=rect.adjusted(m.left(),m.top(),-m.right(),-m.bottom())
        x=area.x();y=area.y();line_height=0
        for item in self._items:
            if item.isEmpty():continue
            size=item.sizeHint()
            if line_height and x+size.width()>area.right()+1:
                x=area.x();y+=line_height+self.spacing();line_height=0
            if not test:item.setGeometry(QRect(QPoint(x,y),size))
            x+=size.width()+self.spacing();line_height=max(line_height,size.height())
        return y+line_height-rect.y()+m.bottom()


def local_error(text):
    words={'country':'страна','region':'регион','division':'дивизион','terminal':'терминал','actor':'автор операции'}
    return re.sub(r'\b(country|region|division|terminal|actor)\b',lambda m:words[m[0]],str(text)).replace('—','-').replace('–','-')


class ErrorLabel(QLabel):
    """Full selectable text, bounded viewport and scrolling instead of truncation."""
    def __init__(self,panel):
        super().__init__();self._panel=panel;self._fitting=False
        self.setTextFormat(Qt.TextFormat.PlainText);self.setWordWrap(True)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse|Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.setStyleSheet('color:#b42318;');self.setMargin(2)
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        panel.viewport().installEventFilter(self)
    def setText(self,text):
        value=local_error(text);super().setText(value);self.setToolTip(value)
        self._panel.setVisible(bool(value));self._fit()
    def clear(self):self.setText('')
    def eventFilter(self,obj,event):
        if event.type()==QEvent.Type.Resize:self._fit()
        return super().eventFilter(obj,event)
    def _fit(self):
        if self._fitting or not self.text():return
        self._fitting=True
        try:
            height=max(self.fontMetrics().height()+4,self.heightForWidth(max(1,self._panel.viewport().width())))
            self.setMinimumHeight(height);self._panel.setFixedHeight(min(152,height+2))
        finally:self._fitting=False


def error_label(layout,name):
    panel=QScrollArea();panel.setObjectName(name+'Scroll');panel.setWidgetResizable(True)
    panel.setFrameShape(QFrame.Shape.NoFrame);panel.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    panel.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
    label=ErrorLabel(panel);label.setObjectName(name);panel.setWidget(label)
    layout.addWidget(panel);panel.hide();return label


def clear_on_input(dialog,error):
    for field in dialog.findChildren(QLineEdit):field.textChanged.connect(error.clear)
    for field in dialog.findChildren(QComboBox):field.currentIndexChanged.connect(error.clear)
    for field in dialog.findChildren(QDateEdit):field.dateChanged.connect(error.clear)

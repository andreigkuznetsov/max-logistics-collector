"""Message-date request and cancellable worker UI; no collector work on GUI thread."""
from datetime import UTC, datetime, timedelta
from threading import Event

from .refresh_state import ZONE, ZONE_NAME, summarize, selected_period, normal_period, interval_text, freshness_rows
from .desktop_style import CONTROL_STYLE
from .storage.errors import ValidationError


def request_dialog(parent, runs, source, *, clock=lambda: datetime.now(UTC),backup_state=None):
    from PySide6.QtCore import QDate, QTimer
    from PySide6.QtWidgets import QDialog, QVBoxLayout, QRadioButton, QLabel, QDateEdit, QHBoxLayout, QPushButton
    dialog = QDialog(parent)
    dialog.setObjectName('messageRefreshRequest')
    dialog.setWindowTitle('Обновить сообщения')
    dialog.setStyleSheet(CONTROL_STYLE)
    layout = QVBoxLayout(dialog)
    label = QLabel(source.label);label.setWordWrap(True);layout.addWidget(label)
    state = summarize(runs, source.scope)
    normal = QRadioButton('Обычное обновление');normal.setObjectName('refreshNormal')
    selected = QRadioButton('Выбранный период');selected.setObjectName('refreshSelected')
    layout.addWidget(normal);layout.addWidget(selected)
    normal.setEnabled(state['frontier'] is not None)
    (normal if state['frontier'] is not None else selected).setChecked(True)
    if state['frontier'] is None:
        note = QLabel('Начальная граница регулярного обновления ещё не установлена. Выберите период сообщений.')
        note.setWordWrap(True);layout.addWidget(note)
    layout.addWidget(QLabel('Период по дате сообщения - '+ZONE_NAME))
    dates = QHBoxLayout();layout.addLayout(dates)
    today = clock().astimezone(ZONE).date()
    start, end = QDateEdit(), QDateEdit()
    start.setObjectName('messageDateFrom');end.setObjectName('messageDateTo')
    for editor in (start,end):
        editor.setCalendarPopup(True);editor.setDisplayFormat('dd.MM.yyyy')
        editor.setMaximumDate(QDate(today.year,today.month,today.day))
    earlier = today-timedelta(days=3)
    start.setDate(QDate(earlier.year,earlier.month,earlier.day));end.setDate(QDate(today.year,today.month,today.day))
    dates.addWidget(QLabel('С'));dates.addWidget(start);dates.addWidget(QLabel('По'));dates.addWidget(end)
    preview = QLabel();preview.setObjectName('refreshInterval');preview.setWordWrap(True);layout.addWidget(preview)
    note = QLabel('Обе даты включительно. Текущий день - до момента запуска. Обычное обновление повторно читает 10 предыдущих календарных дней; старые изменения проверяйте выбранным периодом. Excel не создаётся.')
    note.setWordWrap(True);layout.addWidget(note)
    error = QLabel();error.setObjectName('refreshRequestError');error.setStyleSheet('color:#b42318');error.setWordWrap(True);layout.addWidget(error)
    buttons = QHBoxLayout();buttons.addStretch();layout.addLayout(buttons)
    update = QPushButton('Обновить');update.setObjectName('startMessageRefresh');update.setDefault(True)
    cancel = QPushButton('Отмена');buttons.addWidget(update);buttons.addWidget(cancel);cancel.clicked.connect(dialog.reject)
    dialog.period = None;dialog.mode = None
    def plan():
        now = clock()
        return normal_period(state,now) if normal.isChecked() else selected_period(start.date().toPython(),end.date().toPython(),now)
    def render():
        start.setEnabled(selected.isChecked());end.setEnabled(selected.isChecked())
        current = clock().astimezone(ZONE).date()
        for editor in (start,end):editor.setMaximumDate(QDate(current.year,current.month,current.day))
        try:
            value = plan()
            preview.setText('Фактический интервал чтения: '+interval_text((value.requested_from,value.requested_to)))
            error.clear();update.setEnabled(True)
            if backup_state and backup_state['state'] in ('backup_required','unknown'):
                error.setText('Перед новым обновлением подтвердите итоговую резервную копию в подробностях обновления.')
                update.setEnabled(False)
        except (ValueError,ValidationError,OverflowError) as exc:
            error.setText(str(exc));preview.clear();update.setEnabled(False)
    def accept():
        render()
        if update.isEnabled():
            dialog.period=plan();dialog.mode='normal' if normal.isChecked() else 'selected';dialog.accept()
    update.clicked.connect(accept)
    for radio in (normal,selected):radio.toggled.connect(render)
    for editor in (start,end):editor.dateChanged.connect(render)
    timer=QTimer(dialog);timer.setInterval(500);timer.timeout.connect(render);timer.start()
    render();dialog.resize(620,380)
    return dialog


def details_dialog(parent,runs,source=None,*,backup_state=None):
    from PySide6.QtWidgets import QDialog,QVBoxLayout,QTextEdit,QPushButton,QHBoxLayout
    dialog=QDialog(parent);dialog.setObjectName('refreshDetails');dialog.setWindowTitle('Подробности обновления сообщений')
    layout=QVBoxLayout(dialog);text=QTextEdit();text.setReadOnly(True)
    lines=freshness_rows(runs,source.scope if source else None,backup_state=backup_state)
    text.setPlainText('\n\n'.join(key+': '+str(value) for key,value in lines));layout.addWidget(text)
    footer=QHBoxLayout();footer.addStretch();close=QPushButton('Закрыть');close.clicked.connect(dialog.reject)
    footer.addWidget(close);layout.addLayout(footer);dialog.setStyleSheet(CONTROL_STYLE);dialog.resize(700,440)
    return dialog


def start_job(parent, operation, finished):
    from PySide6.QtCore import QObject,QThread,Signal,Slot,Qt
    from PySide6.QtWidgets import QDialog,QVBoxLayout,QLabel,QPushButton
    from .message_refresh import RefreshResult
    cancel=Event()
    class Job(QObject):
        progress=Signal(object)
        done=Signal(object)
        @Slot()
        def run(self):
            try:result=operation(cancel,self.progress.emit)
            except Exception:result=RefreshResult('error',None,errors=('Операция не завершена. Проверьте сохранённое состояние.',))
            self.done.emit(result)
    class Progress(QDialog):
        def reject(self):
            cancel.set();self.cancel_button.setEnabled(False);self.stage.setText('Отмена - ожидается безопасное завершение текущего шага')
        def closeEvent(self,event):
            self.reject();event.ignore()
    dialog=Progress(parent);dialog.setWindowTitle('Обновление сообщений');dialog.setObjectName('messageRefreshProgress')
    dialog.setWindowModality(Qt.WindowModality.ApplicationModal);dialog.setStyleSheet(CONTROL_STYLE)
    layout=QVBoxLayout(dialog);dialog.stage=QLabel('Подготовка обновления');dialog.stage.setWordWrap(True)
    layout.addWidget(dialog.stage);counts=QLabel('Подтверждённые наблюдения: 0');layout.addWidget(counts)
    note=QLabel('Обновление, справочники, ручные решения и Excel временно недоступны. Изменения применяются согласованно.');note.setWordWrap(True);layout.addWidget(note)
    dialog.cancel_button=QPushButton('Отменить обновление');dialog.cancel_button.clicked.connect(dialog.reject);layout.addWidget(dialog.cancel_button)
    def progress(value):
        if not cancel.is_set():dialog.stage.setText(value['stage'])
        counts.setText('Подтверждённые наблюдения: '+str(sum(value['counts'].values())))
    thread=QThread(parent);job=Job();job.moveToThread(thread);holder={}
    job.progress.connect(progress)
    def result(value):holder['result']=value;thread.quit()
    job.done.connect(result);job.done.connect(job.deleteLater);thread.started.connect(job.run)
    def complete():
        dialog.done(0);finished(holder['result']);thread.deleteLater()
    thread.finished.connect(complete)
    # Keep Python wrappers alive until completion; no GUI object is read by the worker.
    parent._refresh_job=(thread,job,dialog,cancel)
    dialog.resize(540,190);dialog.show();thread.start()
    return parent._refresh_job

"""One refresh window: dates, history, gaps, cancellable worker and current result."""
from datetime import UTC, datetime, timedelta
from threading import Event

from .refresh_state import ZONE, ZONE_NAME, selected_period
from .refresh_presentation import RED, history, dates, gap_text, counter_lines, result_lines
from .desktop_style import CONTROL_STYLE
from .storage.errors import ValidationError


def request_dialog(parent,runs,source,*,clock=lambda:datetime.now(UTC),backup_state=None,on_start=None,can_start=True):
    from PySide6.QtCore import QDate,QTimer,Qt
    from PySide6.QtWidgets import (QDialog,QVBoxLayout,QWidget,QScrollArea,QLabel,QDateEdit,
        QHBoxLayout,QPushButton,QComboBox,QPlainTextEdit)
    class Dialog(QDialog):
        busy=False
        cancel_event=None
        def reject(self):
            if self.busy:
                self.cancel_event.set();self.cancel_button.setEnabled(False)
                self.stage.setText('Отмена - ожидается безопасное завершение текущего шага')
            else:super().reject()
        def closeEvent(self,event):
            if self.busy:self.reject();event.ignore()
            else:super().closeEvent(event)
    dialog=Dialog(parent);dialog.setObjectName('messageRefreshRequest');dialog.setWindowTitle('Обновить сообщения')
    dialog.setWindowModality(Qt.WindowModality.ApplicationModal);dialog.setStyleSheet(CONTROL_STYLE)
    outer=QVBoxLayout(dialog);scroll=QScrollArea();scroll.setWidgetResizable(True);outer.addWidget(scroll)
    content=QWidget();scroll.setWidget(content);layout=QVBoxLayout(content)
    def label(name,text=''):
        item=QLabel(text);item.setObjectName(name);item.setWordWrap(True);layout.addWidget(item);return item
    label('refreshSource',source.label if source else 'Источник обновления не настроен. Сохранённые проверки и обслуживание доступны без сбора.')
    previous=label('refreshHistory');last_attempt=label('refreshLastAttempt');last_attempt.setStyleSheet(RED)
    gap_box=QWidget();gap_layout=QVBoxLayout(gap_box);gap_layout.setContentsMargins(0,0,0,0);layout.addWidget(gap_box)
    gap_picker=QComboBox();gap_picker.setObjectName('refreshGapPicker');gap_layout.addWidget(gap_picker)
    warning=QLabel();warning.setObjectName('refreshGapWarning');warning.setWordWrap(True);warning.setStyleSheet(RED);gap_layout.addWidget(warning)
    choose=QPushButton('Выбрать этот период');choose.setObjectName('chooseRefreshGap');gap_layout.addWidget(choose,alignment=Qt.AlignmentFlag.AlignLeft)
    label('refreshDateCaption','Период по дате сообщения')
    row=QHBoxLayout();layout.addLayout(row)
    start,end=QDateEdit(),QDateEdit();start.setObjectName('messageDateFrom');end.setObjectName('messageDateTo')
    today=clock().astimezone(ZONE).date()
    for editor in (start,end):
        editor.setCalendarPopup(True);editor.setDisplayFormat('dd.MM.yyyy');editor.setMaximumDate(QDate(today.year,today.month,today.day))
    earlier=today-timedelta(days=9)
    start.setDate(QDate(earlier.year,earlier.month,earlier.day));end.setDate(QDate(today.year,today.month,today.day))
    row.addWidget(QLabel('С'));row.addWidget(start);row.addWidget(QLabel('По'));row.addWidget(end)
    preview=label('refreshInterval');label('refreshNoExcel','Excel не создаётся')
    label('refreshTimezone',ZONE_NAME)
    error=label('refreshRequestError');error.setStyleSheet(RED)
    tools=QWidget();tools.setObjectName('refreshMaintenance');tools_layout=QVBoxLayout(tools);tools_layout.setContentsMargins(0,0,0,0);layout.addWidget(tools)
    dialog.maintenance_layout=tools_layout
    dialog.stage=label('refreshStage');dialog.counts=label('refreshCurrentCounts')
    busy_note=label('refreshBusyNote','Во время обновления справочники, ручные решения и Excel временно недоступны.');busy_note.hide()
    result=QPlainTextEdit();result.setObjectName('refreshResult');result.setReadOnly(True)
    result.setMinimumHeight(140);layout.addWidget(result);result.hide()
    layout.addStretch()
    buttons=QHBoxLayout();buttons.addStretch();outer.addLayout(buttons)
    update=QPushButton('Обновить');update.setObjectName('startMessageRefresh');update.setDefault(True);buttons.addWidget(update)
    cancel=QPushButton('Отмена');cancel.setObjectName('cancelMessageRefresh');buttons.addWidget(cancel);cancel.clicked.connect(dialog.reject)
    dialog.cancel_button=cancel;dialog.period=None;dialog.mode='selected'
    context=dict(runs=tuple(runs),backup=backup_state,gaps=(),allow=can_start and source is not None)
    def plan():return selected_period(start.date().toPython(),end.date().toPython(),clock())
    def render():
        current=clock().astimezone(ZONE).date()
        for editor in (start,end):editor.setMaximumDate(QDate(current.year,current.month,current.day))
        if dialog.busy:return
        try:
            plan()
            text='Будут проверены сообщения с '+start.date().toString('dd.MM.yyyy')+' по '+end.date().toString('dd.MM.yyyy')+' включительно'
            if end.date().toPython()==current:text+='\nСегодня - до момента запуска'
            preview.setText(text);error.clear();update.setEnabled(context['allow'])
            if source is None:error.setText('Сбор недоступен: источник обновления не настроен. Автоматического переключения на MAX нет.')
            elif not can_start:error.setText('Только просмотр сохранённых проверок. Сбор в этом режиме недоступен.')
            backup=context['backup']
            if backup and backup['state']!='ready':
                error.setText('Перед новым обновлением подтвердите итоговую резервную копию. Сохранённое покрытие и история действуют.');update.setEnabled(False)
        except (ValueError,ValidationError,OverflowError):
            error.setText('Проверьте порядок дат сообщений. Будущие даты недоступны.');preview.clear();update.setEnabled(False)
    def render_gap():
        index=gap_picker.currentIndex()
        warning.setText(gap_text(context['gaps'][index]) if 0<=index<len(context['gaps']) else '')
    def render_history(new_runs,new_backup):
        context['runs']=tuple(new_runs);context['backup']=new_backup
        value=history(new_runs,source.scope if source else None,backup_state=new_backup)
        previous.setText('\n'.join(value['lines']));last_attempt.setText(value['status']);last_attempt.setVisible(bool(value['status']))
        context['gaps']=value['gaps'];gap_picker.clear()
        for number,interval in enumerate(value['gaps'],1):
            a,b=dates(interval);gap_picker.addItem(str(number)+'. '+a.strftime('%d.%m.%Y')+' - '+b.strftime('%d.%m.%Y'))
        gap_picker.setVisible(len(value['gaps'])>1);gap_box.setVisible(bool(value['gaps']));render_gap();render()
    def select_gap():
        index=gap_picker.currentIndex()
        if dialog.busy or not 0<=index<len(context['gaps']):return
        a,b=dates(context['gaps'][index]);start.setDate(QDate(a.year,a.month,a.day));end.setDate(QDate(b.year,b.month,b.day));render()
    choose.clicked.connect(select_gap);gap_picker.currentIndexChanged.connect(render_gap)
    def begin(cancel_event):
        dialog.busy=True;dialog.cancel_event=cancel_event;busy_note.show()
        result.clear();result.hide();dialog.counts.clear();dialog.stage.setText('Подготовка обновления')
        cancel.setText('Отменить обновление');cancel.setEnabled(True)
        for widget in (start,end,update,gap_picker,choose,tools):widget.setEnabled(False)
    def progress(value):
        if not dialog.cancel_event.is_set():dialog.stage.setText(value['stage'])
        dialog.counts.setText('\n'.join(counter_lines(value['counts'])))
    def finish(value,new_runs,new_backup,*,safe=True):
        dialog.busy=False;context['allow']=safe and can_start and source is not None;busy_note.hide()
        dialog.stage.clear();dialog.counts.clear();cancel.setText('Закрыть');cancel.setEnabled(True)
        for widget in (start,end,gap_picker,choose,tools):widget.setEnabled(safe)
        result.setPlainText('\n'.join(result_lines(value)))
        if not safe:result.appendPlainText('Не удалось безопасно открыть сохранённый результат. Закройте окно и проверьте хранилище. Повтор не запускался.')
        result.setStyleSheet(RED if value.status!='success' or not safe else '')
        result.show();render_history(new_runs,new_backup)
    def accept():
        render()
        if update.isEnabled():
            dialog.period=plan()
            if on_start:on_start(dialog)
            else:dialog.accept()
    update.clicked.connect(accept)
    for editor in (start,end):editor.dateChanged.connect(render)
    dialog.begin=begin;dialog.progress=progress;dialog.finish=finish;dialog.render_history=render_history
    timer=QTimer(dialog);timer.setInterval(500);timer.timeout.connect(render);timer.start()
    render_history(runs,backup_state)
    screen=parent.screen() if parent else dialog.screen();available=screen.availableGeometry()
    dialog.resize(min(660,available.width()-40),min(720,available.height()-60))
    return dialog


def start_job(parent,operation,finished,*,dialog):
    from PySide6.QtCore import QObject,QThread,Signal,Slot
    from .message_refresh import RefreshResult
    cancel=Event();dialog.begin(cancel)
    class Job(QObject):
        progress=Signal(object)
        done=Signal(object)
        @Slot()
        def run(self):
            try:result=operation(cancel,self.progress.emit)
            except Exception:result=RefreshResult('error',None,errors=('Операция не завершена. Проверьте сохранённое состояние.',))
            self.done.emit(result)
    thread=QThread(parent);job=Job();job.moveToThread(thread);holder={}
    job.progress.connect(dialog.progress)
    def result(value):holder['result']=value;thread.quit()
    job.done.connect(result);job.done.connect(job.deleteLater);thread.started.connect(job.run)
    def complete():
        finished(holder['result']);thread.deleteLater()
    thread.finished.connect(complete)
    parent._refresh_job=(thread,job,dialog,cancel)
    dialog.show();thread.start()
    return parent._refresh_job

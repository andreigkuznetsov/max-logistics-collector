"""One refresh window: dates, history, gaps, cancellable worker and current result."""
from datetime import UTC, datetime, timedelta
from threading import Event

from .refresh_state import ZONE, ZONE_NAME, selected_period
from .refresh_presentation import RED, history, dates, gap_text, counter_lines, result_lines, backup_notice, MAX_HISTORY_HELP
from .desktop_style import ACTION_SPACING, CONTROL_STYLE
from .storage.errors import ValidationError


def _screen_offset(frame,available):
    """Frame-relative correction, including screens left/above the primary one."""
    x=max(available.left(),min(frame.left(),available.right()-frame.width()+1))
    y=max(available.top(),min(frame.top(),available.bottom()-frame.height()+1))
    return x-frame.left(),y-frame.top()


def request_dialog(parent,runs,source,*,clock=lambda:datetime.now(UTC),backup_state=None,on_start=None,can_start=True,on_report=None):
    from PySide6.QtCore import QDate,QTimer,Qt,QPoint
    from PySide6.QtWidgets import (QDialog,QVBoxLayout,QWidget,QScrollArea,QLabel,QDateEdit,
        QHBoxLayout,QPushButton,QComboBox,QPlainTextEdit,QSizePolicy,QMessageBox)
    from .directory_widgets import ActionFlow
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
    layout.setAlignment(Qt.AlignmentFlag.AlignTop)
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
        editor.setSizePolicy(QSizePolicy.Policy.Fixed,QSizePolicy.Policy.Fixed)
    earlier=today-timedelta(days=9)
    start.setDate(QDate(earlier.year,earlier.month,earlier.day));end.setDate(QDate(today.year,today.month,today.day))
    row.setSpacing(8)
    left_label=QLabel('с');left_label.setBuddy(start)
    right_label=QLabel('по');right_label.setBuddy(end)
    row.addWidget(left_label);row.addWidget(start);row.addWidget(right_label);row.addWidget(end);row.addStretch()
    preview=label('refreshInterval');label('refreshNoExcel','Excel не создаётся')
    label('refreshTimezone',ZONE_NAME)
    help_button=QPushButton('О полноте чтения');help_button.setObjectName('refreshCoverageHelp')
    layout.addWidget(help_button,alignment=Qt.AlignmentFlag.AlignLeft)
    help_button.clicked.connect(lambda:QMessageBox.information(dialog,'О полноте чтения',MAX_HISTORY_HELP))
    error=label('refreshRequestError');error.setStyleSheet(RED)
    tools=QWidget();tools.setObjectName('refreshMaintenance');tools_layout=QVBoxLayout(tools);tools_layout.setContentsMargins(0,0,0,0);layout.addWidget(tools)
    dialog.maintenance_layout=tools_layout
    dialog.stage=label('refreshStage');dialog.counts=label('refreshCurrentCounts')
    dialog.stage.hide();dialog.counts.hide()
    busy_note=label('refreshBusyNote','Во время обновления справочники, ручные решения и Excel временно недоступны.');busy_note.hide()
    result=QPlainTextEdit();result.setObjectName('refreshResult');result.setReadOnly(True)
    result.setMinimumHeight(140);layout.addWidget(result);result.hide()
    report = QPushButton('Отправить отчёт о проблеме')
    report.setObjectName('reportRefreshProblem')
    report.setEnabled(False)
    def export_problem():
        if on_report is not None and not dialog.busy and report.isEnabled():
            on_report(dialog)
    report.clicked.connect(export_problem)
    buttons=ActionFlow(align_last_right=True);buttons.addWidget(report);outer.addLayout(buttons)
    actions=QWidget()
    actions_layout=QHBoxLayout(actions);actions_layout.setContentsMargins(0,0,0,0);actions_layout.setSpacing(ACTION_SPACING)
    update=QPushButton('Обновить');update.setObjectName('startMessageRefresh');update.setDefault(True);actions_layout.addWidget(update)
    cancel=QPushButton('Отмена');cancel.setObjectName('cancelMessageRefresh');actions_layout.addWidget(cancel);cancel.clicked.connect(dialog.reject)
    buttons.addWidget(actions)
    dialog.cancel_button=cancel;dialog.period=None;dialog.mode='selected'
    context=dict(runs=tuple(runs),backup=backup_state,gaps=(),allow=can_start and source is not None,current_result=None,backup_reading_complete=False,start_failed=False)
    def plan():return selected_period(start.date().toPython(),end.date().toPython(),clock())
    def render():
        current=clock().astimezone(ZONE).date()
        for editor in (start,end):
            editor.setMaximumDate(QDate(current.year,current.month,current.day))
        if dialog.busy or context['start_failed']:return
        try:
            plan()
            text='Будут проверены сообщения с '+start.date().toString('dd.MM.yyyy')+' по '+end.date().toString('dd.MM.yyyy')+' включительно'
            preview.setText(text);error.clear();update.setEnabled(context['allow'])
            if source is None:error.setText('Сбор недоступен: источник обновления не настроен. Автоматического переключения на MAX нет.')
            elif not can_start:error.setText('Только просмотр сохранённых проверок. Сбор в этом режиме недоступен.')
            backup=context['backup']
            if backup and backup['state']!='ready':
                update.setEnabled(False)
                if context['current_result'] is None:
                    error.setText(backup_notice(backup,reading_complete=context['backup_reading_complete']))
                else:error.clear()
        except (ValueError,ValidationError,OverflowError):
            error.setText('Дата начала позже даты окончания. Исправьте период сообщений.'
                if start.date()>end.date() else 'Проверьте даты сообщений. Будущие даты недоступны.')
            preview.clear();update.setEnabled(False)
        error.setVisible(bool(error.text()))
    def render_gap():
        index=gap_picker.currentIndex()
        warning.setText(gap_text(context['gaps'][index]) if 0<=index<len(context['gaps']) else '')
    limited=getattr(source,'limited_history',False)
    result_view=getattr(source,'result_view',None)
    if limited and getattr(source,'help_transform',None):
        help_button.hide()

    def render_history(new_runs,new_backup):
        context['runs']=tuple(new_runs);context['backup']=new_backup
        value=history(new_runs,source.scope if source else None,backup_state=new_backup, limited=limited)
        context['backup_reading_complete']=value['backup_reading_complete']
        previous.setText('\n'.join(value['lines']));last_attempt.setText(value['status'])
        if limited:last_attempt.setStyleSheet(RED if value['status_error'] else '')
        current_result=context['current_result']
        same_attempt=current_result and current_result.requested is not None and current_result.run_id==value['last_attempt_id']
        last_attempt.setVisible(bool(value['status']) and not same_attempt)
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
        report.show()
        dialog.busy=True;dialog.cancel_event=cancel_event;busy_note.show()
        context['current_result']=None
        result.clear();result.hide();dialog.counts.clear();dialog.stage.setText('Подготовка обновления')
        report.setEnabled(False)
        dialog.stage.show();dialog.counts.hide();error.hide()
        cancel.setText('Отменить обновление');cancel.setEnabled(True)
        for widget in (start,end,update,gap_picker,choose,tools):widget.setEnabled(False)
    def fail_start(message):
        context['start_failed']=True
        for widget in (start,end,update,gap_picker,choose,tools):
            widget.setEnabled(False)
        result.clear();result.hide()
        report.setEnabled(False)
        error.setText(message)
        error.show()
        cancel.setText('Закрыть')
        cancel.setFocus()
        QTimer.singleShot(0,lambda:fit_height(grow_only=True))

    def progress(value):
        if not dialog.cancel_event.is_set():dialog.stage.setText(value['stage'])
        lines=counter_lines(value.get('message_counts',value['counts']),value.get('read_errors'))
        if 'messages_read' in value:lines.insert(0,'Прочитано сообщений: '+str(value['messages_read']))
        dialog.counts.setText('\n'.join(lines))
        dialog.counts.setVisible(bool(dialog.counts.text()))
    def finish(value,new_runs,new_backup,*,safe=True):
        dialog.busy=False;context['allow']=safe and can_start and source is not None;busy_note.hide()
        context['current_result']=value
        dialog.stage.clear();dialog.counts.clear();cancel.setText('Закрыть');cancel.setEnabled(True)
        dialog.stage.hide();dialog.counts.hide()
        for widget in (start,end,gap_picker,choose,tools):widget.setEnabled(safe)
        if result_view is None or value.requested is None:
            text='\n'.join(result_lines(value,backup_state=new_backup,runs=new_runs,saved=safe))
            attention=value.status!='success' or not safe
            share=value.status in ('incomplete', 'error', 'cancelled')
        else:
            text,attention,share=result_view(value,saved=safe)
        result.setPlainText(text)
        if not safe:result.appendPlainText('Не удалось безопасно открыть сохранённый результат. Закройте окно и проверьте хранилище. Повтор не запускался.')
        result.setStyleSheet(RED if attention else '')
        result.show();render_history(new_runs,new_backup)
        from .message_refresh import UPPER_BOUNDARY_UNCONFIRMED
        report.setVisible(share or value.stop_reason != UPPER_BOUNDARY_UNCONFIRMED)
        report.setEnabled(on_report is not None and share)
        QTimer.singleShot(0,lambda:fit_height(grow_only=True))
    def accept():
        render()
        if update.isEnabled():
            dialog.period=plan()
            if on_start:on_start(dialog)
            else:dialog.accept()
    update.clicked.connect(accept)
    for editor in (start,end):editor.dateChanged.connect(render)
    dialog.begin=begin;dialog.fail_start=fail_start;dialog.progress=progress;dialog.finish=finish;dialog.render_history=render_history
    timer=QTimer(dialog);timer.setInterval(500);timer.timeout.connect(render);timer.start()
    render_history(runs,backup_state)
    def fit_height(*,grow_only=False):
        available=dialog.screen().availableGeometry()
        layout.activate()
        height=layout.heightForWidth(scroll.viewport().width()) if layout.hasHeightForWidth() else layout.sizeHint().height()
        height+=buttons.heightForWidth(scroll.width())+outer.contentsMargins().top()+outer.contentsMargins().bottom()+outer.spacing()+12
        if not grow_only:height=min(height,420)
        else:height=max(dialog.height(),height)
        dialog.resize(min(dialog.width(),available.width()-40),min(max(260,height),available.height()-60))
        dx,dy=_screen_offset(dialog.frameGeometry(),available)
        if dx or dy:dialog.move(dialog.pos()+QPoint(dx,dy))
    screen=parent.screen() if parent else dialog.screen();available=screen.availableGeometry()
    dialog.resize(min(660,available.width()-40),min(420,available.height()-60))
    QTimer.singleShot(0,fit_height)
    return dialog


def start_job(parent,operation,finished,*,dialog):
    from PySide6.QtCore import QObject,QThread,Signal,Slot,Qt
    from .message_refresh import RefreshResult
    if QThread.currentThread()!=parent.thread() or dialog.thread()!=parent.thread():
        raise RuntimeError('refresh_job_requires_gui_thread')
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
    class Delivery(QObject):
        # Plain Python callbacks follow the sender's affinity in PySide. Bind
        # every GUI delivery to a GUI-owned QObject slot, explicitly queued.
        @Slot(object)
        def progress(self,value):dialog.progress(value)
        @Slot(object)
        def result(self,value):holder['result']=value;thread.quit()
        @Slot()
        def complete(self):
            try:finished(holder['result'])
            finally:
                thread.deleteLater()
                if getattr(parent,'_refresh_delivery',None) is self:parent._refresh_delivery=None
                self.deleteLater()
    delivery=Delivery(parent);parent._refresh_delivery=delivery
    job.progress.connect(delivery.progress,Qt.ConnectionType.QueuedConnection)
    job.done.connect(delivery.result,Qt.ConnectionType.QueuedConnection)
    job.done.connect(job.deleteLater);thread.started.connect(job.run)
    thread.finished.connect(delivery.complete,Qt.ConnectionType.QueuedConnection)
    parent._refresh_job=(thread,job,dialog,cancel)
    dialog.show();thread.start()
    return parent._refresh_job

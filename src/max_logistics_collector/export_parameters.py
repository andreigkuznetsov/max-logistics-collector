"""Session-only export preferences. No database writes or admission rules."""
from dataclasses import dataclass
from datetime import date,timedelta

PERIOD_TEXT='В выгруженном отчёте принятые нарушения и сводка по нарушениям будут показаны за выбранный период. Нарушения, требующие уточнения, и исключённые вручную нарушения будут показаны в полном объёме, без привязки к датам в фильтре'
ALL_TEXT='В выгруженном отчёте принятые нарушения, сводка по нарушениям, нарушения, требующие уточнения, и исключённые вручную нарушения будут показаны в полном объёме, без привязки к датам в фильтре'

@dataclass(frozen=True)
class ExportParameters:
    enabled: bool
    start: date
    end: date

    def period(self):
        from .offline_excel import checked_period
        return checked_period((self.start,self.end)) if self.enabled else None


def last_parameters(window):
    if not hasattr(window,'_export_parameters'):
        today=date.today();window._export_parameters=ExportParameters(True,today-timedelta(days=3),today)
    return window._export_parameters


def make_parameters_dialog(window):
    from PySide6.QtCore import Qt,QDate
    from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QCheckBox,QDateEdit,QLabel,QDialogButtonBox
    from .offline_excel import ExportError
    class ParametersDialog(QDialog):
        def __init__(self):
            super().__init__(window)
            self.setObjectName('exportParameters');self.setWindowTitle('Параметры выгрузки')
            self.resize(620,300);self.setMinimumSize(460,280)
            layout=QVBoxLayout(self);layout.setSpacing(14)
            saved=last_parameters(window)
            self.enabled=QCheckBox('Период по дате рейса');self.enabled.setObjectName('reportPeriodEnabled');self.enabled.setChecked(saved.enabled)
            layout.addWidget(self.enabled,0,Qt.AlignmentFlag.AlignLeft)
            row=QHBoxLayout();self.start=QDateEdit(QDate(saved.start.year,saved.start.month,saved.start.day));self.start.setObjectName('reportFrom')
            self.end=QDateEdit(QDate(saved.end.year,saved.end.month,saved.end.day));self.end.setObjectName('reportTo')
            for title,editor in (('С',self.start),('По',self.end)):
                label=QLabel(title);label.setBuddy(editor);row.addWidget(label)
                editor.setCalendarPopup(True);editor.setDisplayFormat('dd.MM.yyyy');row.addWidget(editor)
            row.addStretch();layout.addLayout(row)
            self.explanation=QLabel();self.explanation.setObjectName('exportExplanation');self.explanation.setTextFormat(Qt.TextFormat.PlainText);self.explanation.setWordWrap(True)
            layout.addWidget(self.explanation)
            self.error=QLabel();self.error.setObjectName('exportPeriodError');self.error.setTextFormat(Qt.TextFormat.PlainText);self.error.setWordWrap(True);self.error.setStyleSheet('color:#a52828')
            layout.addWidget(self.error);layout.addStretch()
            self.buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
            self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Продолжить')
            self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('Отмена')
            self.buttons.accepted.connect(self.continue_export);self.buttons.rejected.connect(self.reject);layout.addWidget(self.buttons)
            self.enabled.toggled.connect(self.changed);self.start.dateChanged.connect(self.changed);self.end.dateChanged.connect(self.changed)
            self.result_period=None;self.changed()
        def changed(self,*args):
            state=ExportParameters(self.enabled.isChecked(),self.start.date().toPython(),self.end.date().toPython())
            window._export_parameters=state
            self.start.setEnabled(state.enabled);self.end.setEnabled(state.enabled)
            self.explanation.setText(PERIOD_TEXT if state.enabled else ALL_TEXT)
            self.error.clear()
        def continue_export(self):
            try:self.result_period=last_parameters(window).period()
            except ExportError as error:self.error.setText(str(error));return
            self.accept()
    return ParametersDialog()

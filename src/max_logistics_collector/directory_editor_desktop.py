"""Russian dialogs for the existing directory controller and event log."""
from uuid import uuid4

TITLES = {'country': 'Страна', 'region': 'Регион', 'division': 'Дивизион', 'terminal': 'Терминал'}


def _reason(layout):
    from PySide6.QtWidgets import QLineEdit, QLabel
    reason = QLineEdit(); reason.setObjectName('directoryReason')
    layout.addWidget(QLabel('Причина * - максимум 255 символов')); layout.addWidget(reason)
    count = QLabel('0 / 255'); count.setObjectName('directoryReasonCount'); layout.addWidget(count)
    reason.textChanged.connect(lambda value: count.setText(str(len(value)) + ' / 255'))
    return reason


def _buttons(dialog, layout, action):
    from PySide6.QtWidgets import QDialogButtonBox,QLabel
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
    save = buttons.button(QDialogButtonBox.StandardButton.Save); save.setText(action); save.setObjectName('saveDirectory')
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('Отмена')
    for button in buttons.buttons(): button.setAutoDefault(False)
    buttons.rejected.connect(dialog.reject); layout.addWidget(buttons)
    from .directory_widgets import clear_on_input
    clear_on_input(dialog,dialog.findChild(QLabel,'directoryError'))
    return buttons, save


def _label(layout, text='', name=None):
    if name=='directoryError':
        from .directory_widgets import error_label
        return error_label(layout,name)
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel
    label = QLabel(text); label.setWordWrap(True); label.setTextFormat(Qt.TextFormat.PlainText)
    if name: label.setObjectName(name)
    layout.addWidget(label); return label


def _commit(dialog, save, error, operation, on_saved):
    from .terminal_catalog import CatalogError
    save.setEnabled(False)
    error.clear()
    try:
        view, receipt = operation()
    except Exception as exc:
        error.setText(str(exc) if isinstance(exc, CatalogError) else
                      'Не удалось подтвердить сохранение. Данные оставлены в форме. Повтор с теми же данными не создаст дубль.')
    else:
        dialog.accept()
        on_saved(view)
    finally:
        save.setEnabled(True)


def make_edit_dialog(parent, controller, on_saved, kind, row=None):
    from PySide6.QtWidgets import QDialog, QVBoxLayout, QFormLayout, QLineEdit, QComboBox
    from .terminal_desktop import country_title
    directory = controller.directory(); editing = row is not None
    d = QDialog(parent); d.setObjectName('directoryEditDialog')
    d.setWindowTitle(('Редактировать: ' if editing else 'Добавить: ') + TITLES[kind]); d.resize(620,360)
    layout = QVBoxLayout(d); form = QFormLayout(); layout.addLayout(form)
    code = QLineEdit(row['code'] if editing else ''); code.setObjectName('directoryCode'); code.setReadOnly(editing)
    name = QLineEdit(row['name'] if editing else ''); name.setObjectName('directoryName')
    form.addRow('Код *', code); form.addRow('Название *', name)
    ancestor = QComboBox(); ancestor.setObjectName('directoryParent')
    field = 'region_code' if kind == 'division' else 'country_ref'
    if kind != 'country':
        ancestor.addItem('Выберите родительскую запись', None)
        source = directory['regions'] if kind == 'division' else {r['ref']:r for r in directory['countries']}
        for key, value in sorted(source.items()):
            if not value.get('archived', False) or (editing and key == row.get(field)):
                ancestor.addItem((value['name'] + ' [' + key + ']') if kind == 'division' else country_title(value), key)
        if editing: ancestor.setCurrentIndex(max(0, ancestor.findData(row.get(field))))
        if editing and kind == 'terminal' and any(p['organization_state'] != 'unknown' for p in row['periods']):
            ancestor.setEnabled(False)
        form.addRow('Регион *' if kind == 'division' else 'Страна *', ancestor)
    if editing:
        _label(layout, 'Код - постоянный идентификатор. Принадлежность терминала меняется отдельными действиями «Исправить ошибку» и «Изменить принадлежность».')
    else:
        _label(layout, 'Код страны - две латинские буквы. Для региона и дивизиона действует существующий свободный формат кода.')
    reason = _reason(layout); error = _label(layout, name='directoryError')
    buttons, save = _buttons(d, layout, 'Сохранить' if editing else 'Добавить')
    key = str(uuid4())
    def confirm():
        values = dict(name=name.text())
        if kind != 'country': values[field] = ancestor.currentData()
        _commit(d, save, error, lambda: controller.manage_directory(operation_key=key,
            entity_kind=kind, mode='edit' if editing else 'add', code=code.text(), values=values,
            reason=reason.text(), expected_revision=directory['revision']), on_saved)
    buttons.accepted.connect(confirm); return d


def make_archive_dialog(parent, controller, on_saved, kind, row):
    from PySide6.QtWidgets import QDialog, QVBoxLayout
    directory = controller.directory(); restoring = row.get('archived',False)
    action = 'Восстановить' if restoring else 'Архивировать'
    d = QDialog(parent); d.setObjectName('directoryArchiveDialog'); d.setWindowTitle(action + ': ' + row['code']); d.resize(600,290)
    layout = QVBoxLayout(d)
    _label(layout, TITLES[kind] + ': ' + row['code'] + ' - ' + row['name'])
    _label(layout, 'Архив не удаляет историю и не меняет прежние отчёты. Архивные записи недоступны для новых связей. Активные зависимости проверяются перед сохранением.')
    reason = _reason(layout); error = _label(layout, name='directoryError')
    buttons, save = _buttons(d, layout, action); key = str(uuid4())
    buttons.accepted.connect(lambda: _commit(d, save, error, lambda: controller.manage_directory(
        operation_key=key, entity_kind=kind, mode='restore' if restoring else 'archive',
        code=row['code'], reason=reason.text(), expected_revision=directory['revision']), on_saved))
    return d


def make_membership_dialog(parent, controller, on_saved, row, *, transfer=False):
    from PySide6.QtCore import QDate
    from PySide6.QtWidgets import QDialog, QVBoxLayout, QFormLayout, QComboBox, QDateEdit
    from .storage.structure import _period_country
    from .terminal_desktop import country_title
    directory = controller.directory(); d = QDialog(parent); d.setObjectName('membershipDialog')
    d.setWindowTitle(('Изменить принадлежность: ' if transfer else 'Исправить ошибку: ') + row['code']); d.resize(760,550)
    layout = QVBoxLayout(d); form = QFormLayout(); layout.addLayout(form)
    periods = QComboBox(); periods.setObjectName('membershipPeriod')
    for p in row['periods']:
        periods.addItem(('Вся история' if p['start'] is None else 'С '+p['start']) +
                        (' до '+p['end']+' (не включая)' if p['end'] else ''), p['id'])
    periods.setCurrentIndex(periods.count()-1); periods.setEnabled(not transfer)
    form.addRow('Период прежней записи', periods)
    country = QComboBox(); country.setObjectName('membershipCountry')
    country.addItem('Выберите страну', None)
    for c in directory['countries']:
        if not c.get('archived',False): country.addItem(country_title(c),c['ref'])
    mode = QComboBox(); mode.setObjectName('membershipOrganization')
    for title,value in [('Принадлежность пока неизвестна','unknown'),('Регион напрямую - без дивизиона','region_direct'),('Через дивизион','division')]:mode.addItem(title,value)
    region = QComboBox(); region.setObjectName('membershipRegion'); division = QComboBox(); division.setObjectName('membershipDivision')
    form.addRow('Новая страна *',country); form.addRow('Новая принадлежность',mode)
    form.addRow('Новый регион',region); form.addRow('Новый дивизион',division)
    day = QDateEdit(QDate.currentDate()); day.setObjectName('membershipDate'); day.setCalendarPopup(True); day.setDisplayFormat('dd.MM.yyyy')
    if transfer:form.addRow('Дата перехода (включительно) *',day)
    old = _label(layout, name='membershipBefore'); new = _label(layout, name='membershipAfter')
    _label(layout, 'Прежняя связь действует до даты перехода, новая - начиная с неё. Дата не изменяет более ранние рейсы.' if transfer else
           'Исправление сохраняет начало и конец выбранного периода. Первая подтверждённая принадлежность неизвестного терминала действует за всю историю, без даты.')
    reason = _reason(layout); error = _label(layout, name='directoryError')
    buttons, save = _buttons(d,layout,'Подтвердить изменение'); key = str(uuid4())
    def selected():return next(p for p in row['periods'] if p['id']==periods.currentData())
    def describe(p):
        return 'страна '+str(_period_country(row,p) or 'не установлена')+', регион '+str(p['region_code'] or 'не установлен')+', дивизион '+str(p['division_code'] or ('без дивизиона' if p['organization_state']=='region_direct' else 'не установлен'))
    def update_preview():
        old.setText('Прежняя связь: '+describe(selected()))
        new.setText('Новая связь: страна '+str(country.currentData() or 'не выбрана')+', регион '+str(region.currentData() if mode.currentData()!='unknown' else 'неизвестен')+', дивизион '+str(division.currentData() if mode.currentData()=='division' else ('без дивизиона' if mode.currentData()=='region_direct' else 'неизвестен'))+
                    ('; с '+day.date().toString('dd.MM.yyyy')+' включительно' if transfer else '; границы выбранного периода сохраняются'))
        region.setEnabled(mode.currentData()!='unknown'); division.setEnabled(mode.currentData()=='division')
    def divisions_changed():
        previous=division.currentData(); division.blockSignals(True); division.clear(); division.addItem('Выберите дивизион',None)
        for code,v in sorted(directory['divisions'].items()):
            if v['region_code']==region.currentData() and not v.get('archived',False):division.addItem(v['name']+' ['+code+']',code)
        division.setCurrentIndex(max(0,division.findData(previous))); division.blockSignals(False); update_preview()
    def regions_changed():
        previous=region.currentData(); region.blockSignals(True); region.clear(); region.addItem('Выберите регион',None)
        for code,v in sorted(directory['regions'].items()):
            if v['country_ref']==country.currentData() and not v.get('archived',False):region.addItem(v['name']+' ['+code+']',code)
        region.setCurrentIndex(max(0,region.findData(previous))); region.blockSignals(False); divisions_changed()
    def load_period():
        p=selected(); country.setCurrentIndex(max(0,country.findData(_period_country(row,p)))); regions_changed()
        region.setCurrentIndex(max(0,region.findData(p['region_code']))); divisions_changed()
        division.setCurrentIndex(max(0,division.findData(p['division_code']))); mode.setCurrentIndex(mode.findData(p['organization_state']));update_preview()
    country.currentIndexChanged.connect(regions_changed);region.currentIndexChanged.connect(divisions_changed)
    division.currentIndexChanged.connect(update_preview);mode.currentIndexChanged.connect(update_preview);day.dateChanged.connect(update_preview);periods.currentIndexChanged.connect(load_period)
    load_period()
    def confirm():
        from .terminal_catalog import CatalogError
        def operation():
            if country.currentData() is None:raise CatalogError('Выберите страну.')
            org=mode.currentData()
            return controller.change_membership(operation_key=key,code=row['code'],
                mode='transfer' if transfer else ('establish' if len(row['periods'])==1 and all(p['organization_state']=='unknown' for p in row['periods']) and org!='unknown' else 'correct'),
                country_ref=country.currentData(),organization_state=org,region_code=region.currentData() if org!='unknown' else None,
                division_code=division.currentData() if org=='division' else None,period_id=periods.currentData() if not transfer else None,
                from_date=day.date().toString('yyyy-MM-dd') if transfer else None,reason=reason.text(),expected_revision=directory['revision'])
        _commit(d,save,error,operation,on_saved)
    buttons.accepted.connect(confirm); return d


def make_entity_details(parent, directory, kind, row):
    from PySide6.QtWidgets import QDialog,QVBoxLayout,QTextEdit,QDialogButtonBox
    import json
    d=QDialog(parent);d.setObjectName('directoryEntityDetails');d.setWindowTitle(TITLES[kind]+' '+row['code']);d.resize(800,540)
    layout=QVBoxLayout(d);text=QTextEdit();text.setReadOnly(True);text.setObjectName('directoryHistory');layout.addWidget(text)
    parts=[TITLES[kind]+': '+row['code']+' - '+row['name'],'Состояние: '+('В архиве' if row.get('archived',False) else 'Действует')]
    parts.append('История изменений:')
    for event in directory['operations']:
        req=event['request']
        if req.get('code')==row['code'] and req.get('entity_kind','terminal')==kind:
            parts.append(event['recorded_at']+' · '+event['actor']+' · '+json.dumps(req,ensure_ascii=False))
    text.setPlainText('\n'.join(parts));buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Close);buttons.button(QDialogButtonBox.StandardButton.Close).setText('Закрыть');buttons.rejected.connect(d.reject);layout.addWidget(buttons);return d

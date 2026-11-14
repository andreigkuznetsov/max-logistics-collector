"""Offline add-only directory. Nested entities remain drafts until the terminal commits."""
from copy import deepcopy
from uuid import uuid4


def unknown_codes(entry,codes):
    from .saved_flights import STRICT
    result=[]
    for fragment in entry.fragments:
        match=STRICT.fullmatch(fragment)
        if match:result.extend(match[k] for k in ('departure','arrival') if match[k] not in codes)
    return tuple(dict.fromkeys(result))


def country_title(row):
    return row['name']+(' ('+row['code']+')' if row.get('code') else ' (код не задан)')


def make_entity_dialog(parent,kind,state,on_added,*,parent_code=None):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QDialog,QVBoxLayout,QFormLayout,QLineEdit,QComboBox,QLabel,QDialogButtonBox
    from .storage.structure import _entity
    from .terminal_catalog import CatalogError
    plural={'country':'countries','region':'regions','division':'divisions'}[kind]
    title={'country':'Добавить страну','region':'Добавить регион','division':'Добавить дивизион'}[kind]
    d=QDialog(parent);d.setObjectName('add'+kind.title()+'Dialog');d.setWindowTitle(title);d.resize(510,250)
    layout=QVBoxLayout(d);form=QFormLayout();layout.addLayout(form)
    code=QLineEdit();code.setObjectName('entityCode');name=QLineEdit();name.setObjectName('entityName')
    form.addRow('Код *',code);form.addRow('Название *',name)
    ancestor=QComboBox();ancestor.setObjectName('entityParent')
    if kind!='country':
        source=state['countries'] if kind=='region' else state['regions']
        ancestor.addItem('Выберите родительскую запись',None)
        for key,row in sorted(source.items()):
            if not row.get('archived',False):ancestor.addItem(country_title(row) if kind=='region' else row['name']+' ['+key+']',key)
        ancestor.setCurrentIndex(max(0,ancestor.findData(parent_code)))
        form.addRow('Страна *' if kind=='region' else 'Регион *',ancestor)
    hint=QLabel('Черновик: будет сохранён только вместе с терминалом. Отмена добавления терминала удаляет все черновики.');hint.setWordWrap(True);layout.addWidget(hint)
    from .directory_widgets import error_label,clear_on_input
    error=error_label(layout,'entityError')
    buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
    buttons.button(QDialogButtonBox.StandardButton.Save).setText('Добавить в черновик');buttons.button(QDialogButtonBox.StandardButton.Save).setObjectName('saveEntity')
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('Отмена');buttons.rejected.connect(d.reject);layout.addWidget(buttons)
    def confirm():
        error.clear()
        entity=dict(code=code.text(),name=name.text())
        if kind!='country':entity['country_ref' if kind=='region' else 'region_code']=ancestor.currentData()
        try:
            key=code.text().strip().upper()
            if key in state[plural]:raise CatalogError('Запись с таким кодом уже существует.')
            trial=deepcopy(state);key=_entity(trial,kind,entity)
            if len(trial[plural])!=len(state[plural])+1:raise CatalogError('Запись с таким названием уже существует.')
        except (CatalogError,KeyError) as exc:error.setText(str(exc))
        else:
            on_added(key,trial[plural][key]);d.accept()
    buttons.accepted.connect(confirm)
    clear_on_input(d,error)
    return d


def make_add_dialog(parent,controller,on_saved,*,codes=(),source_entry=None):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QFormLayout,QComboBox,QLineEdit,
        QLabel,QTextEdit,QDialogButtonBox,QPushButton)
    dialog=QDialog(parent);dialog.setObjectName('addTerminalDialog');dialog.setWindowTitle('Добавить терминал');dialog.resize(800,540)
    layout=QVBoxLayout(dialog)
    if source_entry is not None:
        layout.addWidget(QLabel('Из сообщения: '+source_entry.message_date+' · '+source_entry.message_time))
        original=QTextEdit();original.setObjectName('terminalSourceText');original.setReadOnly(True)
        original.setPlainText(source_entry.record.current_version.text or '');original.setMaximumHeight(95);layout.addWidget(original)
    directory=controller.directory()
    state=dict(countries={r['ref']:dict(code=r['code'],name=r['name']) for r in directory['countries'] if not r.get('archived',False)},
        regions={k:deepcopy(v) for k,v in directory['regions'].items() if not v.get('archived',False)},
        divisions={k:deepcopy(v) for k,v in directory['divisions'].items() if not v.get('archived',False)})
    drafts={kind:[] for kind in ('country','region','division')}
    form=QFormLayout();layout.addLayout(form)
    code=QComboBox();code.setObjectName('terminalCode');code.setEditable(True);code.setInsertPolicy(QComboBox.InsertPolicy.NoInsert);code.setCompleter(None);code.addItems(codes)
    if len(codes)!=1:code.setCurrentIndex(-1)
    code.lineEdit().setPlaceholderText('AAA или A00; при двух неизвестных выберите один')
    name=QLineEdit();name.setObjectName('terminalName')
    country=QComboBox();country.setObjectName('terminalCountry')
    mode=QComboBox();mode.setObjectName('terminalOrganization')
    for title,value in [('Принадлежность пока неизвестна','unknown'),('Регион напрямую - отсутствие дивизиона подтверждено','region_direct'),('Через дивизион выбранного региона','division')]:mode.addItem(title,value)
    region=QComboBox();region.setObjectName('terminalRegion');division=QComboBox();division.setObjectName('terminalDivision')
    adds={}
    def entity_row(widget,kind):
        row=QHBoxLayout();row.addWidget(widget,1);button=QPushButton('Добавить…');button.setObjectName('add'+kind.title());row.addWidget(button);adds[kind]=button;return row
    form.addRow('Код *',code);form.addRow('Название *',name);form.addRow('Страна *',entity_row(country,'country'))
    form.addRow('Организационная принадлежность',mode);form.addRow('Регион',entity_row(region,'region'));form.addRow('Дивизион',entity_row(division,'division'))
    note=QLabel('Первая установленная принадлежность применяется ко всей истории. Неизвестная принадлежность не означает подчинение стране. Новые страна, регион и дивизион - черновики до сохранения терминала.');note.setWordWrap(True);layout.addWidget(note)
    from .directory_widgets import error_label,clear_on_input
    error=error_label(layout,'terminalError')
    buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
    save=buttons.button(QDialogButtonBox.StandardButton.Save);save.setText('Добавить терминал');save.setObjectName('saveTerminal')
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('Отмена');buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
    operation_key=str(uuid4())
    def divisions_changed():
        previous=division.currentData();division.clear();division.addItem('Выберите дивизион',None)
        for key,row in sorted(state['divisions'].items()):
            if row['region_code']==region.currentData():division.addItem(row['name']+' ['+key+']',key)
        division.setCurrentIndex(max(0,division.findData(previous)))
    def regions_changed():
        previous=region.currentData();region.clear();region.addItem('Выберите регион',None)
        for key,row in sorted(state['regions'].items()):
            if row['country_ref']==country.currentData() and country.currentData() is not None:region.addItem(row['name']+' ['+key+']',key)
        region.setCurrentIndex(max(0,region.findData(previous)));divisions_changed()
    def countries_changed(selected=None):
        previous=country.currentData() if selected is None else selected
        country.clear();country.addItem('Выберите страну',None)
        for key,row in sorted(state['countries'].items()):country.addItem(country_title(row),key)
        country.setCurrentIndex(max(0,country.findData(previous)));regions_changed()
    def mode_changed():
        region.setEnabled(mode.currentData()!='unknown');adds['region'].setEnabled(mode.currentData()!='unknown')
        division.setEnabled(mode.currentData()=='division');adds['division'].setEnabled(mode.currentData()=='division')
    def open_entity(kind):
        def added(key,value):
            plural={'country':'countries','region':'regions','division':'divisions'}[kind]
            state[plural][key]=value;drafts[kind].append(deepcopy(value))
            if kind=='country':countries_changed(key)
            elif kind=='region':
                country.setCurrentIndex(country.findData(value['country_ref']));regions_changed();region.setCurrentIndex(region.findData(key))
            else:
                parent=value['region_code'];country.setCurrentIndex(country.findData(state['regions'][parent]['country_ref']));regions_changed();region.setCurrentIndex(region.findData(parent));divisions_changed();division.setCurrentIndex(division.findData(key))
        make_entity_dialog(dialog,kind,state,added,parent_code=country.currentData() if kind=='region' else region.currentData()).exec()
    for kind,button in adds.items():button.clicked.connect(lambda checked=False,kind=kind:open_entity(kind))
    country.currentIndexChanged.connect(regions_changed);region.currentIndexChanged.connect(divisions_changed);mode.currentIndexChanged.connect(mode_changed)
    countries_changed();mode_changed()
    def confirm():
        error.clear()
        save.setEnabled(False)
        try:
            state_value=mode.currentData()
            view,_=controller.add_terminal(operation_key=operation_key,code=code.lineEdit().text(),name=name.text(),country_ref=country.currentData(),drafts=drafts,
                organization_state=state_value,region_code=region.currentData() if state_value!='unknown' else None,division_code=division.currentData() if state_value=='division' else None)
            on_saved(view)
        except Exception as exc:
            from .terminal_catalog import CatalogError
            error.setText(str(exc) if isinstance(exc,CatalogError) else 'Не удалось подтвердить сохранение. Повторите с теми же данными: дубль не создастся.')
        else:dialog.accept()
        finally:save.setEnabled(True)
    buttons.accepted.connect(confirm)
    clear_on_input(dialog,error)
    return dialog


def make_terminal_details(parent,row):
    from PySide6.QtWidgets import QDialog,QVBoxLayout,QTextEdit,QDialogButtonBox
    import json
    d=QDialog(parent);d.setObjectName('terminalDetails');d.setWindowTitle('Терминал '+row['code']);d.resize(820,560)
    layout=QVBoxLayout(d);text=QTextEdit();text.setObjectName('terminalDetailsText');text.setReadOnly(True);layout.addWidget(text)
    parts=[row['code']+' - '+row['name'],'Страна: '+country_title(dict(name=row['country'] or 'не указана',code=row.get('country_code'))),'Источник: '+row['source'],'Регион: '+str(row['region'] or '-'),'Дивизион: '+str(row['division'] or ('Без дивизиона' if row['organization_state']=='region_direct' else '-')),'Применимость принадлежности:']
    for p in row.get('periods',[]):
        bounds=('Вся история' if p['start'] is None else 'С '+p['start'])+(' до '+p['end']+' (не включая)' if p['end'] else '')
        from .storage.structure import _period_country
        parts.append(bounds+': '+{'unknown':'Принадлежность не определена','region_direct':'Регион напрямую, без дивизиона','division':'Через дивизион'}[p['organization_state']]+'; страна '+str(_period_country(row,p) or '-')+'; регион '+str(p['region_code'] or '-')+'; дивизион '+str(p['division_code'] or '-'))
    if row.get('legacy_effective_from'):parts.append('Прежняя дата v9 (сохранена как метаданные, не ограничивает первую принадлежность): '+row['legacy_effective_from'])
    legacy=row.get('legacy_basis')
    if legacy:
        event=legacy['operation']
        parts.append('Историческое основание прежней карточки: импорт '+str(legacy['source_import_id'])+'; имена и связи закреплены по этой версии. Новые изменения проходят текущие проверки.')
        parts.append('Прежнее добавление: '+event['recorded_at']+' · '+event['actor']+' · '+json.dumps(event['request'],ensure_ascii=False))
    parts.append('Техническая история:')
    for event in row.get('history',[]):parts.append(event['recorded_at']+' · '+event['actor']+' · '+event['request']['kind']+' · '+json.dumps(event['request'],ensure_ascii=False))
    text.setPlainText('\n'.join(parts));buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Close);buttons.button(QDialogButtonBox.StandardButton.Close).setText('Закрыть');buttons.rejected.connect(d.reject);layout.addWidget(buttons);return d


def make_directory_dialog(parent,controller,on_saved,*,directory=None):
    from PySide6.QtCore import Qt,QSignalBlocker
    from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QPushButton,QTableWidget,
        QTableWidgetItem,QHeaderView,QAbstractItemView,QComboBox,QCheckBox,QWidget)
    from .directory_editor_desktop import make_edit_dialog,make_archive_dialog,make_membership_dialog,make_entity_details
    from .directory_widgets import ActionFlow,DirectoryKindCombo
    d=QDialog(parent);d.setObjectName('terminalDirectory');d.setWindowTitle('Справочники');d.resize(1150,740)
    layout=QVBoxLayout(d);filters=QHBoxLayout();layout.addLayout(filters)
    kind=DirectoryKindCombo();kind.setObjectName('directoryKind')
    for title,value in [('Терминалы','terminal'),('Страны','country'),('Регионы','region'),('Дивизионы','division')]:kind.addItem(title,value)
    kind.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents);filters.addWidget(kind)
    search=QLineEdit();search.setObjectName('terminalSearch');search.setPlaceholderText('Поиск по коду и названию');search.setClearButtonEnabled(True);search.setMinimumWidth(140);filters.addWidget(search,1)
    archive=QCheckBox('Показать архивные');archive.setObjectName('showArchived');filters.addWidget(archive)
    table=QTableWidget();table.setObjectName('terminalTable')
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive);table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    layout.addWidget(table,1);count=QLabel();count.setObjectName('terminalCount');layout.addWidget(count)
    info=QLabel('Архив сохраняет известный код и историю. Принадлежность на дату рейса меняется только явным исправлением или переводом. Подробности: двойной щелчок или Enter.');info.setWordWrap(True);layout.addWidget(info)
    action_box=QWidget();action_box.setObjectName('directoryActions');flow=ActionFlow(action_box);layout.addWidget(action_box)
    add=QPushButton('Добавить терминал');add.setObjectName('addTerminal')
    edit=QPushButton('Редактировать');edit.setObjectName('editDirectory')
    details=QPushButton('Подробности и история');details.setObjectName('terminalDetailsButton')
    correct=QPushButton('Исправить ошибку');correct.setObjectName('correctMembership')
    transfer=QPushButton('Изменить принадлежность');transfer.setObjectName('transferMembership')
    archival=QPushButton('Архивировать');archival.setObjectName('archiveDirectory')
    close=QPushButton('Закрыть');close.setObjectName('closeDirectory');close.clicked.connect(d.accept)
    buttons=(add,edit,details,correct,transfer,archival,close)
    shared='border:1px solid #a7acb3;border-radius:3px;padding:3px 8px;background:#f4f4f4;'
    action_box.setStyleSheet('QPushButton {'+shared+'} QPushButton:hover {background:#e6eef7;} QPushButton:pressed {background:#d6e4f3;} QPushButton:disabled {color:#888;background:#eee;border-color:#ccc;}')
    kind.setStyleSheet('QComboBox {'+shared+'padding-right:24px;} QComboBox::drop-down {width:20px;border:0;} QComboBox::down-arrow {image:none;} QComboBox:hover {background:#e6eef7;}')
    for button in buttons:
        button.setAutoDefault(False);button.setDefault(False);flow.addWidget(button);button.ensurePolished()
    kind.ensurePolished();search.ensurePolished()
    height=max(search.sizeHint().height(),kind.sizeHint().height(),*(b.sizeHint().height() for b in buttons))
    for control in (kind,search,*buttons):control.setFixedHeight(height)
    kind.setMinimumWidth(max(kind.fontMetrics().horizontalAdvance(kind.itemText(i)) for i in range(kind.count()))+46)
    for first,second in zip((search,archive,table,*buttons),(archive,table,*buttons)):QWidget.setTabOrder(first,second)
    writable=bool(controller is not None and controller.can_add_terminal)
    for button in (add,edit,correct,transfer,archival):button.setVisible(writable)
    current=directory if directory is not None else controller.directory()
    kind.setEnabled('revision' in current);displayed_kind=None;updating=False
    selection_actions=(edit,details,correct,transfer,archival)
    def selected():
        # A row belongs to the rendered model, never to the selector's next value.
        if updating or displayed_kind!=kind.currentData():return None
        cell=table.item(table.currentRow(),0)
        if cell is None or not cell.isSelected():return None
        if cell.data(Qt.ItemDataRole.UserRole+1)!=displayed_kind:return None
        return displayed_kind,cell.data(Qt.ItemDataRole.UserRole)
    def enable():
        choice=selected();row=choice[1] if choice else None
        terminal=bool(choice and choice[0]=='terminal');active=bool(row and not row.get('archived',False))
        details.setEnabled(bool(choice));edit.setEnabled(active);correct.setEnabled(active and terminal)
        transfer.setEnabled(bool(writable and active and terminal and any(p['organization_state']!='unknown' for p in row['periods'])))
        transfer.setToolTip('Для неизвестной принадлежности сначала используйте «Исправить ошибку»: первая подтверждённая связь действует за всю историю.')
        archival.setEnabled(bool(choice));archival.setText('Восстановить' if row and row.get('archived',False) else 'Архивировать')
    def render():
        nonlocal displayed_kind,updating
        entity=kind.currentData();previous=selected()
        previous_code=previous[1]['code'] if previous else None
        sort_column=table.horizontalHeader().sortIndicatorSection() if displayed_kind==entity else 0
        sort_order=table.horizontalHeader().sortIndicatorOrder() if displayed_kind==entity else Qt.SortOrder.AscendingOrder
        updating=True
        for button in selection_actions:button.setEnabled(False)
        # All selection/current-index signals are suppressed until kind, rows and current
        # index form one coherent model. Switching types never reuses another type's key.
        blocker=QSignalBlocker(table)
        try:
            table.setSortingEnabled(False);table.clearSelection();table.setCurrentCell(-1,-1)
            table.clearContents();table.setRowCount(0)
            if entity=='terminal':rows=list(current['entries']);headers=['Код','Название','Страна','Принадлежность','Регион','Дивизион','Состояние']
            elif entity=='country':rows=[dict(r,code=r['ref']) for r in current['countries']];headers=['Код','Название','Состояние']
            else:rows=list(current['regions' if entity=='region' else 'divisions'].values());headers=['Код','Название','Страна' if entity=='region' else 'Регион','Состояние']
            total=len(rows);rows=[r for r in rows if (archive.isChecked() or not r.get('archived',False)) and search.text().strip().casefold() in (r['code']+' '+r['name']).casefold()]
            table.setColumnCount(len(headers));table.setHorizontalHeaderLabels(headers);table.setRowCount(len(rows))
            for i,row in enumerate(rows):
                status='В архиве' if row.get('archived',False) else 'Действует'
                if entity=='terminal':
                    org={'unknown':'Принадлежность не определена','region_direct':'Напрямую в регион','division':'Через дивизион'}[row['organization_state']]
                    values=[row['code'],row['name'],country_title(dict(name=row['country'],code=row.get('country_code'))) if row['country'] else 'не указана',org,row['region'] or '-',row['division'] or ('Без дивизиона' if row['organization_state']=='region_direct' else '-'),status]
                elif entity=='country':values=[row['code'],row['name'],status]
                else:values=[row['code'],row['name'],str(row.get('country_ref' if entity=='region' else 'region_code') or 'не установлена'),status]
                for j,value in enumerate(values):
                    cell=QTableWidgetItem(value);cell.setData(Qt.ItemDataRole.UserRole,row);cell.setData(Qt.ItemDataRole.UserRole+1,entity);cell.setToolTip(value);table.setItem(i,j,cell)
            for col,width in enumerate((100,230,180,210,170,170,120)[:len(headers)]):table.setColumnWidth(col,width)
            table.sortItems(min(max(0,sort_column),len(headers)-1),sort_order);table.setSortingEnabled(True)
            count.setText('Показано: '+str(len(rows))+' из '+str(total))
            add.setText({'terminal':'Добавить терминал','country':'Добавить страну','region':'Добавить регион','division':'Добавить дивизион'}[entity])
            displayed_kind=entity;table.setProperty('directoryKind',entity)
            for i in range(table.rowCount()):
                if table.item(i,0).data(Qt.ItemDataRole.UserRole)['code']==previous_code:table.setCurrentCell(i,0);table.selectRow(i);break
        finally:
            del blocker;updating=False
        enable();flow.invalidate()
    def saved(view):
        nonlocal current
        on_saved(view);current=controller.directory();render()
    def open_details():
        choice=selected()
        if choice:
            entity,row=choice
            (make_terminal_details(d,row) if entity=='terminal' else make_entity_details(d,current,entity,row)).exec()
    def add_new():
        if updating or displayed_kind!=kind.currentData():return
        (make_add_dialog(d,controller,saved) if displayed_kind=='terminal' else make_edit_dialog(d,controller,saved,displayed_kind)).exec()
    def edit_selected():
        choice=selected()
        if choice:make_edit_dialog(d,controller,saved,*choice).exec()
    def membership(transfer_mode):
        choice=selected()
        if choice and choice[0]=='terminal':make_membership_dialog(d,controller,saved,choice[1],transfer=transfer_mode).exec()
    def archive_selected():
        choice=selected()
        if choice:make_archive_dialog(d,controller,saved,*choice).exec()
    table.itemActivated.connect(lambda *_:open_details());details.clicked.connect(open_details);add.clicked.connect(add_new);edit.clicked.connect(edit_selected)
    correct.clicked.connect(lambda:membership(False));transfer.clicked.connect(lambda:membership(True));archival.clicked.connect(archive_selected)
    table.itemSelectionChanged.connect(enable);table.currentCellChanged.connect(enable)
    search.textChanged.connect(render);archive.toggled.connect(render);kind.currentIndexChanged.connect(render);render();return d

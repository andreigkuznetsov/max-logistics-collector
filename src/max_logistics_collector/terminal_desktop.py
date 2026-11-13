"""Offline directory and add-only terminal dialog; no catalog editor or MAX activity."""
from uuid import uuid4


def unknown_codes(entry,codes):
    from .saved_flights import STRICT
    result=[]
    for fragment in entry.fragments:
        match=STRICT.fullmatch(fragment)
        if match:
            result.extend(match[k] for k in ('departure','arrival') if match[k] not in codes)
    return tuple(dict.fromkeys(result))


def make_add_dialog(parent,controller,on_saved,*,codes=(),source_entry=None):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (QDialog,QVBoxLayout,QFormLayout,QComboBox,QLineEdit,
        QLabel,QTextEdit,QDialogButtonBox)
    dialog=QDialog(parent);dialog.setObjectName('addTerminalDialog');dialog.setWindowTitle('Добавить терминал')
    dialog.resize(760,610);layout=QVBoxLayout(dialog)
    if source_entry is not None:
        label=QLabel('Из сообщения: '+source_entry.message_date+' · '+source_entry.message_time)
        layout.addWidget(label)
        original=QTextEdit();original.setObjectName('terminalSourceText');original.setReadOnly(True)
        original.setPlainText(source_entry.record.current_version.text or '');original.setMaximumHeight(95);layout.addWidget(original)
    form=QFormLayout();layout.addLayout(form)
    code=QComboBox();code.setObjectName('terminalCode');code.setEditable(True);code.setInsertPolicy(QComboBox.InsertPolicy.NoInsert);code.setCompleter(None)
    code.addItems(codes)
    if len(codes)!=1:code.setCurrentIndex(-1)
    code.lineEdit().setPlaceholderText('AAA или A00; при двух неизвестных выберите один')
    name=QLineEdit();name.setObjectName('terminalName')
    country=QComboBox();country.setObjectName('terminalCountry');country.setEditable(True);country.setInsertPolicy(QComboBox.InsertPolicy.NoInsert);country.setCompleter(None)
    directory=controller.directory();country.addItems([r['name'] for r in directory['countries']]);country.setCurrentIndex(-1)
    country.lineEdit().setPlaceholderText('Выберите страну или введите название новой')
    country_note=QLabel();country_note.setObjectName('newCountryNote');country_note.setWordWrap(True);country_note.setTextFormat(Qt.TextFormat.PlainText)
    mode=QComboBox();mode.setObjectName('terminalOrganization')
    for title,value in [('Принадлежность пока неизвестна','unknown'),('Регион напрямую — отсутствие дивизиона подтверждено','region_direct'),('Через дивизион выбранного региона','division')]:mode.addItem(title,value)
    region=QComboBox();region.setObjectName('terminalRegion');region.addItem('Выберите существующий регион',None)
    for key,value in sorted(directory['regions'].items()):region.addItem(value+' ['+key+']',key)
    division=QComboBox();division.setObjectName('terminalDivision')
    effective=QLineEdit();effective.setObjectName('terminalEffectiveFrom');effective.setPlaceholderText('ГГГГ-ММ-ДД; оставить пустым, если дата не подтверждена')
    for title,widget in [('Код *',code),('Название *',name),('Страна *',country),('',country_note),('Организационная принадлежность',mode),('Регион',region),('Дивизион',division),('Дата начала действия (подтверждённая)',effective)]:form.addRow(title,widget)
    note=QLabel('Страна — географический атрибут. Неизвестная принадлежность не означает подчинение стране. Без подтверждённой даты историческое распределение недоступно.')
    note.setWordWrap(True);layout.addWidget(note)
    error=QLabel();error.setObjectName('terminalError');error.setWordWrap(True);error.setTextFormat(Qt.TextFormat.PlainText);error.setStyleSheet('color:#b42318');layout.addWidget(error)
    buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
    save=buttons.button(QDialogButtonBox.StandardButton.Save);save.setText('Добавить терминал');save.setObjectName('saveTerminal')
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('Отмена');buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
    operation_key=str(uuid4())
    def country_changed():
        value=country.currentText().strip()
        existing={r['name'].casefold() for r in directory['countries']}
        country_note.setText('Новая страна будет добавлена вместе с терминалом.' if value and value.casefold() not in existing else '')
    def divisions_changed():
        division.clear();division.addItem('Выберите дивизион',None)
        for key,row in sorted(directory['divisions'].items()):
            if row['region_code']==region.currentData():division.addItem(row['name']+' ['+key+']',key)
    def mode_changed():
        known=mode.currentData()!='unknown'
        region.setEnabled(known);division.setEnabled(mode.currentData()=='division');effective.setEnabled(known)
        if not known:
            region.setCurrentIndex(0);effective.clear()
        if mode.currentData()!='division':division.setCurrentIndex(0)
    country.currentTextChanged.connect(country_changed);region.currentIndexChanged.connect(divisions_changed);mode.currentIndexChanged.connect(mode_changed)
    divisions_changed();mode_changed()
    def confirm():
        save.setEnabled(False)
        try:
            state=mode.currentData()
            view,_=controller.add_terminal(operation_key=operation_key,code=code.lineEdit().text(),name=name.text(),country=country.lineEdit().text(),
                organization_state=state,region_code=region.currentData() if state!='unknown' else None,
                division_code=division.currentData() if state=='division' else None,effective_from=(effective.text().strip() or None) if state!='unknown' else None)
            on_saved(view)
        except Exception as exc:
            from .terminal_catalog import CatalogError
            error.setText(str(exc) if isinstance(exc,CatalogError) else 'Не удалось подтвердить сохранение. Повторите с теми же данными: дубль не создастся.')
        else:dialog.accept()
        finally:save.setEnabled(True)
    buttons.accepted.connect(confirm)
    return dialog


def make_directory_dialog(parent,controller,on_saved,*,directory=None):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QPushButton,
        QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView)
    d=QDialog(parent);d.setObjectName('terminalDirectory');d.setWindowTitle('Справочник терминалов');d.resize(1150,720)
    layout=QVBoxLayout(d);search=QLineEdit();search.setObjectName('terminalSearch');search.setPlaceholderText('Поиск по коду и названию');search.setClearButtonEnabled(True);layout.addWidget(search)
    table=QTableWidget(0,8);table.setObjectName('terminalTable')
    table.setHorizontalHeaderLabels(['Код','Название','Страна','Принадлежность','Регион','Дивизион','Дата начала действия','Историческое основание'])
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive);table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    for col,width in enumerate((85,230,145,180,170,170,155,220)):table.setColumnWidth(col,width)
    layout.addWidget(table,1);count=QLabel();count.setObjectName('terminalCount');layout.addWidget(count)
    info=QLabel('Код может быть распознан без подтверждённой исторической принадлежности. Отсутствие страны или даты в старом импорте не заполняется предположением.');info.setWordWrap(True);layout.addWidget(info)
    actions=QHBoxLayout();layout.addLayout(actions)
    add=QPushButton('Добавить терминал');add.setObjectName('addTerminal');actions.addWidget(add)
    add.setVisible(controller is not None and controller.can_add_terminal)
    close=QPushButton('Закрыть');close.clicked.connect(d.accept);actions.addStretch();actions.addWidget(close)
    current=directory if directory is not None else controller.directory()
    def render():
        rows=[r for r in current['entries'] if search.text().strip().casefold() in (r['code']+' '+r['name']).casefold()]
        table.setSortingEnabled(False);table.setRowCount(len(rows))
        for i,row in enumerate(rows):
            state={'unknown':'Неизвестна','region_direct':'Напрямую в регион','division':'Через дивизион'}[row['organization_state']]
            values=[row['code'],row['name'],row['country'] or 'не указана',state,row['region'] or 'не подтверждён',row['division'] or ('Без дивизиона' if row['organization_state']=='region_direct' else 'не подтверждён'),row['effective_from'] or 'не подтверждена','С указанной даты' if row['effective_from'] else 'Не подтверждено на дату рейса']
            for j,value in enumerate(values):
                cell=QTableWidgetItem(value);cell.setData(Qt.ItemDataRole.UserRole,row['code']);cell.setToolTip('<qt>'+__import__('html').escape(value)+'</qt>');table.setItem(i,j,cell)
        table.setSortingEnabled(True);count.setText('Показано: '+str(len(rows))+' из '+str(len(current['entries'])))
    def saved(view):
        nonlocal current
        on_saved(view);current=controller.directory();render()
    def open_add():make_add_dialog(d,controller,saved).exec()
    add.clicked.connect(open_add);search.textChanged.connect(render);render()
    return d

"""Explicit confirmation UI. Only the controller writes; dismissing does nothing."""
from datetime import date, datetime, timedelta, timezone
from heapq import merge
import re
from uuid import uuid4

from .saved_flights import FORMATTED_ROUTE, NEXT_CANDIDATE, URL_TOKEN, flight_candidate_text


SOURCE_TRAILING_DIGITS = re.compile(
    r'[ \t\u00a0\u202f]+(?P<digits>[0-9]+)(?![\w/\\\-\u2013\u2014]|[.:]\w)')


def _candidate_source_quotes(entry):
    """Show nearby source digits without treating them as a suggested number."""
    source = flight_candidate_text(entry.record.current_version)
    quotes = {}
    urls = tuple(match.span() for match in URL_TOKEN.finditer(source))
    for match in FORMATTED_ROUTE.finditer(source):
        if match[0] not in entry.fragments or match.end('arrival') != match.end():
            continue
        if any(start <= match.start() < end for start, end in urls):
            continue
        tail = SOURCE_TRAILING_DIGITS.match(source, match.end())
        if tail and not NEXT_CANDIDATE.match(source, tail.start('digits')):
            quotes[match[0] + tail[0]] = None
    return tuple(quotes)


def make_dialog(parent, entry, controller, refreshed, *, undo=False, exclude=False):
    from PySide6.QtCore import Qt, QUrl, QObject, QEvent
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel,
        QTextEdit, QLineEdit, QComboBox, QPushButton, QDialogButtonBox, QApplication)

    dialog = QDialog(parent)
    dialog.setObjectName(('undoExclusionDialog' if undo else 'excludeFlightDialog') if exclude else
                         ('undoFlightDialog' if undo else 'correctFlightDialog'))
    dialog.setWindowTitle(('Отменить исключение' if undo else 'Исключить из статистики') if exclude else
                          ('Отменить исправление' if undo else 'Исправить номер рейса'))
    dialog.resize(780, 680)
    layout = QVBoxLayout(dialog)
    label = QLabel('Дата сообщения: ' + display_message_datetime(entry.message_date, entry.message_time))
    label.setObjectName('messageDate')
    label.setTextFormat(Qt.TextFormat.PlainText)
    layout.addWidget(label)
    author = QLabel('Автор: '+(entry.record.effective_author_name or 'Автор неизвестен'))
    author.setObjectName('messageAuthor'); author.setTextFormat(Qt.TextFormat.PlainText)
    author.setWordWrap(True); layout.addWidget(author)
    text = QTextEdit(); text.setObjectName('originalText'); text.setReadOnly(True)
    text.setPlainText(entry.record.current_version.text or '')
    layout.addWidget(text, 1)
    link = QLineEdit(entry.link); link.setObjectName('sourceLink'); link.setReadOnly(True)
    layout.addWidget(link)
    source_buttons = QHBoxLayout()
    open_button = QPushButton('Открыть в MAX'); open_button.setObjectName('openMax')
    open_button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(entry.link)))
    copy_button = QPushButton('Копировать ссылку'); copy_button.setObjectName('copyLink')
    copy_status = QLabel(); copy_status.setObjectName('copyStatus')
    def copy():
        QApplication.clipboard().setText(entry.link); copy_status.setText('Ссылка скопирована')
    copy_button.clicked.connect(copy)
    source_buttons.addWidget(open_button); source_buttons.addWidget(copy_button)
    source_buttons.addWidget(copy_status); source_buttons.addStretch()
    layout.addLayout(source_buttons)
    if not undo and (quotes := _candidate_source_quotes(entry)):
        origin = entry.number_source.capitalize() if entry.number_source else 'Из сообщения'
        source_quote = QLabel(origin + ' (рядом с кандидатом): ' + '; '.join(quotes))
        source_quote.setObjectName('candidateSourceQuote')
        source_quote.setTextFormat(Qt.TextFormat.PlainText)
        source_quote.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        source_quote.setWordWrap(True)
        layout.addWidget(source_quote)
    candidate = None
    if exclude:
        layout.addWidget(QLabel('Номер рейса или распознанный кандидат'))
        candidate = QLineEdit(entry.number_text); candidate.setObjectName('candidateNumber')
        candidate.setReadOnly(True); layout.addWidget(candidate)
        note = QLabel(('После отмены прежнее решение будет проверено по текущей версии, дате и справочнику.'
                       if undo else 'Сообщение будет исключено из статистики. Исходный текст и история сохранятся. Исключение можно отменить'))
        number = None
    elif undo:
        note = QLabel('Текущее исправление: '+entry.correction['number']+
            '\nПосле отмены прежнее решение будет проверено по текущей версии и справочнику.')
        number = None
    else:
        suggestions, incomplete = controller.number_suggestions(entry)
        number = QComboBox(); number.setObjectName('flightNumber'); number.setEditable(True)
        for value, basis in suggestions:
            number.addItem(value + ' · ' + basis, value)
        number.setCurrentIndex(-1)
        if len(suggestions) > 1:
            explanation = 'Выберите номер из списка. Рядом с каждым номером указано основание.'
        elif suggestions:
            explanation = 'Выберите предложенный номер или исправьте его вручную.'
        else:
            explanation = 'Введите полный номер рейса.'
            if len(incomplete) == 1:
                number.setEditText(incomplete[0])
                explanation += ' Если отсутствует суффикс, укажите его цифрами.'
        note = QLabel(explanation)
        # Keep source candidates selectable without rewriting typed spelling on
        # focus loss/Return (Qt's default completer matches without case).
        number.setCompleter(None)
        number.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        layout.addWidget(QLabel('Номер рейса · ДДММ + два кода терминалов + цифровой суффикс'))
        layout.addWidget(number)
    note.setObjectName('decisionExplanation'); note.setTextFormat(Qt.TextFormat.PlainText); note.setWordWrap(True)
    layout.addWidget(note)
    layout.addWidget(QLabel('Причина · обязательно, максимум 255 символов'))
    reason = QLineEdit(); reason.setObjectName('decisionReason')
    layout.addWidget(reason)
    counter = QLabel('0 / 255'); counter.setObjectName('reasonCounter'); layout.addWidget(counter)
    error = QLabel(); error.setObjectName('decisionError'); error.setTextFormat(Qt.TextFormat.PlainText)
    error.setWordWrap(True); error.setStyleSheet('color:#a82b26'); layout.addWidget(error)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel)
    apply_button = buttons.button(QDialogButtonBox.StandardButton.Apply)
    apply_button.setText(('Отменить исключение' if undo else 'Исключить') if exclude else
                         ('Отменить исправление' if undo else 'Применить'))
    apply_button.setObjectName('confirmDecision'); apply_button.setEnabled(False)
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('Отмена')
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    # Keep this UUID after an uncertain result. A retry cannot append twice.
    operation_key = str(uuid4())
    def reason_changed(value):
        counter.setText(str(len(value))+' / 255')
        apply_button.setEnabled(bool(value.strip()) and len(value)<=255 and '\0' not in value)
    reason.textChanged.connect(reason_changed)
    if number is not None:
        reasons = {
            'Номер из сообщения': 'Номер рейса указан в исходном сообщении',
            'Исправлено оформление': 'Исправлено оформление номера рейса',
            'Найден в сохранённых сообщениях':
                'Номер найден в сохранённых сообщениях за ту же дату рейса и по тому же маршруту',
        }
        automatic_reason = ''
        reason_edited = False

        def mark_reason_edited():
            nonlocal reason_edited
            reason_edited = True

        def select_suggestion(index):
            nonlocal automatic_reason
            if index < 0:
                return
            value, basis = suggestions[index]
            number.setEditText(value)
            if not reason_edited and reason.text() == automatic_reason:
                automatic_reason = reasons.get(basis, '')
                reason.setText(automatic_reason)

        def edit_number(value):
            nonlocal automatic_reason
            if automatic_reason and not reason_edited and reason.text() == automatic_reason:
                reason.clear()
                automatic_reason = ''

        reason.textEdited.connect(mark_reason_edited)
        number.lineEdit().textEdited.connect(edit_number)
        number.currentIndexChanged.connect(select_suggestion)
        number.activated.connect(select_suggestion)

    def confirm():
        apply_button.setEnabled(False); error.clear()
        try:
            if exclude:
                action = controller.undo_exclusion if undo else controller.exclude
                projection, receipt = action(entry, reason.text(), operation_key)
            elif undo:
                projection, receipt = controller.undo(entry, reason.text(), operation_key)
            else:
                projection, receipt = controller.apply(entry, number.lineEdit().text(), reason.text(), operation_key)
            refreshed(projection)
        except Exception as failure:
            from .storage.errors import StorageError
            error.setText(str(failure) if isinstance(failure, StorageError) else
                'Не удалось подтвердить сохранение. Значения сохранены в диалоге; повторите запрос или проверьте копию.')
            reason_changed(reason.text())
            return
        dialog.accept()
    apply_button.clicked.connect(confirm)
    class ConfirmInput(QObject):
        def eventFilter(self, obj, event):
            if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                # Enter can select an open suggestion. Only the confirmation
                # button can commit the displayed values.
                if number is not None and number.view().isVisible():
                    return False
                return True
            return False
    dialog._confirm_input = ConfirmInput(dialog)
    for field in ([number, number.lineEdit(), reason] if number is not None else
                  [candidate, reason] if candidate is not None else [reason]):
        field.installEventFilter(dialog._confirm_input)
    return dialog


def decision_text(value):
    if value is None:
        return 'исходное распознавание'
    return 'Ручное исключение' if value.get('kind')=='exclude' else value['number']


def display_message_datetime(day, clock):
    try:
        formatted = date.fromisoformat(day).strftime('%d.%m.%Y')
    except ValueError:
        return 'не установлена'
    return formatted if clock == '—' else f'{formatted} {clock[:5]}'


def _history_time(value):
    timestamp = datetime.fromisoformat(value)
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return timestamp.astimezone(timezone(timedelta(hours=3)))


def _event_text(timestamp, action, before, after, *, actor=None, reason=None, evidence=None):
    lines = [f'{timestamp:%d.%m.%Y %H:%M} - {action}',
             f'Прежнее значение: {before}', f'Новое значение: {after}']
    if actor:
        lines.append('Оператор: ' + actor)
    if reason:
        lines.append('Причина: ' + reason)
    if evidence:
        lines.append(evidence)
    return '\n'.join(lines)


def history_text(entry):
    lines = ['Исходное распознавание: '+('; '.join(entry.fragments) or 'кандидат отсутствует')]
    if entry.correction:
        lines.append('Сохранённое исправление: '+entry.correction['number']+
                     ' - версия сообщения '+str(entry.correction['source_revision']))
    else:
        lines.append('Действующего исправления нет.')
    if entry.exclusion:
        lines.append('Сохранённое ручное исключение - версия сообщения '+str(entry.exclusion['source_revision'])+
                     '\nПричина: '+entry.exclusion_reason)

    combined = []
    events = {event['id']: event for event in entry.history}
    for event in entry.history:
        kind = event['kind']
        if kind == 'exclude':
            action = 'Сообщение исключено из статистики'
        elif kind == 'apply':
            action = 'Номер рейса исправлен'
        elif events[event['undo_of']]['kind'] == 'exclude':
            action = 'Исключение отменено'
        else:
            action = 'Исправление номера рейса отменено'
        timestamp = _history_time(event['recorded_at'])
        evidence = ('Исходные кандидаты версии '+str(event['source_revision'])+': '+
                    ('; '.join(event['basis']['raw_fragments']) or 'нет'))
        combined.append((timestamp, _event_text(
            timestamp, action, decision_text(event['before']), decision_text(event['after']),
            actor=event['actor'], reason=event['reason'], evidence=evidence)))
    author_events = []
    previous = None
    for _, name, stamp in entry.record.manual_author_history:
        timestamp = _history_time(stamp)
        action = 'Автор указан' if name is not None else 'Указание автора отменено'
        effective = name or 'автоматическое имя при наличии'
        author_events.append((timestamp, _event_text(timestamp, action, previous or 'без ручного указания', effective)))
        previous = name
    lines.extend(text for _, text in merge(combined, author_events, key=lambda item: item[0]))
    return '\n\n'.join(lines)

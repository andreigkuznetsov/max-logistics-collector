from types import SimpleNamespace

from max_logistics_collector.flight_corrections import CorrectionSession


def record(key, text, year):
    return SimpleNamespace(
        source_system='max', identity_namespace='max_link', chat_id='synthetic',
        source_message_id=key,
        current_version=SimpleNamespace(
            text=text, availability='present',
            message_time_value=f'{year}-11-13T12:00',
            message_time_precision='minute', message_time_zone='+03:00',
        ),
    )


def test_suggestions_only_reuse_the_same_route_and_full_date():
    messages = (
        record('one', '1311MOIVGD1', 2026),
        record('duplicate', '1311MOIVGD1', 2026),
        record('two', '1311MOIVGD2', 2026),
        record('last-year', '1311MOIVGD3', 2025),
        record('reverse-route', '1311VGDMOI4', 2026),
    )
    snapshot = SimpleNamespace(messages=messages, terminal_codes={'MOI', 'VGD'})
    session = SimpleNamespace(saved_snapshot=lambda: snapshot, ui_offset='+03:00')

    def suggestions(text):
        entry = SimpleNamespace(record=record('target', text, 2026), fragments=(text,))
        return CorrectionSession.number_suggestions(session, entry)

    found, incomplete = suggestions('1311 Moivgd')
    assert [number for number, _ in found] == ['1311MOIVGD1', '1311MOIVGD2']
    assert incomplete == ()
    formatted, incomplete = suggestions('1311 moivgd9')
    assert [number for number, _ in formatted] == ['1311MOIVGD9']
    assert suggestions('1211 Moivgd') == ((), ('1211MOIVGD',))


def test_qt_suggestion_reason_changes_only_while_automatic():
    from PySide6.QtTest import QTest
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QComboBox, QLineEdit, QPushButton
    from max_logistics_collector.correction_dialog import make_dialog

    app = QApplication.instance() or QApplication([])
    version = SimpleNamespace(text='1311 moivgd1')
    message = SimpleNamespace(current_version=version, effective_author_name=None)
    entry = SimpleNamespace(record=message, link='https://example.invalid/', message_date='2026-11-13',
                            message_time='12:00')
    suggestions = (('1311MOIVGD1', 'Исправлено оформление'),
                   ('1311MOIVGD2', 'Найден в сохранённых сообщениях'),
                   ('1311MOIVGD4', 'Номер из сообщения'))
    writes = []
    def apply(entry, value, reason, operation_key):
        writes.append((value, reason))
        return None, None

    controller = SimpleNamespace(number_suggestions=lambda entry: (suggestions, ()), apply=apply)
    dialog = make_dialog(None, entry, controller, lambda projection: None)
    dialog.show()
    app.processEvents()
    combo = dialog.findChild(QComboBox, 'flightNumber')
    reason = dialog.findChild(QLineEdit, 'decisionReason')
    combo.setCurrentIndex(0)
    assert combo.currentText() == '1311MOIVGD1'
    assert reason.text() == 'Исправлено оформление номера рейса'
    combo.setCurrentIndex(1)
    assert reason.text() == 'Номер найден в сохранённых сообщениях за ту же дату рейса и по тому же маршруту'
    combo.setCurrentIndex(2)
    assert reason.text() == 'Номер рейса указан в исходном сообщении'
    QTest.keyClicks(combo.lineEdit(), '3')
    assert reason.text() == '' and not writes
    combo.setCurrentIndex(0)
    reason.selectAll()
    QTest.keyClicks(reason, 'Manual review')
    combo.setCurrentIndex(1)
    assert combo.currentText() == '1311MOIVGD2'
    assert reason.text() == 'Manual review'
    QTest.keyClick(reason, Qt.Key.Key_Return)
    assert not writes
    dialog.findChild(QPushButton, 'confirmDecision').click()
    assert writes == [('1311MOIVGD2', 'Manual review')]

"""Real keyboard/mouse input: editable combo completion must not rewrite spelling."""
import pytest
pytest.importorskip('PySide6')
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QDesktopServices
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QComboBox, QLineEdit, QPushButton, QLabel
from max_logistics_collector.flight_corrections import CorrectionSession
from max_logistics_collector.offline_desktop import make_window
from tests.test_flight_corrections import editable, entry
from tests.test_offline_desktop import app
from tests.test_correction_dialog import select


@pytest.fixture
def typed_window(app, editable, monkeypatch):
    # Never invoke the browser/MAX even if a keyboard focus assertion fails.
    opened = []
    def forbidden(url):
        opened.append(url.toString())
        return False
    monkeypatch.setattr(QDesktopServices, 'openUrl', forbidden)
    session = CorrectionSession(editable)
    window = make_window(session.projection(), session)
    window.show(); window.activateWindow()
    assert QTest.qWaitForWindowExposed(window, 5000)
    app.processEvents(); QTest.qWait(30)
    yield window, session
    window.close(); session.close(); app.processEvents()
    assert not opened, 'External links must not be opened by correction input'


def type_text(widget, value):
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton)
    QTest.keyClick(widget, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClicks(widget, value, delay=5)


def tab_to(button):
    for _ in range(5):
        if QApplication.focusWidget() is button:
            return
        QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Tab)
    assert QApplication.focusWidget() is button


def modal_click(button, action):
    failures = []; completed = []
    def answer():
        dialog = QApplication.activeModalWidget()
        try:
            assert isinstance(dialog, QDialog)
            action(dialog)
            completed.append(True)
        except BaseException as error:
            failures.append(error)
        finally:
            if dialog is not None and dialog.isVisible():
                dialog.reject()
    QTimer.singleShot(70, answer)
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    assert not failures, failures
    assert completed == [True]


@pytest.mark.parametrize('submit', ['mouse', 'direct_mouse', 'tab_space', 'tab_return', 'editor_return'])
def test_typed_case_only_apply_reopen_undo(typed_window, app, editable, monkeypatch, submit):
    window, session = typed_window
    original = select(window, 'LOWER')
    calls = []; real_apply = session.apply
    def observed(row, number, reason, operation_key):
        calls.append((row.key, number, reason))
        return real_apply(row, number, reason, operation_key)
    monkeypatch.setattr(session, 'apply', observed)
    def apply(dialog):
        combo = dialog.findChild(QComboBox, 'flightNumber')
        editor = combo.lineEdit()
        reason = dialog.findChild(QLineEdit, 'decisionReason')
        button = dialog.findChild(QPushButton, 'confirmDecision')
        if submit in ('direct_mouse', 'editor_return'):
            type_text(reason, 'Case correction')
        type_text(editor, '0311ROVMOI1')
        assert editor.text() == '0311ROVMOI1'
        if submit == 'editor_return':
            QTest.keyClick(editor, Qt.Key.Key_Return)
            QTest.keyClick(reason, Qt.Key.Key_Return)
            assert calls == [] and dialog.isVisible()
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        elif submit.startswith('tab_'):
            QTest.keyClick(editor, Qt.Key.Key_Tab)
            assert QApplication.focusWidget() is reason
            QTest.keyClicks(reason, 'Case correction')
            tab_to(button)
            QTest.keyClick(button, Qt.Key.Key_Space if submit == 'tab_space' else Qt.Key.Key_Return)
        else:
            if submit == 'mouse':
                type_text(reason, 'Case correction')
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        assert calls == [(original.key, '0311ROVMOI1', 'Case correction')]
        assert editor.text() == '0311ROVMOI1'
        assert not dialog.isVisible(), dialog.findChild(QLabel, 'decisionError').text()
    modal_click(window.correct_button, apply)
    assert window.tables[1].rowCount() == 0
    assert window.tabs.tabText(0) == 'Принятые (6)'
    accepted = select(window, 'LOWER', 0)
    assert accepted.number_text == '0311ROVMOI1'
    assert accepted.record.current_version == original.record.current_version
    assert len(accepted.history) == 1
    window.close(); session.close()
    with CorrectionSession(editable) as reopened:
        accepted = entry(reopened, 'LOWER', True)
        assert accepted.number_text == '0311ROVMOI1' and len(accepted.history) == 1
        other = make_window(reopened.projection(), reopened); other.show(); other.activateWindow()
        assert QTest.qWaitForWindowExposed(other, 5000)
        select(other, 'LOWER', 0)
        def undo(dialog):
            reason = dialog.findChild(QLineEdit, 'decisionReason')
            type_text(reason, 'Undo for verification')
            QTest.mouseClick(dialog.findChild(QPushButton, 'confirmDecision'), Qt.MouseButton.LeftButton)
            assert not dialog.isVisible()
        modal_click(other.undo_button, undo)
        restored = select(other, 'LOWER', 1)
        assert restored.correction is None and restored.fragments == original.fragments
        assert restored.reasons == original.reasons and len(restored.history) == 2
        other.close()
    with CorrectionSession(editable) as reopened:
        assert entry(reopened, 'LOWER').correction is None


@pytest.mark.parametrize('invalid', ['0311ROVMOI', '0311ROVmoi1', '0311ROVMOI1/'])
def test_typed_invalid_input_and_reason_survive_error_then_retry(typed_window, app, monkeypatch, invalid):
    window, session = typed_window; original = select(window, 'LOWER')
    calls = []; real_apply = session.apply
    def observed(row, number, reason, operation_key):
        calls.append(number)
        return real_apply(row, number, reason, operation_key)
    monkeypatch.setattr(session, 'apply', observed)
    def check(dialog):
        combo = dialog.findChild(QComboBox, 'flightNumber'); editor = combo.lineEdit()
        reason = dialog.findChild(QLineEdit, 'decisionReason')
        button = dialog.findChild(QPushButton, 'confirmDecision')
        type_text(editor, invalid)
        QTest.keyClick(editor, Qt.Key.Key_Tab)
        assert QApplication.focusWidget() is reason
        QTest.keyClicks(reason, 'Keep this reason')
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        assert calls == [invalid]
        assert dialog.isVisible() and 'формата' in dialog.findChild(QLabel, 'decisionError').text()
        assert editor.text() == invalid and reason.text() == 'Keep this reason'
        assert not session.store.flight_decision_snapshot()['history']
        type_text(editor, '0311ROVMOI1')
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        assert not dialog.isVisible() and calls == [invalid, '0311ROVMOI1']
    modal_click(window.correct_button, check)
    assert len(entry(session, 'LOWER', True).history) == 1


def test_keyboard_candidate_choice_and_partial_input_not_completed(typed_window, app, monkeypatch):
    window, session = typed_window; original = select(window, 'MULTI')
    calls = []; real_apply = session.apply
    def observed(row, number, reason, operation_key):
        calls.append(number)
        return real_apply(row, number, reason, operation_key)
    monkeypatch.setattr(session, 'apply', observed)
    def check(dialog):
        combo = dialog.findChild(QComboBox, 'flightNumber'); editor = combo.lineEdit()
        reason = dialog.findChild(QLineEdit, 'decisionReason')
        button = dialog.findChild(QPushButton, 'confirmDecision')
        assert combo.currentText() == ''
        # A prefix of an existing strict candidate must not acquire its suffix.
        type_text(editor, '0711GOJMOI')
        QTest.keyClick(editor, Qt.Key.Key_Return)
        assert dialog.isVisible() and calls == []
        type_text(reason, 'Select one flight')
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        assert calls == ['0711GOJMOI'] and dialog.isVisible()
        assert editor.text() == '0711GOJMOI'
        assert [combo.itemData(i) for i in range(combo.count())] == list(original.fragments)
        # Choose the second source candidate with native combo navigation.
        QTest.mouseClick(editor, Qt.MouseButton.LeftButton)
        QTest.keyClick(combo, Qt.Key.Key_Down)
        QTest.keyClick(combo, Qt.Key.Key_Down)
        assert editor.text() == '0711GOJMOI2'
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        assert not dialog.isVisible() and calls[-1] == '0711GOJMOI2'
    modal_click(window.correct_button, check)
    assert entry(session, 'MULTI', True).number_text == '0711GOJMOI2'

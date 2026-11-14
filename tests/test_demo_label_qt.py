"""The marked window is the real desktop entry point, without DB or browser."""
from PySide6.QtCore import QTimer
from PySide6.QtGui import QDesktopServices
from max_logistics_collector import offline_desktop
from tests.test_offline_desktop import app
from tests.test_offline_excel import state


def test_main_displays_explicit_demo_identity(app,monkeypatch):
    snapshot=state();seen=[]
    monkeypatch.setattr(offline_desktop,'read_saved',lambda _:snapshot)
    monkeypatch.setattr(QDesktopServices,'openUrl',lambda *_: (_ for _ in ()).throw(AssertionError('No MAX')))
    def finish():
        windows=[w for w in app.topLevelWidgets() if w.objectName()=='offlineFlights' and w.isVisible()]
        seen.extend(w.windowTitle() for w in windows)
        for w in windows:w.close()
        app.quit()
    QTimer.singleShot(150,finish)
    assert offline_desktop.main(['--workspace','unused-synthetic','--demo-label','Демо PR #110 - TEST'])==0
    assert seen==['MAX · Сохранённые сообщения с рейсом - Демо PR #110 - TEST']

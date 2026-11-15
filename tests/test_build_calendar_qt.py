"""Only the corrected artifact build label; no business data or URL activity."""
import json
from pathlib import Path
import runpy
import sys
import pytest
pytest.importorskip('PySide6')
from PySide6.QtWidgets import QWidget,QLabel,QApplication
from PySide6.QtTest import QTest
from tests.test_offline_desktop import app
from max_logistics_collector import app_identity
from max_logistics_collector.about_dialog import make_about_dialog


@pytest.mark.skipif(sys.platform!='win32',reason='Native Windows Qt build label')
def test_about_displays_artifact_calendar_build_without_technical_sha(app,monkeypatch,tmp_path):
    root=Path(__file__).resolve().parents[1]
    builder=runpy.run_path(str(root/'tools/prepare_app_artifact.py'))
    import build_registry
    registry=tmp_path/'registry.sqlite3';build_registry.initialize_registry(registry)
    value=builder['build_identity'](root,registry=registry)
    original=app_identity.resource_bytes
    monkeypatch.setattr(app_identity,'resource_bytes',lambda name:json.dumps(value).encode() if name==app_identity.BUILD_RESOURCE else original(name))
    parent=QWidget();parent.show()
    dialog=make_about_dialog(parent);dialog.show()
    try:
        assert QTest.qWaitForWindowExposed(dialog,5000)
        QApplication.processEvents()
        assert QApplication.platformName()=='windows'
        assert dialog.findChild(QLabel,'aboutVersion').text()=='Версия: '+value['version']
        label=dialog.findChild(QLabel,'aboutBuild')
        assert label.text()=='Сборка: '+value['build']
        assert label.height()>=label.heightForWidth(label.width())
        text=' '.join(c.text() for c in dialog.findChildren(QLabel))
        assert value['source_commit'][:12] not in text and '-g' not in label.text()
    finally:
        dialog.reject();parent.close()

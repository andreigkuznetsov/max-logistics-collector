"""Actual shared-header/footer geometry at native Qt scale; no data or MAX."""
import json,os
from pathlib import Path
from PySide6.QtWidgets import QWidget,QVBoxLayout,QPushButton
from PySide6.QtTest import QTest
from tests.test_offline_desktop import app
from max_logistics_collector.about_dialog import make_about_dialog
from max_logistics_collector.application_ui import header_actions,configure_application
from max_logistics_collector.desktop_style import CONTROL_STYLE,ACTION_SPACING


def test_about_action_gaps_match_main_header_and_close_stays_right(app,tmp_path):
    configure_application()
    parent=QWidget();parent.setStyleSheet(CONTROL_STYLE);parent.resize(1000,220)
    layout=QVBoxLayout(parent)
    buttons=[QPushButton(t) for t in ('Обновить сообщения','Справочник терминалов','Выгрузить Excel','О программе')]
    header=header_actions(buttons);layout.addWidget(header);parent.show()
    d=make_about_dialog(parent,open_backups=lambda d:False,open_support=lambda d:None,open_login=lambda d:None,can_login=lambda:True)
    d.show();assert QTest.qWaitForWindowExposed(d,5000);QTest.qWait(80)
    names=('openBackups','exportSupportDiagnostics','loginMax')
    actions=[d.findChild(QPushButton,n) for n in names]
    close=d.findChild(QPushButton,'closeAbout')
    gap=lambda a,b:b.geometry().left()-a.geometry().right()-1
    expected=gap(buttons[0],buttons[1])
    assert expected==ACTION_SPACING
    for width in (740,900):
        d.resize(width,d.height());QTest.qWait(60)
        assert [gap(a,b) for a,b in zip(actions,actions[1:])]==[expected,expected]
        assert len({b.geometry().top() for b in actions+[close]})==1
        assert close.geometry().right()==d.width()-d.layout().contentsMargins().right()-1
        assert gap(actions[-1],close)>=expected
        assert all(b.width()>=b.sizeHint().width() for b in actions+[close])
    d.resize(740,d.height());QTest.qWait(60)
    out=Path(os.environ.get('MLC_SPACING_OUTPUT',str(tmp_path)));out.mkdir(parents=True,exist_ok=True)
    scale=os.environ.get('QT_SCALE_FACTOR','1')
    assert abs(d.devicePixelRatioF()-float(scale))<.01
    assert d.grab().save(str(out/('about-'+scale+'.png')))
    (out/('geometry-'+scale+'.json')).write_text(json.dumps(dict(scale=scale,dpr=d.devicePixelRatioF(),header_gap=expected,footer_gaps=[gap(a,b) for a,b in zip(actions,actions[1:])],close_right=close.geometry().right(),window_width=d.width()),indent=2),encoding='utf8')
    d.close();parent.close();app.processEvents()

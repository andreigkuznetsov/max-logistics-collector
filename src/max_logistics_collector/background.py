"""Windows background host. No scheduling, coverage or browser implementation here."""
import argparse
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import os
import subprocess
import sys

from .refresh_state import ZONE, selected_period


def launch_period(now):
    today = now.astimezone(ZONE).date()
    return selected_period(today - timedelta(days=9), today, now)


def instance_name(workspace):
    canonical = os.path.normcase(str(Path(workspace).resolve(strict=True)))
    return 'MAXLogistics-' + sha256(canonical.encode('utf8')).hexdigest()


def status_text(value):
    state = value.get('state', 'unknown')
    return {
        'running': 'Идёт сбор сообщений',
        'success': 'Последняя попытка: окно сообщений проверено',
        'incomplete': 'Последняя попытка: неполный сбор. Требуется участие',
        'cancelled': 'Последняя попытка отменена. Требуется участие',
        'error': 'Последняя попытка: ошибка. Требуется участие',
        'interrupted': 'Предыдущий процесс завершился во время сбора. Требуется участие',
        'unknown': 'Результат последней попытки неизвестен. Требуется участие',
        'never': 'Сбор ещё не запускался',
    }.get(state, 'Результат неизвестен. Требуется участие')


class AttemptState:
    """Small journal independent of DB availability. It never asserts coverage."""
    def __init__(self, workspace):
        self.path = Path(workspace) / 'autocollect-state.json'
        self.value = {'state': 'never'}
        if self.path.is_symlink() or self.path.is_junction():
            raise ValueError('status_link_refused')
        if self.path.exists():
            try:
                if self.path.stat().st_size > 4096:raise ValueError('invalid_attempt')
                value = json.loads(self.path.read_text(encoding='utf8'))
                if (not isinstance(value, dict) or set(value) - {'state', 'at', 'start', 'end'}
                        or not {'state', 'at'} <= set(value)
                        or value['state'] not in ('running', 'success', 'incomplete', 'cancelled', 'error')):
                    raise ValueError('invalid_attempt')
                def instant(raw):
                    if not isinstance(raw, str):raise ValueError('invalid_instant')
                    parsed = datetime.fromisoformat(raw)
                    if parsed.tzinfo is None:raise ValueError('invalid_instant')
                    return parsed
                instant(value['at'])
                if ('start' in value) != ('end' in value):raise ValueError('invalid_bounds')
                if 'start' in value and instant(value['start']) >= instant(value['end']):raise ValueError('invalid_bounds')
                if value['state'] != 'error' and 'start' not in value:raise ValueError('missing_bounds')
                self.value = value
                if value['state'] == 'running':self.value = {**value, 'state': 'interrupted'}
            except (ValueError, OSError):self.value = {'state': 'unknown'}

    def save(self, state, period=None):
        from uuid import uuid4
        value = {'state': state, 'at': datetime.now(UTC).isoformat()}
        if period is not None:
            value.update(start=period.requested_from.isoformat(), end=period.requested_to.isoformat())
        self.value = value
        temporary = self.path.with_name('.autocollect-' + str(uuid4()) + '.tmp')
        # Exclusive create; leftovers are never read as evidence, never auto-deleted.
        with temporary.open('x', encoding='utf8') as stream:
            json.dump(value, stream);stream.flush();os.fsync(stream.fileno())
        if self.path.is_symlink() or self.path.is_junction():raise ValueError('status_link_refused')
        os.replace(temporary, self.path)


def startup_command(workspace, pythonw=None):
    executable = Path(pythonw or Path(sys.executable).with_name('pythonw.exe')).resolve(strict=True)
    workspace = Path(workspace).resolve(strict=True)
    # Absolute script bootstraps this installed runtime, with no cwd/PYTHONPATH dependency.
    entry = Path(__file__).with_name('background_entry.py').resolve(strict=True)
    return subprocess.list2cmdline([str(executable), '-I', '-B', str(entry),
                                   '--workspace', str(workspace), '--autostart'])


def set_startup(workspace, enabled, *, registry=None):
    import winreg
    registry = registry or winreg
    name = instance_name(workspace)
    key_path = r'Software\Microsoft\Windows\CurrentVersion\Run'
    with registry.CreateKeyEx(registry.HKEY_CURRENT_USER, key_path, 0, registry.KEY_SET_VALUE) as key:
        if enabled:registry.SetValueEx(key, name, 0, registry.REG_SZ, startup_command(workspace))
        else:
            try:registry.DeleteValue(key, name)
            except FileNotFoundError:pass


def acquire_instance(workspace, show):
    """QLockFile owns stale socket removal; second process never opens the DB."""
    from PySide6.QtCore import QLockFile
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    name = instance_name(workspace)
    lock = QLockFile(str(Path(workspace) / 'background-instance.lock'))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        socket = QLocalSocket();socket.connectToServer(name)
        if not socket.waitForConnected(3000):raise RuntimeError('background_owner_unavailable')
        socket.write(b'show' if show else b'noop');socket.waitForBytesWritten(3000)
        socket.disconnectFromServer()
        return None
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    QLocalServer.removeServer(name)
    if not server.listen(name):
        lock.unlock();raise RuntimeError('background_server_unavailable')
    return lock, server


def make_host(workspace, *, source=None):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QWidget, QSystemTrayIcon, QMenu, QMessageBox, QLabel, QVBoxLayout, QPushButton
    from .application_ui import application_icon
    from .message_refresh import execute
    from .refresh_dialog import start_job
    from .refresh_sources import load_source

    class Host(QWidget):
        def __init__(self):
            super().__init__()
            self.workspace = Path(workspace)
            self.journal = AttemptState(workspace)
            self.window = None;self.busy = False;self.quitting = False;self.period = None
            self.auto_requested = False;self.journal_failed = False
            self.busy_collection = False;self.maintenance_notice = ''
            self.setWindowTitle('MAX Logistics Collector · Фоновый сбор')
            layout = QVBoxLayout(self);self.label = QLabel();self.label.setWordWrap(True);layout.addWidget(self.label)
            open_button = QPushButton('Открыть приложение');layout.addWidget(open_button);open_button.clicked.connect(self.open_window)
            self.tray = QSystemTrayIcon(application_icon(), self)
            menu = QMenu(self);self.status_action = menu.addAction('');self.status_action.setEnabled(False)
            menu.addAction('Показать состояние', self.show_status)
            menu.addAction('Открыть приложение', self.open_window)
            menu.addAction('Отменить сбор', self.cancel)
            menu.addAction('Выйти', self.quit_requested)
            self.tray.setContextMenu(menu)
            self.tray.activated.connect(lambda reason:self.show_status() if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
            self.tray.show();self.render()

        def render(self):
            text = status_text(self.journal.value)
            detail = 'Идёт сбор' if self.busy and self.busy_collection else 'Идёт обслуживание' if self.busy else 'Сбор сейчас не идёт'
            text += '\n' + detail
            def local(raw):return datetime.fromisoformat(raw).astimezone(ZONE).strftime('%d.%m.%Y %H:%M:%S')
            if self.journal.value.get('at'):text += '\nПоследняя попытка (Москва): ' + local(self.journal.value['at'])
            if self.journal.value.get('start'):
                text += '\nПериод сообщений (Москва): ' + local(self.journal.value['start']) + ' — ' + local(self.journal.value['end'])
            if self.maintenance_notice:text += '\n' + self.maintenance_notice
            if self.journal_failed:text += '\nНе удалось сохранить состояние попытки. Требуется участие.'
            text += '\nАвтосбор проверяет только последние 10 дней Москвы. Более ранние непроверенные дни не считаются собранными. Покрытие и диагностика — в «Обновить сообщения». Excel создаётся вручную.'
            self.label.setText(text);self.status_action.setText(status_text(self.journal.value))
            self.tray.setToolTip(status_text(self.journal.value))

        def save(self, state):
            try:self.journal.save(state, self.period)
            except Exception:self.journal_failed = True
            self.render()

        def started(self, *, collection=True, period=None):
            self.busy = True;self.busy_collection = collection;self.maintenance_notice = ''
            if collection:
                self.period = period
                self.save('running')
            else:self.render()

        def finished(self, result, *, safe=True, collection=True):
            self.busy = False
            if collection:
                if result.requested is not None:self.period = result.requested
                self.save(result.status if safe and result.status in ('success', 'incomplete', 'cancelled') else 'error')
            else:
                self.maintenance_notice = ('Обслуживание завершено. Покрытие сообщений не повышалось.'
                    if safe and result.status == 'success' else 'Обслуживание не завершено. Требуется участие.')
                self.render()
            if self.quitting:self.shutdown()

        def auto_start(self, now):
            if self.auto_requested:return
            self.auto_requested = True
            self.period = launch_period(now)
            if self.busy:return
            self.started(period=self.period)
            # A visible/manual window cannot coexist with an automatic writer.
            if self.window is not None:
                from .message_refresh import RefreshResult
                self.finished(RefreshResult('error', self.period));return
            host = self
            class Sink(QWidget):
                def begin(self, cancel):self.cancel_event = cancel
                def progress(self, value):pass
            sink = Sink(self)
            def operation(cancel, progress):
                selected = source if source is not None else load_source(workspace)
                return execute(workspace, selected, self.period, mode='selected', cancel=cancel, progress=progress)
            def complete(result):
                host.finished(result);sink.deleteLater()
            start_job(self, operation, complete, dialog=sink, show=False)

        def show_status(self):
            self.render();self.show();self.raise_();self.activateWindow()

        def open_window(self):
            if self.busy and self.window is None:self.show_status();return
            if self.window is None:
                controller = None
                try:
                    from .flight_corrections import CorrectionSession
                    from .offline_desktop import make_window
                    controller = CorrectionSession(workspace, ui_offset='+03:00')
                    selected = source if source is not None else load_source(workspace)
                    self.window = make_window(controller.projection(), controller, refresh_source=selected,
                                              export_directory=workspace, ui_offset='+03:00')
                    self.window.background_host = self
                    self.controller = controller
                except Exception:
                    if controller is not None:controller.close()
                    QMessageBox.warning(self, 'Требуется участие', 'Не удалось открыть рабочую копию или источник. Проверьте доступ, блокировку БД и настройку MAX. Сбор не запущен.');return
            self.window.show();self.window.raise_();self.window.activateWindow()

        def cancel(self):
            owner = self.window if self.window is not None and self.window.refresh_busy else self
            if self.busy and hasattr(owner, '_refresh_job'):owner._refresh_job[3].set()

        def quit_requested(self):
            self.quitting = True
            if self.busy:self.cancel();self.show_status()
            else:self.shutdown()

        def shutdown(self):
            from PySide6.QtWidgets import QApplication
            if self.window is not None:
                self.window.close()
                self.controller.close()
            self.tray.hide();QApplication.instance().quit()

        def closeEvent(self, event):
            self.hide();event.ignore()
    return Host()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--workspace', required=True)
    parser.add_argument('--autostart', action='store_true')
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--enable-startup', action='store_true')
    action.add_argument('--disable-startup', action='store_true')
    args = parser.parse_args(argv)
    launch_at = datetime.now(UTC)
    from .desktop_workspace import outside
    workspace = outside(Path(args.workspace).resolve(strict=True))
    from .private_files import check_private
    check_private(workspace)
    if args.enable_startup or args.disable_startup:
        set_startup(workspace, args.enable_startup);return 0
    from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QMessageBox
    from PySide6.QtCore import QTimer
    from .application_ui import configure_application
    app = QApplication.instance() or QApplication(sys.argv[:1]);configure_application()
    instance = acquire_instance(workspace, show=not args.autostart)
    if instance is None:return 0
    lock, server = instance
    app.setQuitOnLastWindowClosed(False)
    host = make_host(workspace)
    def accept():
        while server.hasPendingConnections():
            socket = server.nextPendingConnection()
            def read(socket=socket):
                if bytes(socket.readAll()) == b'show':host.open_window()
                socket.disconnectFromServer()
            socket.readyRead.connect(read)
            socket.disconnected.connect(socket.deleteLater)
            if socket.bytesAvailable():read()
    server.newConnection.connect(accept)
    if args.autostart:QTimer.singleShot(0, lambda:host.auto_start(launch_at))
    else:QTimer.singleShot(0, host.open_window)
    if not QSystemTrayIcon.isSystemTrayAvailable():host.show_status()
    try:return app.exec()
    finally:server.close();lock.unlock()


if __name__ == '__main__':
    raise SystemExit(main())

"""Read-only, offline Qt help. Resources and links stay inside the issued package."""
from pathlib import Path, PurePosixPath
import json

from .desktop_style import CONTROL_STYLE


class HelpContentError(ValueError):
    """A local help component is missing, invalid or outside the package."""


def help_root():
    return Path(__file__).resolve().parent / 'data' / 'help'


def local_resource(root, name):
    """Resolve relative authored names, rejecting traversal, schemes and symlinks."""
    root = Path(root).resolve(strict=True)
    relative = PurePosixPath(name)
    if (not name or relative.is_absolute() or any(p in ('', '.', '..') for p in name.split('/'))
            or any(c in name for c in ('\\', ':', '\x00'))):
        raise HelpContentError('Недопустимый адрес материала помощи')
    candidate = root.joinpath(*relative.parts)
    for part in (candidate, *candidate.parents):
        if part == root:
            break
        if part.is_symlink() or part.is_junction():
            raise HelpContentError('Материал помощи не должен быть ссылкой')
    try:
        path = candidate.resolve(strict=True)
    except OSError as error:
        raise HelpContentError('Файл помощи отсутствует') from error
    if not path.is_relative_to(root) or not path.is_file():
        raise HelpContentError('Недопустимый адрес материала помощи')
    return path


def read_help(root):
    try:
        index = local_resource(root, 'toc.json')
        guide = local_resource(root, 'guide.html')
        if index.stat().st_size > 128_000 or guide.stat().st_size > 4_000_000:
            raise HelpContentError('Материалы помощи превышают допустимый размер')
        toc = json.loads(index.read_text(encoding='utf8'))
        text = guide.read_text(encoding='utf8')
        if (not isinstance(toc, dict) or toc.get('format') != 1 or not isinstance(toc.get('sections'), list)
                or len(toc['sections']) != 13 or '<html' not in text.lower()):
            raise HelpContentError('Материалы помощи повреждены')
        seen = set()
        for section in toc['sections']:
            if not isinstance(section, dict) or not isinstance(section.get('children', []), list):
                raise HelpContentError('Оглавление помощи повреждено')
            for item in (section, *section.get('children', [])):
                if not isinstance(item, dict):
                    raise HelpContentError('Оглавление помощи повреждено')
                anchor, title = item['id'], item['title']
                if (not isinstance(anchor, str) or not anchor or not anchor.isascii()
                        or not all(c.isalnum() or c == '-' for c in anchor)
                        or anchor in seen or not isinstance(title, str) or not title.strip()
                        or f'id="{anchor}"' not in text):
                    raise HelpContentError('Оглавление помощи повреждено')
                seen.add(anchor)
        return toc['sections'], text
    except (OSError, UnicodeError, ValueError, KeyError, TypeError) as error:
        if isinstance(error, HelpContentError):
            raise
        raise HelpContentError('Не удалось прочитать локальную помощь') from error


def make_help_dialog(parent=None, *, root=None):
    from PySide6.QtCore import Qt, QUrl, QTimer, QSize
    from PySide6.QtGui import (QImageReader, QTextDocument, QTextCursor, QPixmap,
                              QShortcut, QKeySequence)
    from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLineEdit,
        QPushButton, QLabel, QSplitter, QTreeWidget, QTreeWidgetItem, QTextBrowser,
        QScrollArea)

    root = Path(root) if root is not None else help_root()
    sections, html = read_help(root)
    root = root.resolve(strict=True)

    def url_path(url):
        if url.hasQuery() or url.host() or url.userInfo():
            raise HelpContentError('Внешние адреса не открываются в помощи')
        if url.scheme() not in ('', 'file'):
            raise HelpContentError('Внешние адреса не открываются в помощи')
        if url.isLocalFile():
            path = Path(url.toLocalFile())
            try:
                name = path.relative_to(root).as_posix()
            except ValueError as error:
                raise HelpContentError('Адрес за пределами помощи') from error
        else:
            name = url.path()
        return local_resource(root, name)

    def image_reader(path):
        if path.suffix.lower() != '.png' or path.stat().st_size > 32_000_000:
            raise HelpContentError('Изображение помощи недоступно')
        reader = QImageReader(str(path), b'PNG')
        size = reader.size()
        if not size.isValid() or size.width() * size.height() > 24_000_000:
            raise HelpContentError('Изображение помощи повреждено')
        return reader

    class Browser(QTextBrowser):
        fitting = False
        def loadResource(self, kind, url):
            try:
                if kind != QTextDocument.ResourceType.ImageResource:
                    return None
                image = image_reader(url_path(url)).read()
                return image if not image.isNull() else None
            except (HelpContentError, OSError):
                return None

        def resizeEvent(self, event):
            super().resizeEvent(event)
            self.fit_images()

        def fit_images(self):
            if self.fitting:
                return
            self.fitting = True
            try:
                block = self.document().begin()
                while block.isValid():
                    iterator = block.begin()
                    while not iterator.atEnd():
                        fragment = iterator.fragment()
                        if fragment.isValid() and fragment.charFormat().isImageFormat():
                            fmt = fragment.charFormat().toImageFormat()
                            try:
                                size = image_reader(url_path(QUrl(fmt.name()))).size()
                                width = max(100, min(760, self.viewport().width()-32, size.width()))
                                height = width * size.height() / size.width()
                                if abs(fmt.width()-width) > 1:
                                    fmt.setWidth(width); fmt.setHeight(height)
                                    cursor = QTextCursor(self.document())
                                    cursor.setPosition(fragment.position())
                                    cursor.movePosition(QTextCursor.MoveOperation.NextCharacter,
                                                        QTextCursor.MoveMode.KeepAnchor)
                                    cursor.setCharFormat(fmt)
                            except (HelpContentError, OSError):
                                pass
                        iterator += 1
                    block = block.next()
            finally:
                self.fitting = False

    class ImageDialog(QDialog):
        def __init__(self, owner, path):
            super().__init__(owner)
            self.setObjectName('helpImageViewer')
            self.setWindowTitle('Иллюстрация — используйте кнопки масштаба')
            self.setStyleSheet(CONTROL_STYLE)
            image = image_reader(path).read()
            if image.isNull():
                raise HelpContentError('Изображение помощи повреждено')
            self.original = QPixmap.fromImage(image)
            self.factor = 1.0
            layout = QVBoxLayout(self); buttons = QHBoxLayout(); layout.addLayout(buttons)
            self.percent = QLabel(); self.percent.setObjectName('helpImageScale')
            for title, name, action in (
                ('Уменьшить', 'helpImageZoomOut', lambda: self.zoom(self.factor/1.25)),
                ('Увеличить', 'helpImageZoomIn', lambda: self.zoom(self.factor*1.25)),
                ('По размеру окна', 'helpImageFit', self.fit),
                ('100%', 'helpImageActual', lambda: self.zoom(1.0))):
                button = QPushButton(title); button.setObjectName(name); button.setAutoDefault(False)
                button.clicked.connect(action); buttons.addWidget(button)
            buttons.addWidget(self.percent); buttons.addStretch()
            self.scroll = QScrollArea(); self.scroll.setObjectName('helpImageScroll')
            self.label = QLabel(); self.label.setObjectName('helpFullImage')
            self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.scroll.setWidget(self.label); layout.addWidget(self.scroll, 1)
            close = QPushButton('Закрыть'); close.setAutoDefault(False); close.clicked.connect(self.reject)
            layout.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)
            available = self.screen().availableGeometry()
            self.resize(min(1180, available.width()-40), min(850, available.height()-60))
            QTimer.singleShot(0, self.fit)

        def zoom(self, factor):
            limit = min(4.0, (32_000_000 / (self.original.width()*self.original.height()))**0.5)
            self.factor = max(0.1, min(limit, factor))
            size = self.original.size() * self.factor
            self.label.setPixmap(self.original.scaled(size, Qt.AspectRatioMode.KeepAspectRatio,
                                                      Qt.TransformationMode.SmoothTransformation))
            self.label.resize(size); self.percent.setText(str(round(self.factor*100))+'%')

        def fit(self):
            self.zoom(min(1.0, (self.scroll.viewport().width()-8)/self.original.width(),
                          (self.scroll.viewport().height()-8)/self.original.height()))

    class HelpDialog(QDialog):
        def __init__(self):
            super().__init__(parent)
            self.setObjectName('applicationHelp')
            self.setWindowTitle('Помощь — MAX Logistics Collector')
            self.setStyleSheet(CONTROL_STYLE)
            self.image_dialog = None
            layout = QVBoxLayout(self)
            search_row = QHBoxLayout(); layout.addLayout(search_row)
            search_row.addWidget(QLabel('Поиск по всему руководству:'))
            self.search = QLineEdit(); self.search.setObjectName('helpSearch')
            self.search.setPlaceholderText('Слово или часть фразы'); self.search.setClearButtonEnabled(True)
            search_row.addWidget(self.search, 1)
            for title, name, backward in [('Назад', 'helpFindPrevious', True), ('Далее', 'helpFindNext', False)]:
                button = QPushButton(title); button.setObjectName(name); button.setAutoDefault(False)
                button.clicked.connect(lambda checked=False, backwards=backward: self.find_text(backwards))
                search_row.addWidget(button)
            self.result = QLabel('Локальное руководство. Нажмите на иллюстрацию для увеличения.')
            self.result.setWordWrap(True); self.result.setObjectName('helpSearchStatus'); layout.addWidget(self.result)
            split = QSplitter(); layout.addWidget(split, 1)
            self.toc = QTreeWidget(); self.toc.setObjectName('helpContents')
            self.toc.setHeaderLabel('Оглавление'); self.toc.setMinimumWidth(210)
            self.toc.setWordWrap(True); split.addWidget(self.toc)
            for section in sections:
                item = QTreeWidgetItem([section['title']]); item.setData(0, Qt.ItemDataRole.UserRole, section['id'])
                item.setToolTip(0, section['title']); self.toc.addTopLevelItem(item)
                for child in section.get('children', []):
                    node = QTreeWidgetItem([child['title']]); node.setData(0, Qt.ItemDataRole.UserRole, child['id']); node.setToolTip(0, child['title']); item.addChild(node)
            self.browser = Browser(); self.browser.setObjectName('helpText')
            self.browser.setOpenLinks(False); self.browser.setOpenExternalLinks(False)
            self.browser.document().setBaseUrl(QUrl.fromLocalFile(str(root)+'/'))
            self.browser.setHtml(html); split.addWidget(self.browser)
            split.setStretchFactor(0, 0); split.setStretchFactor(1, 1); split.setSizes([290, 850])
            self.toc.currentItemChanged.connect(self.select_section)
            self.browser.anchorClicked.connect(self.activate_link)
            self.search.textChanged.connect(lambda: self.find_text(False, restart=True))
            self.search.returnPressed.connect(lambda: self.find_text(False))
            shortcut = QShortcut(QKeySequence('Ctrl+F'), self); shortcut.activated.connect(self.search.setFocus)
            close = QPushButton('Закрыть'); close.setAutoDefault(False); close.setObjectName('closeHelp'); close.clicked.connect(self.reject)
            layout.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)
            available = self.screen().availableGeometry()
            self.resize(min(1220, available.width()-40), min(870, available.height()-60))
            QTimer.singleShot(0, self.browser.fit_images)

        def select_section(self, item, previous):
            if item:
                self.browser.scrollToAnchor(item.data(0, Qt.ItemDataRole.UserRole))

        def find_text(self, backward=False, *, restart=False):
            query = self.search.text().strip()
            if not query:
                self.result.setText('Введите слово или часть фразы. Поиск охватывает все разделы.')
                return
            flags = QTextDocument.FindFlag.FindBackward if backward else QTextDocument.FindFlag(0)
            if restart:
                self.browser.moveCursor(QTextCursor.MoveOperation.Start)
            found = self.browser.find(query, flags)
            if not found:
                self.browser.moveCursor(QTextCursor.MoveOperation.End if backward else QTextCursor.MoveOperation.Start)
                found = self.browser.find(query, flags)
            self.result.setText('Найдено. Enter — следующее совпадение.' if found else 'Совпадений не найдено.')

        def activate_link(self, url):
            try:
                if not url.path() and not url.scheme() and url.hasFragment():
                    self.browser.scrollToAnchor(url.fragment()); return
                path = url_path(url)
                if path.name == 'guide.html' and path.parent == root:
                    self.browser.scrollToAnchor(url.fragment()); return
                if path.suffix.lower() != '.png':
                    raise HelpContentError('Этот адрес не является иллюстрацией помощи')
                if self.image_dialog is not None:
                    self.image_dialog.close()
                    self.image_dialog.deleteLater()
                self.image_dialog = ImageDialog(self, path)
                self.image_dialog.show()
            except (HelpContentError, OSError):
                self.result.setText('Материал недоступен. Используйте полный комплект приложения или обратитесь в сопровождение.')

    return HelpDialog()

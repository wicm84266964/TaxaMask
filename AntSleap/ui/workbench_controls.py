"""Navigation and drawing controls shared by the annotation workbenches."""
from pathlib import Path

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractButton, QHBoxLayout, QLabel, QLayout, QSizePolicy, QToolButton, QWidget,
)

from .style import get_theme_config


# Line icons use the same foreground as their associated action, including
# the dark foreground on the gold selection in the classic theme.
_PATHS = {
    "picture": "M3 4H21V20H3Z M3 16L9 10L15 16L18 13L21 16 M16 8A1.5 1.5 0 1 1 13 8A1.5 1.5 0 1 1 16 8",
    "draw": "M4 20L5 15L16 4L20 8L9 19Z M14 6L18 10 M4 20L9 19L5 15",
    "left": "M3 4H21V20H3Z M9 4V20 M6 8V16",
    "right": "M3 4H21V20H3Z M15 4V20 M18 8V16",
    "previous": "M15 5L8 12L15 19",
    "next": "M9 5L16 12L9 19",
    "undo": "M9 4L3 10L9 16 M3 10H14Q21 10 21 19",
    "redo": "M15 4L21 10L15 16 M21 10H10Q3 10 3 19",
    "fit": "M3 9V4H8 M16 4H21V9 M21 15V20H16 M8 20H3V15 M8 9H16V15H8Z",
    "select": "M4 3L20 11L13 13L11 20Z M14 14L20 20",
    "box": "M3 5H21V19H3Z",
    "polygon": "M4 8L13 3L21 10L17 20L5 18Z M4 8H5 M13 3H14 M20 10H21 M16 20H17 M5 18H6",
    "sam_point": "M3 21L15 9L12 6L1 18Z M16 2V6 M14 4H18 M20 9V15 M17 12H23 M7 3V5",
    "sam_box": "M8 4H3V9 M16 4H21V9 M21 15V20H16 M8 20H3V15 M12 7L13.5 10.5L17 12L13.5 13.5L12 17L10.5 13.5L7 12L10.5 10.5Z",
    "shrink": "M3 3L9 9 M4 9H9V4 M21 3L15 9 M20 9H15V4 M3 21L9 15 M4 15H9V20 M21 21L15 15 M20 15H15V20",
    "scale": "M2 16L16 2L22 8L8 22Z M6 12L9 15 M10 8L13 11 M14 4L17 7",
}


def refresh_workbench_icons(root, theme):
    colors = get_theme_config(theme)
    for button in root.findChildren(QAbstractButton):
        name = button.property("deskIcon")
        if not name:
            continue
        icon = QIcon()
        selected = colors["accent"] if name in ("left", "right") else (
            colors["bg_main"] if theme == "classic_dark" else "#ffffff"
        )
        for state, color in ((QIcon.Off, colors["text_soft"]), (QIcon.On, selected)):
            svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="48" height="48">'
                   f'<path fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" '
                   f'stroke-linejoin="round" d="{_PATHS[name]}"/></svg>')
            pixmap = QPixmap()
            pixmap.loadFromData(svg.encode(), "SVG")
            icon.addPixmap(pixmap, QIcon.Normal, state)
        button.setIcon(icon)


def icon_button(name, callback=None):
    button = QToolButton()
    button.setProperty("deskIcon", name)
    button.setObjectName("deskIconButton")
    button.setIconSize(QSize(18, 18))
    button.setFixedSize(32, 32)
    button.setCursor(Qt.PointingHandCursor)
    if callback is not None:
        button.clicked.connect(lambda: callback())
    return button


def describe(button, text):
    button.setAccessibleName(text)
    button.setToolTip(text)


class WorkbenchHeading(QWidget):
    """Keep panel toggles outside the splitter so either side can be restored."""

    def __init__(self, splitter, title):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.title = QLabel(title)
        self.title.setObjectName("deskTitle")
        row.addWidget(self.title)
        row.addSpacing(8)
        self.left = icon_button("left")
        self.right = icon_button("right")
        for button, index, key in ((self.left, 0, "F6"), (self.right, 2, "F7")):
            button.setCheckable(True)
            button.setChecked(True)
            button.toggled.connect(lambda visible, i=index: splitter.widget(i).setVisible(visible))
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(button.click)
            row.addWidget(button)

    def set_language(self, lang):
        describe(self.left, "切换左栏 (F6)" if lang == "zh" else "Toggle left panel (F6)")
        describe(self.right, "切换右栏 (F7)" if lang == "zh" else "Toggle right panel (F7)")


class ImageBar(QWidget):
    """Use the workbench's own navigation and history, including group skipping."""

    def __init__(self, canvas, navigate, undo, redo):
        super().__init__()
        self.setObjectName("deskImageBar")
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 4, 6, 4)
        row.setSpacing(4)
        self.previous = icon_button("previous", lambda: navigate(-1))
        self.next = icon_button("next", lambda: navigate(1))
        self.undo = icon_button("undo", undo)
        self.redo = icon_button("redo", redo)
        self.fit = icon_button("fit", canvas.fit_to_view)
        self.filename = QLabel()
        self.filename.setTextFormat(Qt.PlainText)
        self.filename.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.filename.setObjectName("deskFilename")
        row.addWidget(self.previous)
        row.addWidget(self.next)
        row.addSpacing(4)
        row.addWidget(self.filename, 1)
        row.addWidget(self.undo)
        row.addWidget(self.redo)
        row.addSpacing(6)
        row.addWidget(self.fit)
        canvas.image_loaded.connect(self.set_path)

    def set_language(self, lang):
        zh = lang == "zh"
        describe(self.previous, "上一张" if zh else "Previous image")
        describe(self.next, "下一张" if zh else "Next image")
        describe(self.undo, "撤销" if zh else "Undo")
        describe(self.redo, "重做" if zh else "Redo")
        describe(self.fit, "适应窗口" if zh else "Fit to view")

    def set_path(self, path):
        clean = str(path or "")
        self.filename.setToolTip(Path(clean).name if clean else "")
        self._update_filename()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_filename()

    def _update_filename(self):
        label = self.filename
        label.setText(label.fontMetrics().elidedText(label.toolTip(), Qt.ElideMiddle, label.width() - 8))


class ToolLayout(QLayout):
    """Wrap complete tool labels when the splitter or language changes."""

    def __init__(self, parent):
        super().__init__(parent)
        self._items = []
        self.setContentsMargins(7, 6, 7, 6)
        self.setSpacing(4)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < self.count() else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < self.count() else None

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size.grownBy(self.contentsMargins())

    def sizeHint(self):
        return self.minimumSize()

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._arrange(QRect(0, 0, width, 0), False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._arrange(rect, True)

    def _arrange(self, rect, apply):
        area = rect.marginsRemoved(self.contentsMargins())
        x, y, height = area.x(), area.y(), 0
        for item in self._items:
            if item.isEmpty():
                continue
            size = item.sizeHint()
            if height and x + size.width() > area.right() + 1:
                x, y, height = area.x(), y + height + self.spacing(), 0
            if apply:
                item.setGeometry(QRect(x, y, size.width(), size.height()))
            x += size.width() + self.spacing()
            height = max(height, size.height())
        return y - rect.y() + height + self.contentsMargins().bottom()

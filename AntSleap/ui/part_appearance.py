"""Shared category colors for the 2D structure list and editable masks."""
from zlib import crc32

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTreeWidget

try:
    from AntSleap.core.part_instances import category_of
    from AntSleap.core.ant_part_names import ANT_PART_ENGLISH
except ImportError:
    from core.part_instances import category_of
    from core.ant_part_names import ANT_PART_ENGLISH

# Three-view morphology palette. Custom names get a repeatable color,
# independent of the image, the position in the tree and the review state.
_PALETTE = {
    name: color
    for color, names in (
        ("#26B9A6", ("头部", "head")),
        ("#378AD9", ("胸部（中躯）", "胸部", "中躯", "mesosoma", "thorax")),
        ("#ED8550", ("腹部（腹膨部）", "腹部", "腹膨部", "gaster", "abdomen")),
        ("#F0C42B", ("腹柄节", "petiole")),
        ("#AC75D5", ("后腹柄节", "postpetiole")),
        ("#E25188", ("触角", "antenna", "antennae")),
        ("#1B294B", ("复眼", "眼睛", "eye", "compound eye")),
        ("#8756CD", ("大颚", "大腭", "mandible")),
        ("#87B949", ("足", "leg")),
        ("#31D3E9", ("足跗节", "跗节", "tarsus")),
        ("#FAAC3A", ("触角柄节基部", "触角基部", "scape base", "antenna base", "antenna_base")),
        ("#B84932", ("足基部（基节）", "足基部", "基节", "leg base", "leg_base", "coxa")),
        ("#6870CB", ("前胸背板", "pronotum")),
    )
    for name in names
}


def structure_color(key, overrides=None):
    category = category_of(key)
    if overrides and category in overrides:
        return QColor(overrides[category])
    name = ANT_PART_ENGLISH.get(category, category).casefold()
    if name in _PALETTE:
        return QColor(_PALETTE[name])
    seed = crc32(name.encode("utf-8"))
    return QColor.fromHsv(seed % 360, 150 + (seed >> 10) % 70, 210 + (seed >> 18) % 40)


class _SwatchDelegate(QStyledItemDelegate):
    def swatch_rect(self, tree, index):
        option = QStyleOptionViewItem()
        tree.initViewItemOption(option)
        self.initStyleOption(option, index)
        option.rect = tree.visualRect(index)
        return tree.style().subElementRect(QStyle.SE_ItemViewItemDecoration, option, tree)


class StructureTree(QTreeWidget):
    """Click the decoration without changing the active contour or drawing tool."""
    color_requested = Signal(str)

    def __init__(self):
        super().__init__()
        self.setItemDelegate(_SwatchDelegate(self))
        self._pressed_swatch = None

    def _swatch_at(self, point):
        index = self.indexAt(point)
        if index.isValid() and index.data(Qt.UserRole):
            if self.itemDelegate().swatch_rect(self, index).contains(point):
                return index.data(Qt.UserRole)

    def mousePressEvent(self, event):
        self._pressed_swatch = None
        if event.button() == Qt.LeftButton:
            self._pressed_swatch = self._swatch_at(event.position().toPoint())
            if self._pressed_swatch:
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._pressed_swatch:
            name, self._pressed_swatch = self._pressed_swatch, None
            if self._swatch_at(event.position().toPoint()) == name:
                self.color_requested.emit(name)
            event.accept()
            return
        super().mouseReleaseEvent(event)

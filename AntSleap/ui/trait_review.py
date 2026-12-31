"""Read-only inspector for bilingual trait passages attached to a contour."""
from html import escape
import hashlib
import json

from PySide6.QtCore import QSignalBlocker, QUrl, QPointF, Qt
from PySide6.QtGui import QDesktopServices, QImage, QPainter, QPen, QColor, QTextDocument
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QPushButton, QTextBrowser, QVBoxLayout, QWidget

try:
    from AntSleap.core.part_instances import identity, outline_keys
except ImportError:
    from core.part_instances import identity, outline_keys

from .main_window_i18n import tr
from .main_window_widgets import NoWheelComboBox
from .style import BUTTON_ROLE_COMMIT, BUTTON_ROLE_NEUTRAL, apply_semantic_button_style


_ANT_PARTS = {
    "头部": "Head", "胸部": "Mesosoma", "腹部": "Gaster", "腹柄节": "Petiole",
    "后腹柄节": "Postpetiole", "触角": "Antenna", "复眼": "Compound eye",
    "大颚": "Mandible", "足": "Leg", "足跗节": "Tarsus", "触角基部": "Scape base",
    "足基部": "Coxa", "前胸背板": "Pronotum",
}
_HEADERS = {
    "物种参考": "Species reference", "头正面": "Full-face", "侧面": "Profile",
    "背面": "Dorsal", "须先核工蚁亚型": "Check worker subtype", "须先核足位": "Check leg position",
    "仅昆士兰材料": "Queensland material only",
}


def _legacy_passages(text):
    """Only the tagged v1 import uses fixed header, original and translation lines."""
    body, sep, outline = text.partition("\n图中轮廓 · 待核\n")
    lines = body.splitlines()[1:]
    if not sep or not lines:
        return None
    if len(lines) == 1 and lines[0].startswith("AntWiki · "):
        return [], outline
    if len(lines) % 3:
        return None
    passages = []
    for i in range(0, len(lines), 3):
        title, original, zh = lines[i:i+3]
        if not title.startswith(("AntWiki Description · ", "AntWiki Identification · ")):
            return None
        passages.append({"title": title, "original": original, "zh": zh})
    return passages, outline


def review_html(text, meta, lang, chinese, *, both=False, sections=None, expanded=(), edited=False, translations=None):
    """Return presentation only. Never parse ordinary user notes as paired lines."""
    def paragraph(value):
        return "<p>" + escape(str(value)).replace("\n", "<br>") + "</p>"

    def heading(value):
        return "<p><b>" + escape(value) + "</b></p>"

    sections = sections or {}
    translations = translations or {}
    def section_label(name):
        return {"Description": "形态描述", "Identification": "鉴别特征"}.get(name, name) if lang == "zh" else name

    def translated_section(section, start=None, end=None):
        rows = translations.get(section) or []
        if start is not None:
            hits = [i for i, (a, b, _) in enumerate(rows) if a < end and b > start]
            if hits:
                rows = rows[max(0, hits[0]-1):hits[-1]+2]
        label = "机译参考 · 待核" if lang == "zh" else "Machine translation · unverified"
        content = [f'<p style="color:#c8aa70;font-size:9pt">{label}</p>'] if rows else []
        for a, b, zh in rows:
            if both:
                content.append(paragraph(sections[section][a:b]))
            if start is not None and a < end and b > start:
                content.append(f'<p style="color:#f0cd85">{escape(zh)}</p>')
            else:
                content.append(paragraph(zh))
        return "".join(content)
    outline = meta.get("observed", "")
    structured = meta.get("type") == "ant_traits_v2"
    passages = meta.get("trait_passages")
    if not isinstance(passages, list):
        passages = []
    if not passages and meta.get("type") == "ant_traits_v1":
        parsed = _legacy_passages(text)
        if parsed is not None:
            passages, outline = parsed
        else:
            return heading(tr("Saved description", lang)) + paragraph(text)
    if not passages and not outline and not structured:
        return (heading(tr("Saved description", lang)) + paragraph(text)
                if text else paragraph(tr("No trait text for this selection.", lang)))
    def toggle(name, title):
        icon = "down" if name in expanded else "right"
        color = "#f4d38d" if name in expanded else "#e5d6b7"
        return (f'<table width="100%" cellspacing="0" cellpadding="7" bgcolor="#272522"><tr><td>'
                f'<a style="color:{color};text-decoration:none" href="review:{name}">'
                f'<img width="12" height="12" src="icon:{icon}">&nbsp;&nbsp;{escape(title)}</a>'
                '</td></tr></table>')

    def context(ref, name):
        section = sections.get(ref.get("section"), "")
        start, end = ref.get("start"), ref.get("end")
        if not (isinstance(start, int) and isinstance(end, int) and 0 <= start < end <= len(section)):
            return ""
        if section[start:end] != ref.get("original"):
            return ""
        title = tr("Hide context" if name in expanded else "Show context", lang)
        link = toggle(name, f"{title} · {start}–{end}")
        if name in expanded:
            if (chinese or both) and translations.get(ref["section"]):
                return link + translated_section(ref["section"], start, end)
            before = escape(section[max(0, start-320):start])
            after = escape(section[end:end+320])
            match = escape(section[start:end])
            link += f'<p>{before}<b style="color:#efc974">{match}</b>{after}</p>'
        return link

    def pair(ref):
        lines = []
        if (both or chinese) and ref.get("zh"):
            lines.append(f'<p style="line-height:135%;color:#f4eee1">{escape(ref["zh"])}</p>')
        if both or not chinese or not ref.get("zh"):
            lines.append(f'<p style="color:#c6c4bf">{escape(ref["original"])}</p>')
        if chinese and not both and not ref.get("zh"):
            lines.append(paragraph(tr("No Chinese translation. Showing the original.", lang)))
        return "".join(lines)

    blocks = []
    for i, ref in enumerate(passages):
        if not isinstance(ref, dict) or not ref.get("original"):
            continue
        title = str(ref.get("title") or "")
        if lang != "zh":
            title = " · ".join(_HEADERS.get(part, part) for part in title.split(" · "))
        else:
            title = title.replace("Description", "形态描述").replace("Identification", "鉴别特征")
        if title:
            blocks.append(heading(title))
        blocks.append(pair(ref))
        blocks.append(context(ref, f"passage{i}"))
    if not blocks:
        missing = "No matching passage yet." if sections or not structured else "No description or identification section in this snapshot."
        blocks.append(paragraph(tr(missing, lang)))
    parent = meta.get("parent_passages") or []
    if parent:
        blocks.append(toggle("parent", tr("Parent structure reference", lang)))
        if "parent" in expanded:
            for i, ref in enumerate(parent):
                blocks.append(pair(ref) + context(ref, f"parent{i}"))
    if outline:
        blocks.append("<hr>" + heading(tr("Measurements at import" if structured else "Mask measurements", lang)))
        if edited:
            blocks.append(paragraph(tr("Contour edited since import.", lang)))
        geometry = meta.get("geometry") or {}
        if lang == "zh":
            blocks.append(paragraph(outline))
        elif isinstance(geometry, dict):
            values = [f"{label}  {geometry[key]}{unit}" for key, label, unit in (
                ("area_px2", "Area", " px²"), ("moment_ratio", "Axis ratio", ""),
                ("centerline_px", "Centerline", " px"), ("median_width_px", "Median width", " px")
            ) if key in geometry]
            blocks.append(paragraph("\n".join(values) or outline))
    clues = meta.get("clues") or []
    if clues:
        blocks.append(toggle("clues", tr("Possible matches to review", lang) + f" ({len(clues)})"))
        if "clues" in expanded:
            for i, clue in enumerate(clues):
                tags = [section_label(clue["section"]), *(tr(x, lang) for x in clue.get("flags", []))]
                if (both or chinese) and clue.get("machine"):
                    tags.append("机译待核" if lang == "zh" else "Machine translation")
                blocks.append(heading(" · ".join(tags)) + pair(clue) + context(clue, f"clue{i}"))
    for section in ("Description", "Identification"):
        if sections.get(section):
            blocks.append(toggle(section, section_label(section) + " · " + tr("Full text", lang)))
            if section in expanded:
                if (both or chinese) and translations.get(section):
                    blocks.append(translated_section(section))
                else:
                    blocks.append(paragraph(sections[section]))
    if meta.get("annotation_note"):
        blocks.append(toggle("notes", tr("Original annotation notes", lang)))
        if "notes" in expanded:
            blocks.append(paragraph(meta["annotation_note"]))
    return "".join(blocks)


class TraitReview(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window_ui = window
        self.setObjectName("workbenchTraitReview")
        self.hide()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        self.back = QPushButton()
        self.back.clicked.connect(self.close_review)
        layout.addWidget(self.back)
        self.choices = NoWheelComboBox()
        self.choices.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.choices.currentIndexChanged.connect(self._choose)
        layout.addWidget(self.choices)
        row = QHBoxLayout()
        self.original = QPushButton("Original")
        self.chinese = QPushButton("中文")
        self.both = QPushButton()
        self.expanded = set()
        self.selection = None
        for button in (self.original, self.chinese, self.both):
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.toggled.connect(self._style_language)
            button.clicked.connect(self._render)
            row.addWidget(button)
        self.both.setChecked(True)
        layout.addLayout(row)
        self.content = QTextBrowser()
        self.content.setStyleSheet("QTextBrowser {background:#191919; border:1px solid #35332f;"
                                   "border-radius:9px; padding:8px; color:#efece7; font-weight:400;}")
        for name, points in (("right", [(4, 2), (8, 6), (4, 10)]), ("down", [(2, 4), (6, 8), (10, 4)])):
            icon = QImage(36, 36, QImage.Format_ARGB32_Premultiplied)
            icon.fill(Qt.transparent)
            painter = QPainter(icon)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.scale(3, 3)
            painter.setPen(QPen(QColor("#dfbb73"), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPolyline([QPointF(x, y) for x, y in points])
            painter.end()
            self.content.document().addResource(QTextDocument.ImageResource, QUrl("icon:" + name), icon)
        self.content.setMinimumHeight(210)
        self.content.setOpenLinks(False)
        self.content.anchorClicked.connect(self._toggle_detail)
        layout.addWidget(self.content, 1)
        self.source = QPushButton()
        self.source.clicked.connect(lambda: QDesktopServices.openUrl(self.url))
        layout.addWidget(self.source)
        for button in (self.source, self.back, self.original, self.chinese):
            apply_semantic_button_style(button, BUTTON_ROLE_NEUTRAL, "padding: 5px 7px;")
        self.retranslate()

    def _style_language(self, selected):
        role = BUTTON_ROLE_COMMIT if selected else BUTTON_ROLE_NEUTRAL
        apply_semantic_button_style(self.sender(), role, "padding: 5px 7px;")

    def retranslate(self):
        lang = self.window_ui.current_lang
        self.back.setText("‹  " + tr("Back to annotation", lang))
        self.choices.setAccessibleName(tr("Structure and contour", lang))
        self.source.setText(tr("View source", lang) + " ↗")
        self.original.setText(tr("Source text", lang) if lang == "zh" else "Original")
        self.both.setText(tr("Both", lang))
        self.refresh()

    def open_review(self):
        self.window_ui.metadata_panel.hide()
        self.show()
        self.refresh()
        self.window_ui.workbench_inspector_current_image_page.verticalScrollBar().setValue(0)

    def close_review(self):
        self.hide()
        self.window_ui.metadata_panel.show()

    def _choose(self):
        ui = self.window_ui
        key = self.choices.currentData()
        if key and not ui.canvas.is_drawing:
            ui._select_canvas_contour(key)
        self.refresh()

    def _toggle_detail(self, url):
        if url.scheme() == "review":
            self.expanded.symmetric_difference_update([url.path()])
            self._render()

    def refresh(self):
        if self.isHidden():
            return
        ui = self.window_ui
        lang = ui.current_lang
        entry = ui._label_entry_for_image(ui.current_image)
        key = ui._current_part_name()
        sources = entry.get("description_sources") or {}
        descriptions = entry.get("descriptions") or {}
        keys = outline_keys(entry) | set(descriptions)
        order = {k: i for i, k in enumerate(ui.project.project_data.get("taxonomy", []))}
        with QSignalBlocker(self.choices):
            self.choices.clear()
            for item in sorted(keys, key=lambda x: (order.get(identity(x)[0], len(order)), identity(x))):
                name, instance, fragment = identity(item)
                title = tr(name, lang)
                if lang == "en" and (sources.get(item) or {}).get("type") in ("ant_traits_v1", "ant_traits_v2"):
                    title = _ANT_PARTS.get(name, title)
                title += f" #{instance}"
                if fragment > 1:
                    title += " · " + tr("Fragment {0}", lang).format(fragment)
                self.choices.addItem(title, item)
            self.choices.setCurrentIndex(self.choices.findData(key) if key else -1)
            self.choices.setPlaceholderText(tr("Structure and contour", lang))
        self._render()

    def _render(self):
        ui = self.window_ui
        key = ui._current_part_name()
        entry = ui._label_entry_for_image(ui.current_image)
        meta = (entry.get("description_sources") or {}).get(key) or {}
        descriptions = entry.get("descriptions") or {}
        lang = ui.current_lang
        selection = (id(ui.project), ui.current_image, key)
        scroll = self.content.verticalScrollBar()
        pos = scroll.value()
        if self.selection != selection:
            self.expanded.clear()
            self.selection = selection
            pos = 0
        taxon = entry.get("taxon") or entry.get("genus") or ""
        subtitle = " · ".join(filter(None, [taxon, meta.get("specimen")]))
        header = "<i>" + escape(subtitle) + "</i>" if subtitle else ""
        section_data = (entry.get("taxon_metadata") or {}).get("antwiki_review") or {}
        sections = section_data.get("sections") if meta.get("type") == "ant_traits_v2" else {}
        points = (entry.get("parts") or {}).get(key)
        edited = False
        if points and meta.get("mask_sha256"):
            encoded = json.dumps(points, separators=(",", ":")).encode()
            edited = hashlib.sha256(encoded).hexdigest() != meta["mask_sha256"]
        body = review_html(descriptions.get(key, ""), meta, lang, self.chinese.isChecked(),
                           both=self.both.isChecked(), sections=sections, expanded=self.expanded, edited=edited,
                           translations=section_data.get("translations_zh"))
        self.content.setHtml(header + body)
        scroll.setValue(pos)
        self.url = QUrl(str(meta.get("reference_url") or ""))
        self.source.setVisible(self.url.scheme() in ("https", "http") and bool(self.url.host()))
        self.source.setToolTip(self.url.toString())

"""Per-image selection of independent outlines within one structure."""
from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QMessageBox, QPushButton, QTreeWidgetItemIterator

try:
    from AntSleap.core.training_truth import VISIBILITY_STATES, IGNORED_VISIBILITY, part_visibility
    from AntSleap.core.part_instances import category_of, group_contours, identity, instance_keys, outline_keys
except ImportError:
    from core.training_truth import VISIBILITY_STATES, IGNORED_VISIBILITY, part_visibility
    from core.part_instances import category_of, group_contours, identity, instance_keys, outline_keys

from .main_window_i18n import tr
from .main_window_widgets import NoWheelComboBox
from .style import BUTTON_ROLE_DESTRUCTIVE, BUTTON_ROLE_NEUTRAL, apply_semantic_button_style, themed_yes_no_question


VISIBILITY_LABELS = {
    "unassessed": "Unassessed",
    "visible": "Visible",
    "partial": "Partly visible",
    "not_visible": "Not visible in this view",
    "uncertain": "Cannot determine",
    "absent": "Confirmed absent",
}


class PartInstanceControlsMixin:
    def _setup_instance_controls(self, layout):
        self._pending_contour = None
        self.instance_combo = NoWheelComboBox()
        self.instance_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.instance_combo.currentIndexChanged.connect(self._on_instance_changed)
        self.canvas.contour_selected.connect(self._select_canvas_contour)
        self.canvas.drawing_cancelled.connect(self._cancel_pending_contour)
        self.canvas.polygons_loaded.connect(self._refresh_canvas_part_display)
        self.visibility_combo = NoWheelComboBox()
        for value in VISIBILITY_STATES:
            self.visibility_combo.addItem("", value)
        self.visibility_combo.setEnabled(False)
        self.visibility_combo.currentIndexChanged.connect(self._on_visibility_changed)
        layout.addWidget(self.visibility_combo)
        layout.addWidget(self.instance_combo)
        row = QHBoxLayout()
        row.setSpacing(4)
        self.btn_add_instance = QPushButton()
        self.btn_add_fragment = QPushButton()
        self.btn_delete_instance = QPushButton()
        for button in (self.btn_add_instance, self.btn_add_fragment, self.btn_delete_instance):
            role = BUTTON_ROLE_DESTRUCTIVE if button is self.btn_delete_instance else BUTTON_ROLE_NEUTRAL
            apply_semantic_button_style(button, role, "padding: 4px 5px;")
            row.addWidget(button)
        layout.addLayout(row)
        self.btn_add_instance.clicked.connect(lambda: self._start_contour(fragment=False))
        self.btn_add_fragment.clicked.connect(lambda: self._start_contour(fragment=True))
        self.btn_delete_instance.clicked.connect(self._delete_selected_instance)

    def _translate_instance_controls(self):
        lang = self.current_lang
        combo = self.visibility_combo
        combo.setAccessibleName(tr("Part visibility", lang))
        with QSignalBlocker(combo):
            for index, state in enumerate(VISIBILITY_STATES):
                combo.setItemText(index, tr("Visibility · {0}", lang).format(tr(VISIBILITY_LABELS[state], lang)))
        combo.setToolTip(tr("Applies to this category in the current image. Hidden, uncertain and absent parts keep their outlines and are excluded from training.", lang))
        self.instance_combo.setAccessibleName(tr("Instance and contour", lang))
        self.btn_add_instance.setText(tr("New instance", lang))
        self.btn_add_instance.setToolTip(tr("Draw another object of the same class.", lang))
        self.btn_add_fragment.setText(tr("Add fragment", lang))
        self.btn_add_fragment.setToolTip(tr("Draw a separate visible contour of the selected instance.", lang))
        self.btn_delete_instance.setText(tr("Delete instance", lang))

    def _selected_contour(self, category):
        combo = getattr(self, "instance_combo", None)
        key = combo.currentData() if combo is not None else None
        return key if key and category_of(key) == category else category

    def _sync_instance_controls(self, preferred=None):
        if not hasattr(self, "instance_combo"):
            return
        category = self._part_item_name(self.part_list.currentItem())
        entry = self._label_entry_for_image(self.current_image)
        groups = group_contours(outline_keys(entry))
        iterator = QTreeWidgetItemIterator(self.part_list)
        while iterator.value():
            item = iterator.value()
            name = self._part_item_name(item)
            if name:
                count = len(groups.get(name, {}))
                base = item.data(0, Qt.UserRole + 1)
                title = f"{base} × {count}" if count > 1 else base
                state = part_visibility(entry, name)
                if state in VISIBILITY_LABELS and state != "unassessed":
                    title += " · " + tr(VISIBILITY_LABELS[state], self.current_lang)
                item.setText(0, title)
            iterator += 1

        keys = [k for contours in groups.get(category, {}).values() for k in contours]
        selected = preferred or self._current_part_name()
        if self._pending_contour in keys or self._pending_contour != selected or category_of(selected) != category:
            self._pending_contour = None
        if self._pending_contour:
            keys.append(self._pending_contour)
        combo = self.instance_combo
        active = bool(category and self.current_image)
        with QSignalBlocker(combo):
            combo.clear()
            if active:
                for key in sorted(keys or [category], key=identity):
                    name, number, fragment = identity(key)
                    label = f"{tr(name, self.current_lang)} #{number}"
                    if fragment > 1 or len(groups.get(name, {}).get(number, [])) > 1:
                        label += " · " + tr("Fragment {0}", self.current_lang).format(fragment)
                    if key == self._pending_contour or not keys:
                        label += " · " + tr("New", self.current_lang)
                    combo.addItem(label, key)
                combo.setCurrentIndex(max(0, combo.findData(selected)))
        with QSignalBlocker(self.visibility_combo):
            state = part_visibility(entry, category) if active else "unassessed"
            self.visibility_combo.setCurrentIndex(self.visibility_combo.findData(state))
        self.visibility_combo.setEnabled(active)
        combo.setEnabled(active)
        combo.setToolTip(combo.currentText())
        key = combo.currentData()
        exists = active and bool(keys) and not self._pending_contour
        self.btn_add_instance.setEnabled(bool(exists))
        self.btn_add_fragment.setEnabled(bool(exists and entry.get("parts", {}).get(key)))
        self.btn_delete_instance.setEnabled(bool(exists))
        self.canvas.adding_contour = bool(self._pending_contour)

    def _on_visibility_changed(self, *_):
        name = self._current_part_name()
        if not self.current_image or not name:
            return
        state = self.visibility_combo.currentData()
        if self.canvas.is_drawing:
            self._sync_instance_controls(name)
            self.log(tr("Finish drawing or press Esc first.", self.current_lang))
            return
        if not self.project.set_part_visibility(self.current_image, name, state, save=False):
            return
        self._schedule_project_save()
        self._sync_instance_controls(name)
        self._refresh_image_list_status_or_rebuild(self.current_image)
        self._refresh_blink_refine_state()
        if state in IGNORED_VISIBILITY:
            self.log(tr("Excluded from training in this image · {0}", self.current_lang).format(category_of(name)))

    def _on_instance_changed(self):
        key = self.instance_combo.currentData()
        if not key:
            return
        if self.canvas.is_drawing:
            with QSignalBlocker(self.instance_combo):
                self.instance_combo.setCurrentIndex(self.instance_combo.findData(self.canvas.current_tool_part))
            self.log(tr("Finish drawing or press Esc first.", self.current_lang))
            return
        self._sync_instance_controls(key)
        self._activate_contour()

    def _activate_contour(self):
        key = self._current_part_name()
        self.canvas.set_active_part(key)
        self.update_db_description(key)
        if self.check_morpho.isChecked():
            self.update_measurements(key)
        self._refresh_blink_refine_state()

    def _select_canvas_contour(self, key):
        if self._current_part_name() == key:
            return
        with QSignalBlocker(self.part_list):
            if not self._select_part_in_tree(category_of(key)):
                return
        self._sync_instance_controls(key)
        self._activate_contour()

    def _start_contour(self, *, fragment):
        if self.canvas.is_drawing:
            self.log(tr("Finish drawing or press Esc first.", self.current_lang))
            return
        key = self.project.next_contour_key(self.current_image, self._current_part_name(), fragment=fragment)
        self._pending_contour = key
        self._sync_instance_controls(key)
        self._activate_contour()

    def _cancel_pending_contour(self):
        if self._pending_contour:
            self._pending_contour = None
            self._sync_instance_controls()
            self._activate_contour()

    def _delete_selected_instance(self):
        if self.canvas.is_drawing:
            self.log(tr("Finish drawing or press Esc first.", self.current_lang))
            return
        key = self._current_part_name()
        keys = instance_keys(outline_keys(self._label_entry_for_image(self.current_image)), key)
        if not keys:
            return
        name, number, _ = identity(key)
        title = f"{tr(name, self.current_lang)} #{number}"
        question = tr("Remove {0} and its {1} contour(s) from this image?", self.current_lang)
        if themed_yes_no_question(self, tr("Delete instance", self.current_lang),
                                  question.format(title, len(keys)), confirm_role=BUTTON_ROLE_DESTRUCTIVE) != QMessageBox.Yes:
            return
        self.canvas.save_state()
        self.project.delete_part_instance(self.current_image, key, save=False)
        self._schedule_project_save()
        self.canvas.set_polygons(self.project.get_labels(self.current_image))
        self._refresh_current_canvas_boxes()
        self._refresh_current_image_list_status(self.current_image)
        self._activate_contour()

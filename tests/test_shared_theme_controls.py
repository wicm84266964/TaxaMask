import os
import unittest
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget, QHBoxLayout, QSpinBox, QDoubleSpinBox, QPushButton, QMenu, QToolButton, QComboBox, QLabel
from PySide6.QtSvg import QSvgRenderer
from AntSleap.ui.style import (apply_theme_to_app, get_theme_config, normalize_theme, arrow_asset,
                              register_windows_scholarly_ui_fonts, apply_semantic_button_style, BUTTON_ROLE_NEUTRAL)
from AntSleap.ui.settings_dialogs import GeneralSettingsDialog
from AntSleap.ui.tif_workbench_style import tif_workbench_theme


class SharedThemeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        register_windows_scholarly_ui_fonts()

    def test_classic_selection_roundtrip_and_tif_palette(self):
        self.assertEqual(normalize_theme("classic_dark"), "classic_dark")
        self.assertEqual(normalize_theme("dark"), "dark")
        config = get_theme_config("classic_dark")
        self.assertEqual(config["bg_main"], "#0a0a0a")
        self.assertEqual(config["accent"], "#e8c547")
        self.assertFalse(any("gradient(" in str(v) for v in config.values()))
        self.assertEqual(tif_workbench_theme("classic_dark")["button"], config["bg_surface_alt"])
        dialog = GeneralSettingsDialog({"theme": "classic_dark"}, "zh")
        try:
            self.assertEqual(dialog.theme_combo.currentData(), "classic_dark")
            self.assertEqual(dialog.get_agent_context()["theme"], "classic_dark")
        finally:
            dialog.close()

    def test_only_classic_is_offered_even_with_old_preferences(self):
        import tempfile
        from AntSleap.core.config import ConfigManager
        root = Path(__file__).resolve().parents[1] / ".tmp_validation"
        root.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as folder:
            path = Path(folder) / "config.json"
            legacy = Path(folder) / "absent-legacy.json"
            config = ConfigManager(path, legacy)
            self.assertEqual(config.get("theme"), "classic_dark")
            for theme in ("light", "dark", "classic_dark"):
                config.set("theme", theme)
                config.save()
                dialog = GeneralSettingsDialog({"theme": ConfigManager(path, legacy).get("theme")}, "zh")
                try:
                    self.assertEqual(dialog.theme_combo.count(), 1)
                    self.assertTrue(dialog.theme_combo.isHidden())
                    self.assertEqual(dialog.get_values()["theme"], "classic_dark")
                    self.assertEqual(dialog.get_agent_context()["theme"], "classic_dark")
                    self.assertFalse(any("深空霓虹" in label.text() or "浅色模式" in label.text()
                                         for label in dialog.findChildren(QLabel)))
                    self.assertEqual(ConfigManager(path, legacy).get("theme"), theme)
                finally:
                    dialog.close()

    def test_unparented_buttons_and_dialogs_use_enabled_theme_before_startup(self):
        from PySide6.QtWidgets import QDialogButtonBox, QMessageBox
        from AntSleap.ui.style import (
            BUTTON_ROLE_COMMIT, BUTTON_ROLE_STOP, apply_theme_button_style,
            apply_theme_dialog_button_box_style, apply_theme_message_box_button_style,
            refresh_themed_buttons,
        )
        previous = self.app.property("activeTheme")
        self.addCleanup(self.app.setProperty, "activeTheme", previous)
        for old_theme in (None, "dark", "light"):
            with self.subTest(active_theme=old_theme):
                self.app.setProperty("activeTheme", old_theme)
                neutral = QPushButton()
                apply_semantic_button_style(neutral, BUTTON_ROLE_NEUTRAL, "padding: 4px 5px;")
                tool = QToolButton()
                apply_theme_button_style(tool, BUTTON_ROLE_COMMIT)
                box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
                apply_theme_dialog_button_box_style(box, ok_role=BUTTON_ROLE_COMMIT, cancel_role=BUTTON_ROLE_STOP)
                message = QMessageBox()
                message.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
                apply_theme_message_box_button_style(message)
                self.assertIn("background: #1c1c1c", neutral.styleSheet())
                for button in (tool, box.button(QDialogButtonBox.Ok), message.button(QMessageBox.Yes)):
                    self.assertIn("background: #e8c547", button.styleSheet())
                for button in (box.button(QDialogButtonBox.Cancel), message.button(QMessageBox.No)):
                    self.assertIn("background: #111111", button.styleSheet())
                refresh_themed_buttons(neutral)
                self.assertIn("padding: 4px 5px", neutral.styleSheet())
                self.assertNotIn("qlineargradient", neutral.styleSheet())

    def test_black_gold_agent_and_action_buttons_do_not_reuse_blue(self):
        from types import SimpleNamespace
        from AntSleap.ui.taxamask_agent_panel import TaxaMaskAgentPanel
        from AntSleap.ui.style import get_button_style_for_theme, BUTTON_ROLE_RUN
        import re
        css = TaxaMaskAgentPanel._web_embed_style_source(SimpleNamespace(current_theme="classic_dark"))
        self.assertEqual(css, "")
        self.assertEqual(TaxaMaskAgentPanel._embed_theme_name(SimpleNamespace(current_theme="classic_dark")), "native")
        for color in ("#405F88", "#1E314D", "#101C2F", "#8FAED4", "#2B4568"):
            self.assertNotIn(color.lower(), css.lower())
        self.assertNotIn("linear-gradient", css)
        button = get_button_style_for_theme(BUTTON_ROLE_RUN, theme="classic_dark")
        self.assertIn("color: #0a0a0a", button)
        self.assertIn("#e8c547", button)
        dashboard = (Path(__file__).resolve().parents[1] / "vendor/ant-code/src/dashboard/public/styles.css").read_text(encoding="utf-8")
        for token, key in (("bg", "bg_main"), ("panel", "bg_surface"), ("accent", "accent"), ("text", "text_main")):
            self.assertEqual(re.search(r"--" + token + r":\s*(#[0-9a-f]+)", dashboard)[1], get_theme_config("classic_dark")[key])
        neon = TaxaMaskAgentPanel._web_embed_style_source(SimpleNamespace(current_theme="dark"))
        self.assertIn("linear-gradient", neon)

    def test_numeric_text_fits_and_keyboard_editing_with_legacy_preferences(self):
        window = QWidget(); layout = QHBoxLayout(window)
        spin = QSpinBox(); spin.setRange(5, 90); spin.setSuffix("%")
        decimal = QDoubleSpinBox(); decimal.setRange(-100, 100); decimal.setDecimals(2)
        layout.addWidget(spin); layout.addWidget(decimal)
        try:
            for theme in ("dark", "classic_dark", "light"):
                apply_theme_to_app(theme)
                self.assertEqual(self.app.property("activeTheme"), "classic_dark")
                window.show(); self.app.processEvents()
                for control, values in ((spin, [5, 35, 90]), (decimal, [-100, -12.34, 100])):
                    for value in values:
                        control.setValue(value); self.app.processEvents()
                        edit = control.lineEdit()
                        self.assertGreaterEqual(edit.contentsRect().width(), edit.fontMetrics().horizontalAdvance(control.text()) + 2, (theme, control.text()))
                spin.setFocus(); spin.selectAll(); QTest.keyClicks(spin, "35"); QTest.keyClick(spin, Qt.Key_Return)
                self.assertEqual(spin.value(), 35)
                QTest.keyClick(spin, Qt.Key_Up); self.assertEqual(spin.value(), 36)
        finally:
            window.close()

    def test_menu_and_combo_chevrons_are_valid_for_all_workbenches(self):
        window = QWidget(); layout = QHBoxLayout(window)
        buttons = []
        for cls in (QPushButton, QToolButton):
            button = cls(); button.setText("More actions")
            if isinstance(button, QToolButton):
                button.setPopupMode(QToolButton.InstantPopup)
            menu = QMenu(button); menu.addAction("Action"); button.setMenu(menu)
            apply_semantic_button_style(button, BUTTON_ROLE_NEUTRAL)
            layout.addWidget(button); buttons.append(button)
        combo = QComboBox(); combo.addItems(["A", "B"]); layout.addWidget(combo)
        try:
            for theme in ("dark", "classic_dark", "light"):
                apply_theme_to_app(theme); window.show(); self.app.processEvents()
                for direction in ("up", "down"):
                    path = arrow_asset(theme, direction)
                    self.assertTrue(Path(path).is_file())
                    self.assertTrue(QSvgRenderer(path).isValid())
                for button in buttons:
                    self.assertIn(arrow_asset("classic_dark"), button.styleSheet())
                combo.setCurrentIndex(1); self.assertEqual(combo.currentText(), "B")
        finally:
            window.close()


if __name__ == "__main__":
    unittest.main()

# pyright: reportMissingImports=false, reportAttributeAccessIssue=false

import os
import base64
import io
import json
import shutil
import subprocess
import sys
import tempfile
import sqlite3
import csv
import time
import unittest
import gc
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_OPENGL", "software")
os.environ.setdefault("TAXAMASK_QTWEBENGINE_RENDERING", "software")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --disable-gpu-compositing")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from AntSleap.core.path_identity import paths_refer_to_same_file

has_pyside6 = False


def _same_path(left, right):
    return paths_refer_to_same_file(left, right)


try:
    from PySide6.QtWidgets import QApplication
except ModuleNotFoundError as exc:
    if exc.name and exc.name.startswith("PySide6"):
        if os.environ.get("TAXAMASK_REQUIRE_GUI_TESTS", "").strip() == "1":
            raise
        QApplication = None
        main_module = None
        PROJECT_TEMPLATE_GENERIC = "generic_taxonomy"
        PdfProcessingWidget = None
    else:
        raise
else:
    from PIL import Image, ImageDraw, ImageFont

    import AntSleap.main as main_module
    import AntSleap.ui.main_window_annotation as annotation_module
    import AntSleap.ui.main_window_dialogs as main_window_dialogs_module
    import AntSleap.ui.main_window_image_navigation as image_navigation_module
    import AntSleap.ui.main_window_panel_split as panel_split_module
    import AntSleap.ui.main_window_workers as workers_module
    import AntSleap.ui.main_window_prediction as prediction_module
    import AntSleap.ui.main_window_project_lifecycle as project_lifecycle_module
    import AntSleap.ui.main_window_training as training_module
    import AntSleap.ui.pdf_processing_widget as pdf_widget_module
    from AntSleap.core.project_templates import PROJECT_TEMPLATE_GENERIC
    from AntSleap.core.stl_project import StlRenderedProjectManager
    from AntSleap.ui.pdf_processing_widget import PdfProcessingWidget, LLMConnectionTestWorker
    from tests.test_2d_json_to_sqlite_migration import _legacy_project_payload, _write_json
    from tests.test_tif_json_to_sqlite_migration import _build_legacy_tif_project

    has_pyside6 = True


class SmokeConfigManager:
    def __init__(self):
        self.values = {
            "language": "en",
            "runtime_device": "cpu",
            "theme": "dark",
            "last_project_path": "",
        }

    def get(self, key, default=None):
        return self.values.get(key, default)

    def set(self, key, value):
        self.values[key] = value

    def save(self):
        return None


class SmokePartsModel:
    ultralytics_sam = None


class SmokeSignal:
    def __init__(self):
        self.callbacks = []

    def connect(self, callback):
        self.callbacks.append(callback)
        return None

    def emit(self, *args, **kwargs):
        for callback in list(self.callbacks):
            callback(*args, **kwargs)


class SmokeThread:
    def __init__(self):
        self.started = SmokeSignal()
        self._running = False

    def start(self):
        self._running = True
        self.started.emit()

    def isRunning(self):
        return self._running

    def quit(self):
        self._running = False

    def wait(self, _timeout=None):
        return True


class SmokeBatchPanelSplitThread:
    instances = []

    def __init__(self, source_images, *, reserved_output_paths=None, wait_for_result_ack=False):
        self.source_images = list(source_images or [])
        self.reserved_output_paths = list(reserved_output_paths or [])
        self.wait_for_result_ack = bool(wait_for_result_ack)
        self.reserved_output_identities = set()
        self.progress_signal = SmokeSignal()
        self.image_result_signal = SmokeSignal()
        self.error_signal = SmokeSignal()
        self.finished_signal = SmokeSignal()
        self.finished = SmokeSignal()
        self.summary = {}
        self.started = False
        self.running = False
        self.cancel_requested = False
        self.result_acknowledgements = 0
        self.deleted = False
        type(self).instances.append(self)

    def start(self):
        self.started = True
        self.running = True

    def isRunning(self):
        return self.running

    def cancel(self):
        self.cancel_requested = True

    def acknowledge_result(self):
        self.result_acknowledgements += 1

    def finish(self, summary=None):
        self.running = False
        self.summary = dict(summary or {})
        self.finished_signal.emit(dict(self.summary))
        self.finished.emit()

    def deleteLater(self):
        self.deleted = True


class SmokeSamWorker:
    created = 0

    def __init__(self, *args, **kwargs):
        type(self).created += 1
        self.model = None
        self.mask_generated = SmokeSignal()
        self.model_loaded = SmokeSignal()
        self.model_load_error = SmokeSignal()

    def moveToThread(self, thread):
        self.thread = thread

    def load_model(self):
        self.model = object()
        self.model_loaded.emit()

    def reload_base_model(self):
        self.load_model()


class SmokeCascadeManager:
    def list_available_experts(self):
        return []

    def get_route_block_reason(self, route):
        return "expert_unappointed"


class SmokeEngine:
    def __init__(self, *args, **kwargs):
        self.weights_dir = tempfile.mkdtemp()
        self.locator = None
        self.parts_model = None
        self.cascade_manager = SmokeCascadeManager()
        self.current_num_classes = int(kwargs.get("num_classes", 3) or 3)
        self.locator_resolution = (512, 512)
        self.loaded_locator_requires_legacy_confirmation = False
        self.loaded_locator_is_legacy_512 = False
        self.loaded_locator_timestamp = None
        self.device_preference = kwargs.get("device", "cpu")
        self.ensure_locator_loaded_calls = 0
        self.ensure_parts_model_loaded_calls = 0

    def set_device_preference(self, preference):
        self.device_preference = preference
        return False

    def rebuild_locator(self, num_classes, learning_rate, weight_decay):
        self.current_num_classes = int(num_classes)

    def update_hyperparameters(self, learning_rate, weight_decay):
        return None

    def ensure_locator_loaded(self):
        self.ensure_locator_loaded_calls += 1
        if self.locator is None:
            self.locator = object()
        return self.locator

    def ensure_parts_model_loaded(self):
        self.ensure_parts_model_loaded_calls += 1
        if self.parts_model is None:
            self.parts_model = SmokePartsModel()
        return self.parts_model

    def load_locator(self, timestamp):
        self.ensure_locator_loaded()
        self.loaded_locator_timestamp = timestamp
        return None

    def load_sam_decoder(self, timestamp):
        return None

    def reset_locator_to_base(self):
        self.ensure_locator_loaded()
        return None

    def reset_sam_to_base(self):
        return None


class SmokeDatabase:
    def query_trait_description(self, genus_name, part_name):
        return ""


@unittest.skipUnless(has_pyside6, "PySide6 is required for GUI smoke tests")
class GuiSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.project_dir = Path(self.temp_dir.name)
        self._runtime_patchers = [
            patch.object(annotation_module, "SAMWorker", SmokeSamWorker),
            patch.object(annotation_module, "QThread", SmokeThread),
        ]
        for patcher in self._runtime_patchers:
            patcher.start()

    def tearDown(self):
        if QApplication is not None:
            for widget in QApplication.allWidgets():
                dispose_web_view = getattr(widget, "_dispose_web_view", None)
                if callable(dispose_web_view):
                    dispose_web_view()
            for widget in QApplication.topLevelWidgets():
                timer = getattr(widget, "project_save_timer", None)
                if timer is not None and hasattr(timer, "stop"):
                    timer.stop()
        for patcher in reversed(getattr(self, "_runtime_patchers", [])):
            patcher.stop()
        self.temp_dir.cleanup()

    def _wait_until(self, predicate, timeout=2.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            self.app.processEvents()
            if predicate():
                return True
            time.sleep(0.01)
        self.app.processEvents()
        return predicate()

    def _make_window(self):
        def build_pdf_widget(lang):
            with patch.object(PdfProcessingWidget, "load_api_settings", lambda self: None), \
                 patch.object(PdfProcessingWidget, "refresh_profile_list", lambda self: None), \
                 patch.object(PdfProcessingWidget, "sync_runtime_controls_from_config", lambda self: None):
                return PdfProcessingWidget(lang)

        with patch.object(main_module, "ConfigManager", SmokeConfigManager), \
             patch.object(main_module, "AntEngine", SmokeEngine), \
             patch.object(main_module, "MultiModalDB", SmokeDatabase), \
             patch.object(main_module.MainWindow, "_default_outputs_root", lambda _window: str(self.project_dir / "TaxaMask_outputs")), \
             patch.object(annotation_module, "SAMWorker", SmokeSamWorker), \
             patch.object(annotation_module, "QThread", SmokeThread), \
             patch.object(PdfProcessingWidget, "load_api_settings", lambda self: None), \
             patch.object(PdfProcessingWidget, "refresh_profile_list", lambda self: None), \
             patch.object(PdfProcessingWidget, "sync_runtime_controls_from_config", lambda self: None), \
             patch.object(main_module.QTimer, "singleShot", lambda *args, **kwargs: None):
            window = main_module.MainWindow()
            window._default_outputs_root = lambda: str(self.project_dir / "TaxaMask_outputs")
            window._pdf_widget_factory = build_pdf_widget
            return window

    def _create_literature_db(self, db_path, image_path, *, pdf_id=3, figure_id=7, species="Aphaenogaster gamagumayaa"):
        conn = sqlite3.connect(db_path)
        try:
            c = conn.cursor()
            c.execute("CREATE TABLE pdf_files (id INTEGER PRIMARY KEY, file_path TEXT, file_name TEXT)")
            c.execute(
                """
                CREATE TABLE figure_records (
                    id INTEGER PRIMARY KEY,
                    pdf_file_id INTEGER,
                    page_number INTEGER,
                    figure_index INTEGER,
                    image_file_path TEXT,
                    image_file_name TEXT,
                    species_candidate TEXT
                )
                """
            )
            c.execute(
                """
                CREATE TABLE taxon_part_descriptions (
                    id INTEGER PRIMARY KEY,
                    pdf_file_id INTEGER,
                    file_name TEXT,
                    file_path TEXT,
                    file_hash TEXT,
                    taxon_name TEXT,
                    caste_or_stage TEXT,
                    part_key TEXT,
                    part_label TEXT,
                    description_text TEXT,
                    source_pages TEXT,
                    source_block_refs TEXT,
                    source_blocks TEXT,
                    model_used TEXT,
                    confidence REAL,
                    review_status TEXT,
                    created_at TEXT
                )
                """
            )
            c.execute("INSERT INTO pdf_files (id, file_path, file_name) VALUES (?, ?, 'paper.pdf')", (pdf_id, str(Path(db_path).parent / "paper.pdf")))
            c.execute(
                """
                INSERT INTO figure_records
                    (id, pdf_file_id, page_number, figure_index, image_file_path, image_file_name, species_candidate)
                VALUES (?, ?, 2, 1, ?, ?, ?)
                """,
                (figure_id, pdf_id, str(image_path), Path(image_path).name, species),
            )
            c.execute(
                """
                INSERT INTO taxon_part_descriptions
                    (id, pdf_file_id, file_name, file_path, file_hash, taxon_name, caste_or_stage,
                     part_key, part_label, description_text, source_pages, source_block_refs,
                     source_blocks, model_used, confidence, review_status, created_at)
                VALUES
                    (11, ?, 'paper.pdf', ?, 'hash', ?, 'worker',
                     'scape', '触角/柄节', 'Scapes elongate and slim.',
                     '[2]', '["p002_b0003"]', '[]', 'mock', 0.91, 'auto_extracted', 'now')
                """,
                (pdf_id, str(Path(db_path).parent / "paper.pdf"), species),
            )
            conn.commit()
        finally:
            conn.close()

    def test_main_window_constructs_offscreen_without_loading_sam(self):
        SmokeSamWorker.created = 0
        window = self._make_window()
        try:
            self.assertEqual(window.windowTitle(), "TaxaMask Workbench (EN)")
            self.assertEqual(window.runtime_device, "cpu")
            self.assertEqual((window.startup_size.width(), window.startup_size.height()), (1480, 920))
            self.assertEqual(window.active_project_kind, "start")
            self.assertEqual(window.tabs.count(), 1)
            self.assertEqual(window.tabs.currentWidget(), window.start_center_widget)
            self.assertEqual(window.tabs.tabText(0), "Start Center")
            self.assertIsNone(window.sam_worker)
            self.assertIsNone(window.sam_thread)
            self.assertIsNone(window.engine.locator)
            self.assertIsNone(window.engine.parts_model)
            self.assertIsNone(window.parts_model_preload_thread)
            self.assertEqual(window.engine.ensure_locator_loaded_calls, 0)
            self.assertEqual(window.engine.ensure_parts_model_loaded_calls, 0)
            self.assertEqual(SmokeSamWorker.created, 0)
            startup_path = Path(window.project.current_project_path)
            self.assertTrue(
                _same_path(
                    startup_path,
                    self.project_dir / "TaxaMask_outputs" / "2d_stl_projects" / "_startup" / "TaxaMask_Project.sqlite_manifest.json",
                )
            )
            self.assertTrue(startup_path.exists())
            self.assertTrue((startup_path.parent / "TaxaMask_Project.taxamask.sqlite").exists())
            self.assertNotIn("AntSleap", startup_path.parts)
            self.assertEqual(window.start_title.text(), "Start Center")
            self.assertIsNotNone(window.findChild(main_module.QWidget, "start2DWorkflowCard"))
            self.assertIsNone(window.findChild(main_module.QWidget, "start" + "T" + "if" + "WorkflowCard"))
            self.assertIsNotNone(window.findChild(main_module.QWidget, "startProjectConsole"))
            self.assertTrue(window.start_console_body.isHidden())
            self.assertEqual(window.btn_start_console_toggle.text(), "+")
            self.assertIn("Project Console", window.start_console_title.text())
            self.assertTrue(window.start_console_summary.text())
            rail_scroll = window.findChild(main_module.QScrollArea, "startWorkflowRailScroll")
            self.assertIsNotNone(rail_scroll)
            rail_layout = rail_scroll.widget().layout()
            self.assertEqual(rail_layout.itemAt(0).widget(), window.start_console_panel)
            self.assertEqual(rail_layout.itemAt(1).widget(), window.start_quick_panel)
            self.assertEqual(rail_scroll.horizontalScrollBarPolicy(), main_module.Qt.ScrollBarAlwaysOff)
            self.assertEqual(rail_scroll.verticalScrollBarPolicy(), main_module.Qt.ScrollBarAsNeeded)
            self.assertIsNotNone(window.findChild(main_module.QWidget, "taxamaskAgentPanel"))
            self.assertIn("PDF evidence skill ready", window.start_console_pdf_value.text())
            self.assertIn(
                "vendor/ant-code/config/skills/taxamask-pdf-evidence/SKILL.md",
                window.start_console_pdf_value.toolTip().replace("\\", "/"),
            )
            self.assertNotIn(".lab-agent", window.start_console_pdf_value.toolTip())
            self.assertIn("STL", window.start_console_stl_note.text())
            self.assertIn("2D views", window.start_console_stl_note.text())
            self.assertNotIn("3D mesh annotation", window.start_console_stl_note.text())
            window.btn_start_console_toggle.click()
            self.assertTrue(window.start_console_expanded)
            self.assertFalse(window.start_console_body.isHidden())
            self.assertEqual(window.btn_start_console_toggle.text(), "−")
            self.assertEqual(window.btn_start_ant_code.text(), "Start Ant-Code")
            self.assertEqual(window.btn_stop_ant_code.text(), "Stop Ant-Code")
            self.assertIsNone(window.agent_panel.findChild(main_module.QWidget, "taxamaskAgentInlineStatus"))
            self.assertIsNone(window.agent_panel.findChild(main_module.QWidget, "taxamaskStartAntCodeButton"))
            self.assertIsNone(window.agent_panel.web_view)
            self.assertEqual(window.agent_panel.fallback_logo.text(), "TaxaMask")
            self.assertIsNotNone(window.agent_panel.fallback_mark.pixmap())
            self.assertFalse(window.agent_panel.fallback_detail.isVisible())
            menu_texts = [
                action.text()
                for menu_action in window.menuBar().actions()
                if menu_action.menu() is not None
                for action in menu_action.menu().actions()
            ]
            self.assertIn("Workflow", [action.text() for action in window.menuBar().actions()])
            self.assertIn("Start Center", menu_texts)
            self.assertIn("2D/STL Morphology Workflow", menu_texts)
            self.assertIn("2D/STL Model Settings", menu_texts)
            self.assertNotIn("Language", menu_texts)
            self.assertNotIn("Theme", menu_texts)
            self.assertNotIn("Dark Mode", menu_texts)
            self.assertIn("Check / Relocate Project Images", menu_texts)
            self.assertIn("Import STL Rendered Views to Labeling Workbench", menu_texts)
            self.assertIn("Open Material Processing Center", menu_texts)
            self.assertNotIn("New STL Rendered-View Project", menu_texts)
            joined_menu_text = "\n".join(menu_texts)
            self.assertNotIn("T" + "IF", joined_menu_text)
            self.assertNotIn("AM" + "IRA", joined_menu_text)
        finally:
            window.deleteLater()

    def test_main_window_reuses_existing_startup_sqlite_project(self):
        first = self._make_window()
        startup_path = Path(first.project.current_project_path)
        try:
            self.assertTrue(startup_path.exists())
            self.assertEqual(startup_path.name, "TaxaMask_Project.sqlite_manifest.json")
        finally:
            first.deleteLater()

        second = self._make_window()
        try:
            self.assertEqual(Path(second.project.current_project_path), startup_path)
            self.assertEqual(second.project.current_storage_backend, "sqlite")
        finally:
            second.deleteLater()

    def test_start_center_workflow_buttons_switch_visible_tabs(self):
        window = self._make_window()
        try:
            preload_events = []
            window.ensure_sam_preloaded = lambda: preload_events.append("preload")

            window.enter_image_workflow()
            self.assertEqual(window.active_project_kind, "image")
            self.assertEqual(window.tabs.count(), 1)
            self.assertEqual(window.tabs.tabText(0), "Labeling Workbench")
            self.assertIsNotNone(window.findChild(main_module.QWidget, "workbenchCanvasShell"))
            self.assertIsNotNone(window.findChild(main_module.QWidget, "workbenchLiteratureDescriptionButton"))
            self.assertEqual(window.btn_agent_from_workbench.text(), "Ask Agent")
            self.assertEqual(preload_events, ["preload"])
            self.assertIsNone(window.sam_worker)
            self.assertIsNone(window.sam_thread)

            window._show_start_center()
            self.assertEqual(window.tabs.count(), 1)
            self.assertEqual(window.tabs.currentWidget(), window.start_center_widget)
            self.assertEqual(preload_events, ["preload"])
            self.assertIsNone(window.sam_worker)
            self.assertIsNone(window.sam_thread)
            self.assertIsNone(window.findChild(main_module.QWidget, "start" + "T" + "if" + "WorkflowCard"))

            window.tif_workflow_enabled = True
            window.enter_tif_workflow()
            self.assertEqual(window.active_project_kind, "tif")
            self.assertEqual(window.tabs.count(), 1)
            self.assertEqual(window.tabs.currentWidget(), window.tif_workbench)
            self.assertEqual(window.tabs.tabText(0), "TIF Volume Workbench")
        finally:
            window.deleteLater()

    def test_start_center_recent_project_uses_short_display_and_full_tooltip(self):
        window = self._make_window()
        try:
            long_dir = self.project_dir / ("very_long_taxamask_project_folder_name_" * 2)
            long_dir.mkdir(parents=True)
            long_project = long_dir / ("very_long_taxamask_project_file_name_" * 2 + ".json")
            long_project.write_text("{}", encoding="utf-8")
            window.config.set("last_project_path", str(long_project))

            window._update_start_center_texts()

            self.assertIn("Continue last project", window.start_recent_label.text())
            self.assertNotIn(str(long_project), window.start_recent_label.text())
            self.assertIn("...", window.start_recent_label.text())
            self.assertEqual(window.start_recent_label.toolTip(), os.path.abspath(long_project))
        finally:
            window.deleteLater()

    def test_enter_image_workflow_preloads_models_once_and_keeps_them_after_start_center(self):
        SmokeSamWorker.created = 0
        window = self._make_window()
        try:
            with patch.object(annotation_module, "SAMWorker", SmokeSamWorker), \
                 patch.object(annotation_module, "QThread", SmokeThread):
                self.assertTrue(main_module.MainWindow.ensure_2d_stl_models_preloaded(window))
                self.assertFalse(main_module.MainWindow.ensure_2d_stl_models_preloaded(window))
            self.assertEqual(SmokeSamWorker.created, 1)
            window.parts_model_preload_thread.join(timeout=1)
            self.assertIsNotNone(window.sam_worker)
            self.assertIsNotNone(window.sam_thread)
            self.assertIsNotNone(window.sam_worker.model)
            self.assertIsNotNone(window.engine.locator)
            self.assertIsNotNone(window.engine.parts_model)
            self.assertEqual(window.engine.ensure_locator_loaded_calls, 1)
            self.assertEqual(window.engine.ensure_parts_model_loaded_calls, 1)
            window._show_start_center()
            self.assertIsNotNone(window.sam_worker)
            self.assertIsNotNone(window.sam_thread)
            self.assertTrue(window.sam_thread.isRunning())
            self.assertIsNotNone(window.engine.locator)
            self.assertIsNotNone(window.engine.parts_model)
        finally:
            window.deleteLater()

    def test_mask_swatch_changes_only_appearance(self):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QColor
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QColorDialog
        window = self._make_window()
        try:
            window.enter_image_workflow()
            window.show()
            self.app.processEvents()
            tree = window.part_list
            item = tree.currentItem()
            name = window._part_item_name(item)
            index = tree.currentIndex()
            pos = tree.itemDelegate().swatch_rect(tree, index).center()
            self.assertIs(tree.itemAt(pos), item)
            window.canvas.temp_points = [[1, 1], [10, 10]]
            with patch.object(QColorDialog, "getColor", return_value=QColor("#ff1034")) as pick:
                QTest.mouseClick(tree.viewport(), Qt.LeftButton, pos=pos)
                pick.assert_called_once()
            self.assertEqual(window.canvas.mask_colors, {name: "#ff1034"})
            self.assertEqual(item.icon(0).pixmap(16).toImage().pixelColor(8, 8).name(), "#ff1034")
            self.assertTrue(window.project_save_pending)
            with patch.object(QColorDialog, "getColor", return_value=QColor()):
                QTest.mouseClick(tree.viewport(), Qt.LeftButton, pos=pos)
            self.assertEqual(window.canvas.mask_colors, {name: "#ff1034"})
            window._apply_mask_color(name, None)
            self.assertEqual(window.canvas.mask_colors, {})
            self.assertEqual(window.canvas.temp_points, [[1, 1], [10, 10]])
        finally:
            window.hide()
            window.deleteLater()

    def test_floating_agent_keeps_workbench_and_live_panel(self):
        window = self._make_window()
        try:
            floating = window.agent_float
            panel = window.agent_panel
            home = panel.parentWidget()
            calls = []
            panel.start_dashboard = lambda: calls.append("start")
            panel.stop_dashboard = lambda: calls.append("stop")
            panel.browser_mode = False
            panel._send_context_prompt = lambda prompt: calls.append("context")
            self.assertFalse(floating.action.isEnabled())
            window.enter_image_workflow()
            self.assertTrue(floating.action.isEnabled())
            floating.launcher.click()
            self.assertEqual(calls, ["start"])
            self.assertIs(window.tabs.currentWidget(), window.workbench_widget)
            self.assertIs(panel.parentWidget(), floating)
            self.assertTrue(floating.isVisible())
            panel.is_running = lambda: True
            panel._set_running_state("running")
            floating.context.click()
            self.assertEqual(calls, ["start", "context"])
            self.assertEqual(panel._context["source_workbench"], "labeling")
            expanded = floating.size()
            floating.fold.click()
            self.assertLess(floating.height(), 100)
            self.assertTrue(floating.takeover.isEnabled())
            with patch.object(panel, "_dashboard_json_request", return_value={"mode": "takeover"}) as api:
                floating.takeover.click()
                api.assert_called_once_with("/api/computer/control", {"action": "takeover"})
            floating.action.trigger()
            self.assertEqual(floating.size(), expanded)
            floating.close()
            self.assertIs(panel.parentWidget(), home)
            self.assertEqual(calls, ["start", "context"])
            window.btn_agent_from_workbench.click()
            self.assertIs(panel.parentWidget(), floating)
            self.assertEqual(window.active_project_kind, "image")
            floating.fold.click()
            window._show_start_center()
            self.assertFalse(floating.isVisible())
            self.assertIs(panel.parentWidget(), home)
            self.assertEqual(calls, ["start", "context", "context"])
        finally:
            window.agent_float.close()
            window.deleteLater()

    def test_floating_agent_follows_material_tab_and_preserves_tif_view(self):
        window = self._make_window()
        try:
            window.agent_panel.start_dashboard = lambda: None
            window.open_pdf_evidence_tools()
            window.open_agent_from_context()
            self.assertIs(window.tabs.currentWidget(), window.pdf_widget)
            self.assertTrue(window.agent_float.isVisible())
            window.tabs.setCurrentWidget(window.start_center_widget)
            self.assertFalse(window.agent_float.isVisible())
            window.tif_workflow_enabled = True
            window.enter_tif_workflow()
            with patch.object(window.tif_workbench, "prepare_for_agent_panel") as reset:
                window.open_agent_from_context()
                reset.assert_not_called()
            self.assertIs(window.tabs.currentWidget(), window.tif_workbench)
            self.assertTrue(window.agent_float.isVisible())
        finally:
            window.agent_float.close()
            window.deleteLater()

    def test_agent_takeover_shortcut_works_outside_chat(self):
        window = self._make_window()
        try:
            panel = window.agent_panel
            requests = []
            panel._dashboard_json_request = lambda path, payload: (
                requests.append((path, payload)) or {"mode": "takeover"}
            )
            self.assertEqual(window.agent_takeover.shortcut().toString(), "Ctrl+Shift+F12")
            self.assertFalse(window.agent_takeover.isEnabled())
            panel.running_state_changed.emit("running")
            window.agent_takeover.trigger()
            panel.running_state_changed.emit("stopped")
            self.assertFalse(window.agent_takeover.isEnabled())
            self.assertEqual(requests, [("/api/computer/control", {"action": "takeover"})])
            if panel.ant_code_runtime != "wsl":
                self.assertEqual(panel._dashboard_environment()["TAXAMASK_HOST_PID"], str(os.getpid()))
        finally:
            window.deleteLater()

    def test_agent_panel_embeds_ant_code_dashboard_controls(self):
        window = self._make_window()
        try:
            self.assertEqual(window.agent_panel.workspace_dir, str(PROJECT_ROOT))
            self.assertTrue(window.agent_panel.ant_code_root.endswith(os.path.join("vendor", "ant-code")))
            self.assertIsNotNone(window.agent_panel.node_executable)
            self.assertIsNotNone(window.agent_panel.ant_code_dashboard_entry)
            self.assertIn(
                os.path.basename(window.agent_panel.ant_code_dashboard_entry),
                {"dashboard-embed.ts", "index.ts", "index.js"},
            )
            self.assertTrue(window.agent_panel.ant_code_config_path.endswith(os.path.join("AntSleap", "config", "taxamask_ant_code.config.json")))
            command = window.agent_panel._dashboard_command()
            self.assertEqual(command[0], window.agent_panel.node_executable)
            self.assertIn("--experimental-strip-types", command)
            self.assertIn(window.agent_panel.ant_code_dashboard_entry, command)
            entry_index = command.index(window.agent_panel.ant_code_dashboard_entry)
            if window.agent_panel._dashboard_entry_uses_index(window.agent_panel.ant_code_dashboard_entry):
                self.assertEqual(command[entry_index + 1], "dashboard")
            self.assertIn("--project", command)
            self.assertIn(str(PROJECT_ROOT), command)
            env = window.agent_panel._dashboard_environment()
            self.assertEqual(env["LAB_AGENT_PACKAGE_ROOT"], window.agent_panel.ant_code_root)
            self.assertEqual(env["LAB_AGENT_CONFIG"], window.agent_panel.ant_code_config_path)
            self.assertTrue(env.get("NODE_COMPILE_CACHE"))
            window.agent_panel.set_theme("light")
            css = window.agent_panel._web_embed_style_source()
            script = window.agent_panel._web_bootstrap_source()
            self.assertEqual(css, "")
            self.assertIn('const taxamaskTheme = "native"', script)
            self.assertIn("colorScheme", script)
            self.assertNotIn(".taxamask-embed * {", css)
            self.assertIsNotNone(window.agent_panel.findChild(main_module.QWidget, "taxamaskAgentStack"))
            self.assertEqual(window.agent_panel.fallback_logo.text(), "TaxaMask")
            self.assertIsNotNone(window.agent_panel.fallback_mark.pixmap())
            self.assertFalse(window.agent_panel.fallback_detail.isVisible())
            self.assertFalse(window.agent_panel.is_running())
        finally:
            window.deleteLater()

    def test_agent_panel_uses_source_dashboard_not_distributed_exe(self):
        panel = main_module.TaxaMaskAgentPanel(
            "en",
            workspace_dir=str(PROJECT_ROOT),
            ant_code_executable=r"C:\legacy\ant-code.exe",
        )
        try:
            command = panel._dashboard_command()
            self.assertEqual(command[0], panel.node_executable)
            self.assertIn("--experimental-strip-types", command)
            self.assertIn(panel.ant_code_dashboard_entry, command)
            entry_index = command.index(panel.ant_code_dashboard_entry)
            if panel._dashboard_entry_uses_index(panel.ant_code_dashboard_entry):
                self.assertEqual(command[entry_index + 1], "dashboard")
            self.assertNotIn(r"C:\legacy\ant-code.exe", command)
        finally:
            panel.deleteLater()

    def test_agent_panel_defers_embedded_webview_until_dashboard_load(self):
        with patch.dict(os.environ, {"TAXAMASK_ANTCODE_BROWSER_MODE": "0"}, clear=False):
            panel = main_module.TaxaMaskAgentPanel("en", workspace_dir=str(PROJECT_ROOT))
        try:
            self.assertFalse(panel.browser_mode)
            self.assertIsNone(panel.web_view)
            self.assertIsNotNone(panel.findChild(main_module.QWidget, "taxamaskAgentStack"))
            self.assertFalse(panel.fallback_detail.isVisible())
        finally:
            panel.deleteLater()

    def test_agent_panel_creates_embedded_webview_on_load(self):
        with patch.dict(os.environ, {"TAXAMASK_ANTCODE_BROWSER_MODE": "0"}, clear=False):
            panel = main_module.TaxaMaskAgentPanel("en", workspace_dir=str(PROJECT_ROOT))
        try:
            created = []

            class FakePage:
                def scripts(self):
                    class Scripts:
                        def insert(self, _script):
                            return None

                    return Scripts()

                def runJavaScript(self, *_args, **_kwargs):
                    return None

                def setBackgroundColor(self, _color):
                    return None

            class FakeLoadFinished:
                def connect(self, _callback):
                    return None

            class FakeWebView(main_module.QWidget):
                def __init__(self):
                    super().__init__()
                    created.append("webview")
                    self.loadFinished = FakeLoadFinished()
                    self.loaded_url = None

                def setPage(self, _page):
                    return None

                def page(self):
                    return FakePage()

                def load(self, url):
                    self.loaded_url = url

            with patch("AntSleap.ui.taxamask_agent_panel._load_qtwebengine_classes", return_value=True), \
                 patch("AntSleap.ui.taxamask_agent_panel.QWebEngineView", FakeWebView), \
                 patch("AntSleap.ui.taxamask_agent_panel.QWebEngineProfile", None), \
                 patch("AntSleap.ui.taxamask_agent_panel.QWebEngineScript", None):
                panel.dashboard_url = "http://127.0.0.1:7410"
                panel._load_dashboard()

            self.assertEqual(created, ["webview"])
            self.assertIsNotNone(panel.web_view)
            self.assertIn("127.0.0.1:7410", panel.web_view.loaded_url.toString())
            self.assertEqual(panel.stack.currentWidget(), panel.fallback)
            panel._on_web_load_finished(True)
            self.assertEqual(panel.stack.currentWidget(), panel.web_view)
        finally:
            panel.deleteLater()

    def test_agent_panel_disposes_web_profile_after_its_view(self):
        panel = main_module.TaxaMaskAgentPanel("en", workspace_dir=str(PROJECT_ROOT))
        events = []

        class FakeProfile:
            class HttpCacheType:
                NoCache = "no-cache"

            def __init__(self, parent):
                self.parent = parent

            def setPersistentStoragePath(self, _path):
                return None

            def setCachePath(self, _path):
                return None

            def setHttpCacheType(self, _value):
                return None

            def clearHttpCache(self):
                return None

            def deleteLater(self):
                events.append("profile")

        class FakePage:
            def __init__(self, _panel, profile=None, parent=None):
                self.profile = profile
                self.parent = parent

        class FakeView:
            def __init__(self):
                self.assigned_page = None

            def setPage(self, page):
                self.assigned_page = page

            def stop(self):
                events.append("stop")

            def deleteLater(self):
                events.append("view")

        try:
            panel.web_view = FakeView()
            with patch("AntSleap.ui.taxamask_agent_panel.QWebEngineProfile", FakeProfile):
                self.assertTrue(panel._configure_web_profile(FakePage))

            profile = panel._web_profile
            self.assertIs(profile.parent, panel)
            self.assertIs(panel.web_view.assigned_page.profile, profile)
            panel._dispose_web_view()

            self.assertLess(events.index("view"), events.index("profile"))
            self.assertIsNone(panel.web_view)
            self.assertIsNone(panel._web_profile)
        finally:
            panel._cleanup_web_profile_storage()
            panel.deleteLater()

    def test_qtwebengine_software_mode_disables_agent_gpu_logging(self):
        flags = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
        self.assertIn("--disable-gpu", flags)
        self.assertIn("--disable-gpu-compositing", flags)
        self.assertIn("--disable-accelerated-2d-canvas", flags)
        self.assertIn("--disable-es3-gl-context", flags)
        self.assertIn("--disable-es3-apis", flags)
        self.assertIn("--disable-webgl", flags)
        self.assertIn("--disable-3d-apis", flags)
        self.assertIn("--disable-logging", flags)
        self.assertIn("--log-level=3", flags)

    @unittest.skipUnless(sys.platform == "win32", "WSL dashboard launch is Windows-only")
    def test_agent_panel_can_launch_dashboard_through_wsl(self):
        with patch.dict(
            os.environ,
            {
                "TAXAMASK_ANTCODE_RUNTIME": "wsl",
                "TAXAMASK_WSL_DISTRO": "Ubuntu",
            },
            clear=False,
        ), patch("AntSleap.ui.taxamask_agent_panel.sys.platform", "win32"), \
             patch("AntSleap.ui.taxamask_agent_panel.shutil.which", return_value=r"C:\Windows\System32\wsl.exe"):
            panel = main_module.TaxaMaskAgentPanel("en", workspace_dir=str(PROJECT_ROOT))
        try:
            panel.port = 7410
            panel.ant_code_dashboard_entry = str(PROJECT_ROOT / "vendor" / "ant-code" / "src" / "cli" / "index.ts")
            with patch.object(panel, "_wslpath", side_effect=lambda value: "/mnt/c/" + str(value)[3:].replace("\\", "/")):
                command = panel._dashboard_command()

            self.assertEqual(command[:4], [r"C:\Windows\System32\wsl.exe", "-d", "Ubuntu", "--exec"])
            wsl_project = "/mnt/c/" + str(PROJECT_ROOT)[3:].replace("\\", "/")
            self.assertIn(f"LAB_AGENT_PACKAGE_ROOT={wsl_project}/vendor/ant-code", command)
            self.assertIn(f"LAB_AGENT_CONFIG={wsl_project}/AntSleap/config/taxamask_ant_code.config.json", command)
            self.assertIn("--experimental-strip-types", command)
            self.assertIn(f"{wsl_project}/vendor/ant-code/src/cli/dashboard-embed.ts", command)
            self.assertNotIn("dashboard", command)
            project_index = command.index("--project")
            self.assertEqual(command[project_index + 1], wsl_project)
        finally:
            panel.deleteLater()

    def test_agent_panel_windows_path_fallback_converts_to_wsl_mount(self):
        with patch.dict(os.environ, {"TAXAMASK_ANTCODE_RUNTIME": "wsl"}, clear=False), \
             patch("AntSleap.ui.taxamask_agent_panel.sys.platform", "win32"), \
             patch("AntSleap.ui.taxamask_agent_panel.shutil.which", return_value=r"C:\Windows\System32\wsl.exe"):
            panel = main_module.TaxaMaskAgentPanel("en", workspace_dir=r"D:\lab data\TaxaMask")
        try:
            self.assertEqual(
                panel._fallback_windows_to_wsl_path(r"D:\lab data\TaxaMask"),
                "/mnt/d/lab data/TaxaMask",
            )
            self.assertEqual(
                panel._fallback_windows_to_wsl_path(r"\\wsl.localhost\Ubuntu\home\lab\TaxaMask"),
                "/home/lab/TaxaMask",
            )
        finally:
            panel.deleteLater()

    def test_agent_panel_uses_browser_mode_on_linux(self):
        with patch.dict(os.environ, {}, clear=True), \
             patch("AntSleap.ui.taxamask_agent_panel.sys.platform", "linux"):
            panel = main_module.TaxaMaskAgentPanel("en", workspace_dir=str(PROJECT_ROOT))
        try:
            self.assertTrue(panel.browser_mode)
            self.assertIsNone(panel.web_view)
            self.assertIn("Browser mode is active", panel.fallback_detail.text())
        finally:
            panel.deleteLater()

    def test_agent_panel_uses_browser_mode_on_macos(self):
        with patch.dict(os.environ, {}, clear=True), \
             patch("AntSleap.ui.taxamask_agent_panel.sys.platform", "darwin"):
            panel = main_module.TaxaMaskAgentPanel("en", workspace_dir=str(PROJECT_ROOT))
        try:
            self.assertTrue(panel.browser_mode)
            self.assertIsNone(panel.web_view)
            self.assertIn("Browser mode is active", panel.fallback_detail.text())
        finally:
            panel.deleteLater()

    def test_agent_panel_ready_opens_browser_in_browser_mode(self):
        panel = main_module.TaxaMaskAgentPanel("en", workspace_dir=str(PROJECT_ROOT))
        try:
            opened = []
            panel.browser_mode = True
            panel.dashboard_url = "http://127.0.0.1:7410"
            panel._prepare_dashboard_load = lambda reset=False: None
            panel._open_dashboard_with_platform_browser = lambda: opened.append(panel.dashboard_url) or True

            panel._on_dashboard_ready()

            self.assertEqual(opened, ["http://127.0.0.1:7410"])
        finally:
            panel.deleteLater()

    def test_agent_panel_browser_mode_copies_context_to_clipboard(self):
        panel = main_module.TaxaMaskAgentPanel("en", workspace_dir=str(PROJECT_ROOT))
        try:
            opened = []
            panel.browser_mode = True
            panel.dashboard_url = "http://127.0.0.1:7410"
            panel.process = type("Process", (), {"poll": lambda self: None})()
            panel.open_dashboard_in_browser = lambda: opened.append(panel.dashboard_url)

            panel.set_context(
                {
                    "source_workbench": "Image workbench",
                    "active_image_path": "sample.png",
                    "suggested_agent_action": "Help inspect this image.",
                },
                announce=True,
            )

            copied = QApplication.clipboard().text()
            self.assertIn("Image workbench", copied)
            self.assertIn("sample.png", copied)
            self.assertEqual(opened, ["http://127.0.0.1:7410"])
            self.assertEqual(panel._pending_context_prompt, "")
            self.assertIn("clipboard", panel.status_text())
            self.assertIn("clipboard", panel.fallback_detail.text())
        finally:
            panel.deleteLater()

    def test_agent_panel_resets_browser_open_marker_on_stop(self):
        panel = main_module.TaxaMaskAgentPanel("en", workspace_dir=str(PROJECT_ROOT))
        try:
            panel.browser_mode = True
            panel.dashboard_url = "http://127.0.0.1:7410"
            panel._browser_opened_for_url = panel.dashboard_url
            with patch.object(panel, "_request_dashboard_shutdown", lambda: None), \
                 patch.object(panel, "_cleanup_owned_dashboard_processes", lambda: None):
                panel.stop_dashboard()
            self.assertEqual(panel._browser_opened_for_url, "")
            self.assertEqual(panel.running_state(), "stopped")
        finally:
            panel.deleteLater()

    def test_agent_panel_reports_running_state_transitions(self):
        panel = main_module.TaxaMaskAgentPanel("en", workspace_dir=str(PROJECT_ROOT))
        try:
            states = []
            panel.running_state_changed.connect(states.append)
            panel._set_running_state("starting")
            panel._set_running_state("running")
            panel._set_running_state("stopping")
            panel._set_running_state("error")
            self.assertEqual(states, ["starting", "running", "stopping", "error"])
            self.assertEqual(panel.running_state(), "error")
        finally:
            panel.deleteLater()

    def test_start_center_agent_buttons_follow_running_state(self):
        window = self._make_window()
        try:
            self.assertTrue(window.btn_start_ant_code.isEnabled())
            self.assertFalse(window.btn_stop_ant_code.isEnabled())
            window._handle_agent_running_state_changed("starting")
            self.assertFalse(window.btn_start_ant_code.isEnabled())
            self.assertTrue(window.btn_stop_ant_code.isEnabled())
            self.assertIn("Starting", window.btn_start_ant_code.text())
            window._handle_agent_running_state_changed("running")
            self.assertTrue(window.btn_start_ant_code.isEnabled())
            self.assertTrue(window.btn_stop_ant_code.isEnabled())
            self.assertEqual(window.btn_start_ant_code.text(), "Reload Ant-Code")
            window._handle_agent_running_state_changed("stopping")
            self.assertFalse(window.btn_start_ant_code.isEnabled())
            self.assertFalse(window.btn_stop_ant_code.isEnabled())
            window._handle_agent_running_state_changed("error")
            self.assertTrue(window.btn_start_ant_code.isEnabled())
            self.assertFalse(window.btn_stop_ant_code.isEnabled())
            window._handle_agent_running_state_changed("running")
            window.change_language("zh")
            self.assertEqual(window.btn_start_ant_code.text(), "重新加载 Ant-Code")
            self.assertEqual(window.btn_stop_ant_code.text(), "停止 Ant-Code")
        finally:
            window.deleteLater()

    def test_start_center_error_keeps_stop_available_for_live_agent(self):
        window = self._make_window()
        try:
            window.agent_panel.process = type("Process", (), {"poll": lambda self: None})()
            window._handle_agent_running_state_changed("error")
            self.assertTrue(window.btn_start_ant_code.isEnabled())
            self.assertTrue(window.btn_stop_ant_code.isEnabled())
        finally:
            window.agent_panel.process = None
            window.deleteLater()

    def test_agent_panel_rechecks_health_before_marking_live_process_running(self):
        panel = main_module.TaxaMaskAgentPanel("en", workspace_dir=str(PROJECT_ROOT))
        try:
            panel.process = type("Process", (), {"poll": lambda self: None})()
            panel.dashboard_url = "http://127.0.0.1:7410"
            panel._set_running_state("error")
            panel.start_dashboard()
            self.assertEqual(panel.running_state(), "starting")
            from AntSleap.ui.taxamask_agent_panel import DASHBOARD_HEALTH_ATTEMPTS
            self.assertEqual(panel._health_checks_remaining, DASHBOARD_HEALTH_ATTEMPTS)
            self.assertTrue(panel.health_timer.isActive())
        finally:
            panel.health_timer.stop()
            panel.process = None
            panel.deleteLater()

    def test_agent_panel_ignores_start_while_already_starting(self):
        panel = main_module.TaxaMaskAgentPanel("en", workspace_dir=str(PROJECT_ROOT))
        try:
            panel.process = type("Process", (), {"poll": lambda self: None})()
            panel._set_running_state("starting")
            called = []
            panel._prepare_dashboard_load = lambda **_kwargs: called.append("load")
            panel.start_dashboard()
            self.assertEqual(called, [])
            self.assertEqual(panel.running_state(), "starting")
        finally:
            panel.process = None
            panel.deleteLater()

    def test_agent_panel_start_timeout_explains_wait_instead_of_raw_timeout(self):
        panel = main_module.TaxaMaskAgentPanel("zh", workspace_dir=str(PROJECT_ROOT))
        try:
            panel.process = type("Process", (), {"poll": lambda self: None})()
            panel._set_running_state("starting")
            panel._health_checks_remaining = 0
            panel._health_started_at = time.monotonic() - 40
            panel._last_health_error = "dashboard port not listening yet"
            panel._poll_dashboard_ready()
            self.assertEqual(panel.running_state(), "error")
            self.assertNotEqual(panel._preflight_error, "timeout")
            self.assertIn("启动超时", panel._preflight_error)
            self.assertIn("dashboard port not listening yet", panel._preflight_error)
            self.assertIn("启动超时", panel.status_text())
        finally:
            panel.health_timer.stop()
            panel.process = None
            panel.deleteLater()

    def test_agent_panel_fallback_buttons_use_chinese_labels(self):
        panel = main_module.TaxaMaskAgentPanel("zh", workspace_dir=str(PROJECT_ROOT))
        try:
            panel.browser_mode = True
            panel.dashboard_url = "http://127.0.0.1:7410"
            panel._last_context_prompt = "taxamask-context"
            panel._preflight_error = "bootstrap-error"
            panel._update_fallback()
            self.assertEqual(panel.btn_open_dashboard_in_browser.text(), "浏览器打开")
            self.assertEqual(panel.btn_copy_agent_context_again.text(), "再次复制 Agent 上下文")
            self.assertEqual(panel.btn_reload_dashboard.text(), "重新加载")
            self.assertEqual(panel.fallback_url_label.text(), "http://127.0.0.1:7410")
            self.assertFalse(panel.btn_open_dashboard_in_browser.isHidden())
            self.assertFalse(panel.btn_copy_agent_context_again.isHidden())
            self.assertFalse(panel.btn_reload_dashboard.isHidden())
            self.assertIn("当前为浏览器模式", panel.fallback_detail.text())
        finally:
            panel.deleteLater()

    def test_agent_panel_preflights_before_loading_webview(self):
        window = self._make_window()
        try:
            panel = window.agent_panel
            events = []
            panel.browser_mode = False
            panel._ensure_web_view = lambda: True
            panel.dashboard_url = "http://127.0.0.1:7410"
            panel.process = type("Process", (), {"poll": lambda self: None})()
            panel._preflight_dashboard = lambda report_error=False: events.append(("preflight", report_error)) or True
            panel._load_dashboard = lambda: events.append(("load", None))

            with patch("AntSleap.ui.taxamask_agent_panel.QTimer.singleShot", lambda _ms, callback: callback()):
                panel.start_dashboard()

            self.assertEqual(events, [("preflight", False), ("load", None)])
            self.assertEqual(panel._preflight_checks_remaining, 6)
        finally:
            window.deleteLater()

    def test_agent_panel_preflight_uses_dashboard_cookie_and_csrf(self):
        requests = []

        class DashboardAuthHandler(BaseHTTPRequestHandler):
            def log_message(self, _format, *_args):
                return

            def _send_json(self, payload, status=200, cookies=False):
                body = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                if cookies:
                    port = self.server.server_port
                    self.send_header("set-cookie", f"antcode_dashboard_session_{port}=session-token; Path=/; HttpOnly; SameSite=Strict")
                    self.send_header("set-cookie", f"antcode_dashboard_csrf_{port}=csrf-token; Path=/; SameSite=Strict")
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _authorized(self, mutation=False):
                cookie = self.headers.get("cookie", "")
                if "session-token" not in cookie or "csrf-token" not in cookie:
                    return False
                return not mutation or self.headers.get("x-antcode-csrf-token") == "csrf-token"

            def do_GET(self):
                requests.append(("GET", self.path, self.headers.get("cookie", ""), ""))
                if self.path == "/":
                    self._send_json({"ok": True}, cookies=True)
                elif not self._authorized():
                    self._send_json({"ok": False, "error": "unauthorized"}, status=401)
                elif self.path == "/api/status":
                    self._send_json({"ok": True, "cwd": str(PROJECT_ROOT)})
                elif self.path == "/api/sessions":
                    self._send_json({"ok": True, "sessions": []})
                else:
                    self._send_json({"ok": False}, status=404)

            def do_POST(self):
                requests.append((
                    "POST",
                    self.path,
                    self.headers.get("cookie", ""),
                    self.headers.get("x-antcode-csrf-token", ""),
                ))
                if not self._authorized(mutation=True):
                    self._send_json({"ok": False, "error": "csrf"}, status=403)
                elif self.path == "/api/trust":
                    self._send_json({"ok": True, "trust": {"trusted": True}})
                elif self.path == "/api/shutdown":
                    self._send_json({"ok": True})
                else:
                    self._send_json({"ok": False}, status=404)

        server = ThreadingHTTPServer(("127.0.0.1", 0), DashboardAuthHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        window = self._make_window()
        try:
            panel = window.agent_panel
            panel.port = server.server_port
            panel.dashboard_url = f"http://127.0.0.1:{server.server_port}"
            panel.process = type("Process", (), {"poll": lambda self: None})()
            panel._reset_dashboard_http_session()

            ready_events = []
            panel._on_dashboard_ready = lambda: ready_events.append("ready")
            panel._health_checks_remaining = 2
            panel._poll_dashboard_ready()

            self.assertEqual(ready_events, ["ready"])
            self.assertEqual([item[1] for item in requests], ["/", "/api/status"])

            requests.clear()
            panel._reset_dashboard_http_session()
            self.assertTrue(panel._preflight_dashboard())
            panel._request_dashboard_shutdown()

            self.assertEqual([item[1] for item in requests[:4]], ["/", "/api/status", "/api/trust", "/api/sessions"])
            mutation_requests = [item for item in requests if item[0] == "POST"]
            self.assertEqual([item[1] for item in mutation_requests], ["/api/trust", "/api/shutdown"])
            self.assertTrue(all("session-token" in item[2] for item in mutation_requests))
            self.assertTrue(all(item[3] == "csrf-token" for item in mutation_requests))
        finally:
            window.deleteLater()
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_agent_panel_post_load_script_reconciles_embedded_trust(self):
        window = self._make_window()
        try:
            script = window.agent_panel._web_post_load_source()

            self.assertIn("button[data-action=\"trust\"]", script)
            self.assertIn("trustButton.click()", script)
            self.assertIn("postTrust", script)
            self.assertIn("x-antcode-csrf-token", script)
            self.assertIn("__taxamaskAgentTrustReloaded", script)
            self.assertIn("['待信任', 'Trust required'].includes(sendText)", script)
        finally:
            window.deleteLater()

    def test_agent_panel_post_load_script_tracks_ant_code_1_3_labels(self):
        window = self._make_window()
        try:
            window.agent_panel.set_language("en")
            script = window.agent_panel._web_post_load_source()

            self.assertIn('"中断": "Interrupt"', script)
            self.assertIn('"当前项目配置": "Current project configuration"', script)
            self.assertIn("Active sources: gateway from", script)
            self.assertIn(".model-config-note > div", script)
        finally:
            window.deleteLater()

    def test_agent_panel_post_load_script_guards_idempotent_text_writes(self):
        window = self._make_window()
        try:
            script = window.agent_panel._web_post_load_source()

            self.assertIn("if (!taxamaskText.translatePatterns) return trimmed;", script)
            self.assertIn("if (translated === trimmed) return;", script)
            self.assertIn("if (node.textContent !== next) node.textContent = next;", script)
            self.assertNotIn("raw.replace(raw.trim(), translated)", script)
            defaults_start = script.index("const applyTaxaMaskDefaults")
            defaults_end = script.index("const trustPending")
            self.assertNotIn(".textContent =", script[defaults_start:defaults_end])
        finally:
            window.deleteLater()

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for the injected JavaScript regression test")
    def test_agent_panel_post_load_translation_helpers_are_idempotent(self):
        window = self._make_window()
        try:
            script = window.agent_panel._web_post_load_source()
            helper_start = script.index("const translateTextValue")
            helper_end = script.index("const applyTaxaMaskDefaults")
            helper_source = script[helper_start:helper_end]
            probe = (
                "const taxamaskText = {textMap: {}, translatePatterns: false};\n"
                "const Node = {TEXT_NODE: 3};\n"
                + helper_source
                + """
const originalValues = [
  ' 文本',
  ' 视觉',
  ' thinking',
  ' 保存后切换到这个模型',
  ' 保存后同步子智能体',
];
const values = [...originalValues];
const writes = originalValues.map(() => 0);
const labels = originalValues.map((_value, index) => ({
  childNodes: [{
    nodeType: Node.TEXT_NODE,
    get nodeValue() { return values[index]; },
    set nodeValue(next) { writes[index] += 1; values[index] = next; },
  }],
}));
for (let pass = 0; pass < 4; pass += 1) labels.forEach(translateDirectTextNodes);
const chinese = {values: [...values], writes: [...writes]};

taxamaskText.textMap = {
  '文本': 'Text',
  '视觉': 'Vision',
  'thinking': 'Thinking',
  '保存后切换到这个模型': 'Switch after saving',
  '保存后同步子智能体': 'Sync agents after saving',
};
for (let pass = 0; pass < 4; pass += 1) labels.forEach(translateDirectTextNodes);
const english = {values: [...values], writes: [...writes]};

let text = 'TaxaMask Agent';
let textWrites = 0;
const textNode = {
  get textContent() { return text; },
  set textContent(next) { textWrites += 1; text = next; },
};
setTextIfChanged(textNode, 'TaxaMask Agent');
setTextIfChanged(textNode, 'Updated');
setTextIfChanged(textNode, 'Updated');
console.log(JSON.stringify({chinese, english, text, textWrites}));
"""
            )
            result = subprocess.run(
                [
                    shutil.which("node"),
                    "--max-old-space-size=64",
                    "--input-type=module",
                    "--eval",
                    probe,
                ],
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=5,
            )

            self.assertEqual(
                json.loads(result.stdout),
                {
                    "chinese": {
                        "values": [
                            " 文本",
                            " 视觉",
                            " thinking",
                            " 保存后切换到这个模型",
                            " 保存后同步子智能体",
                        ],
                        "writes": [0, 0, 0, 0, 0],
                    },
                    "english": {
                        "values": [
                            " Text",
                            " Vision",
                            " Thinking",
                            " Switch after saving",
                            " Sync agents after saving",
                        ],
                        "writes": [1, 1, 1, 1, 1],
                    },
                    "text": "Updated",
                    "textWrites": 1,
                },
            )
        finally:
            window.deleteLater()

    def test_agent_panel_embed_style_defers_to_dashboard_composer(self):
        window = self._make_window()
        try:
            # SmokeConfigManager simulates a previous Deep Space Neon installation.
            self.assertEqual(window.config.get("theme"), "dark")
            self.assertEqual(window.current_theme, "classic_dark")
            window.change_theme("light")
            self.assertEqual(window.config.get("theme"), "dark")
            self.assertEqual(window.current_theme, "classic_dark")
            self.assertEqual(window.agent_panel._embed_theme_name(), "native")
            self.assertIs(window.agent_float.panel, window.agent_panel)
            script = window.agent_panel._web_bootstrap_source()

            self.assertIn('classList.add("taxamask-embed")', script)
            self.assertIn('const taxamaskEmbedCss = ""', script)
            self.assertNotIn("radial-gradient", script)
            self.assertNotIn(".taxamask-embed .composer-shell", script)
            self.assertNotIn("#15191d", script)
            self.assertNotIn("min-height: 74px", script)
        finally:
            window.deleteLater()

    @patch.dict("AntSleap.ui.style.ENABLED_THEMES", {"light": "Light Mode"})
    def test_agent_panel_light_styles_if_reenabled(self):
        window = self._make_window()
        try:
            window.agent_panel.set_theme("light")
            css = window.agent_panel._web_embed_style_source()

            self.assertIn("#F5F8FC", css)
            self.assertIn("#FFFFFF", css)
            self.assertIn(".taxamask-embed .composer", css)
            self.assertIn("box-shadow: none !important", css)
            self.assertIn("color-scheme: light !important", css)
            self.assertIn(".settings-field-row select", css)
            self.assertIn(".settings-field-stack textarea", css)
            self.assertIn("--scrollbar-track", css)
            self.assertIn(".taxamask-embed .composer-shell", css)
            self.assertIn(".taxamask-embed #prompt-input", css)
            self.assertIn(".taxamask-embed .tool-result", css)
            self.assertIn(".taxamask-embed .code-preview", css)
            self.assertIn(".taxamask-embed .draft-summary", css)
            self.assertIn(".taxamask-embed .activity-summary", css)
            self.assertIn(".taxamask-embed .transcript-jump", css)
            self.assertIn(".taxamask-embed .history-loader", css)
            self.assertIn(".taxamask-embed .transcript-unloaded", css)
            self.assertIn(".taxamask-embed .permission-confirm-panel", css)
            self.assertIn(".taxamask-embed .question-review-bar button", css)
            self.assertIn(".taxamask-embed .connection-status:hover", css)
            self.assertIn("background: #FFFFFF !important", css)
            self.assertIn("color: #102033 !important", css)
            self.assertIn("color: #08789F !important", css)
            self.assertIn("color: #5E718A !important", css)
            self.assertIn("color: #C81E1E !important", css)
            self.assertIn("#F2F6FB", css)
            self.assertIn(".taxamask-embed .progress-track", css)
            self.assertIn("scrollbar-color", css)
            self.assertIn("::-webkit-scrollbar-thumb", css)
            self.assertIn("#B9CADB", css)
            self.assertIn(".taxamask-embed .background-subagent-chip", css)
            self.assertIn(".taxamask-embed .live-subagent-row", css)
            self.assertIn(".taxamask-embed .question-choice", css)
            self.assertIn(".taxamask-embed .question-action-buttons button", css)
            self.assertIn(".taxamask-embed .approval-panel", css)
            self.assertIn(".taxamask-embed .model-config-card", css)
            self.assertIn(".taxamask-embed .workflow-strip", css)
            self.assertIn(".taxamask-embed .workflow-strip-meter", css)
            self.assertIn(".taxamask-embed .md-code-frame", css)
            self.assertIn(".taxamask-embed .md-code-bar", css)
            self.assertIn(".taxamask-embed .md-copy-code", css)
            self.assertNotIn("radial-gradient", css)
            self.assertNotIn("#15191d", css)
        finally:
            window.deleteLater()

    @patch.dict("AntSleap.ui.style.ENABLED_THEMES", {"dark": "Dark Mode (Deep Space Neon)"})
    def test_agent_panel_neon_styles_if_reenabled(self):
        window = self._make_window()
        try:
            window.agent_panel.set_theme("dark")
            css = window.agent_panel._web_embed_style_source()

            self.assertIn(".taxamask-embed .transcript-jump", css)
            self.assertIn(".taxamask-embed .history-loader", css)
            self.assertIn("color: #F4F8FF !important", css)
            self.assertIn("color: #8FAED4 !important", css)
        finally:
            window.deleteLater()

    def test_agent_panel_keeps_pending_prompt_until_insert_confirmed(self):
        window = self._make_window()
        try:
            panel = window.agent_panel
            starts = []

            class RetryTimer:
                def isActive(self):
                    return False

                def start(self, delay):
                    starts.append(delay)

            panel.prompt_retry_timer = RetryTimer()
            panel._pending_context_prompt = "现场信息 A"

            panel._queue_prompt_if_not_inserted("现场信息 A", False)

            self.assertEqual(panel._pending_context_prompt, "现场信息 A")
            self.assertEqual(panel._pending_prompt_attempts, 1)
            self.assertTrue(starts)

            panel._queue_prompt_if_not_inserted("现场信息 A", True)

            self.assertEqual(panel._pending_context_prompt, "")
            self.assertEqual(panel._pending_prompt_attempts, 0)
        finally:
            window.deleteLater()

    def test_agent_panel_ignores_stale_prompt_insert_callback(self):
        window = self._make_window()
        try:
            panel = window.agent_panel
            starts = []

            class RetryTimer:
                def isActive(self):
                    return False

                def start(self, delay):
                    starts.append(delay)

            panel.prompt_retry_timer = RetryTimer()
            panel._pending_context_prompt = "最新现场"

            panel._queue_prompt_if_not_inserted("旧现场", False)

            self.assertEqual(panel._pending_context_prompt, "最新现场")
            self.assertEqual(panel._pending_prompt_attempts, 0)
            self.assertEqual(starts, [])
        finally:
            window.deleteLater()

    def test_agent_panel_keeps_context_after_startup_json_warning(self):
        window = self._make_window()
        try:
            panel = window.agent_panel
            starts = []
            statuses = []

            class RetryTimer:
                def isActive(self):
                    return False

                def start(self, delay):
                    starts.append(delay)

            class RunningProcess:
                def poll(self):
                    return None

            panel.process = RunningProcess()
            panel.prompt_retry_timer = RetryTimer()
            panel._pending_context_prompt = "现场信息 B"
            panel._update_status_label = lambda text: statuses.append(text)

            panel._on_web_console_message(
                None,
                "Expected double-quoted property name in JSON at position 1048534 (line 21346 column 4)",
                21346,
                "qrc://embedded",
            )

            self.assertEqual(panel._pending_context_prompt, "现场信息 B")
            self.assertTrue(starts)
            self.assertIn("Starting Ant-Code Dashboard", statuses[-1])
            self.assertNotIn("Unable to start Ant-Code", statuses[-1])
        finally:
            window.deleteLater()

    def test_agent_panel_allows_extra_embed_ready_retries_for_pending_context(self):
        window = self._make_window()
        try:
            panel = window.agent_panel
            loads = []
            starts = []

            class RetryTimer:
                def isActive(self):
                    return False

                def start(self, delay):
                    starts.append(delay)

            class RunningProcess:
                def poll(self):
                    return None

            panel.process = RunningProcess()
            panel.web_view = object()
            panel.dashboard_url = "http://127.0.0.1:7410"
            panel.prompt_retry_timer = RetryTimer()
            panel._pending_context_prompt = "现场信息 C"
            panel._load_retries = 1
            panel._load_dashboard = lambda: loads.append("load")

            with patch.object(main_module.QTimer, "singleShot", lambda _ms, callback: callback()):
                panel._handle_embedded_page_ready(False)

            self.assertEqual(panel._pending_context_prompt, "现场信息 C")
            self.assertEqual(loads, ["load"])
            self.assertTrue(starts)
            self.assertEqual(panel._load_retries, 2)
        finally:
            window.deleteLater()

    def test_agent_panel_returns_to_fallback_when_embed_never_becomes_ready(self):
        window = self._make_window()
        try:
            panel = window.agent_panel
            statuses = []

            class RunningProcess:
                def poll(self):
                    return None

            panel.process = RunningProcess()
            fake_web_view = main_module.QWidget()
            panel.web_view = fake_web_view
            panel.dashboard_url = "http://127.0.0.1:7410"
            panel._load_retries = 4
            panel._pending_context_prompt = "现场信息 D"
            panel.stack.addWidget(fake_web_view)
            panel.stack.setCurrentWidget(fake_web_view)
            panel._update_status_label = lambda text: statuses.append(text)

            panel._handle_embedded_page_ready(False)

            self.assertEqual(panel.stack.currentWidget(), panel.fallback)
            self.assertIn("embedded page init failed", statuses[-1])
            self.assertIn("embedded page init failed", panel.fallback_detail.text())
        finally:
            window.deleteLater()

    def test_agent_panel_returns_to_fallback_when_web_load_fails(self):
        window = self._make_window()
        try:
            panel = window.agent_panel
            statuses = []
            fake_web_view = main_module.QWidget()
            panel.web_view = fake_web_view
            panel.stack.addWidget(fake_web_view)
            panel.stack.setCurrentWidget(fake_web_view)
            panel._update_status_label = lambda text: statuses.append(text)

            panel._on_web_load_finished(False)

            self.assertEqual(panel.stack.currentWidget(), panel.fallback)
            self.assertIn("embedded page load failed", statuses[-1])
            self.assertIn("embedded page load failed", panel.fallback_detail.text())
        finally:
            window.deleteLater()

    def test_agent_panel_stop_dashboard_terminates_process_tree(self):
        window = self._make_window()
        try:
            panel = window.agent_panel

            class RunningProcess:
                pid = 12345

                def poll(self):
                    return None

                def wait(self, timeout=None):
                    return 0

            panel.process = RunningProcess()
            panel._cleanup_owned_dashboard_processes = lambda: None

            with patch("AntSleap.ui.taxamask_agent_panel.sys.platform", "win32"), \
                 patch("AntSleap.ui.taxamask_agent_panel.subprocess.run") as run_mock:
                panel.stop_dashboard()

            run_mock.assert_called_once()
            self.assertEqual(run_mock.call_args.args[0][:4], ["taskkill", "/PID", "12345", "/T"])
            self.assertIn("/F", run_mock.call_args.args[0])
            self.assertIsNone(panel.process)
            self.assertFalse(panel.dashboard_url)
        finally:
            window.deleteLater()

    def test_agent_panel_owned_dashboard_matching_is_project_scoped(self):
        window = self._make_window()
        try:
            panel = window.agent_panel
            project = panel.workspace_dir
            dashboard = panel.ant_code_dashboard_entry
            self.assertTrue(panel._is_owned_dashboard_process(
                f'"C:\\Program Files\\nodejs\\node.exe" "{dashboard}" dashboard --project "{project}" --port 7410 --no-open',
                "node.exe",
            ))
            self.assertTrue(panel._is_owned_dashboard_process(
                f'"C:\\Program Files\\nodejs\\node.exe" --experimental-strip-types "{dashboard}" --project "{project}" --port 7410 --no-open',
                "node.exe",
            ))
            self.assertTrue(panel._is_owned_dashboard_process(
                f'C:\\tools\\ant-code.exe dashboard --project "{project}" --port 7411 --no-open',
                "ant-code.exe",
            ))
            self.assertFalse(panel._is_owned_dashboard_process(
                '"C:\\Program Files\\nodejs\\node.exe" C:\\other\\dashboard.js --project C:\\other --port 7410',
                "node.exe",
            ))
            self.assertFalse(panel._is_owned_dashboard_process(
                f'"C:\\Program Files\\nodejs\\node.exe" C:\\scripts\\server.js --project "{project}"',
                "node.exe",
            ))
        finally:
            window.deleteLater()

    def test_agent_panel_blocks_invalid_active_project_json(self):
        window = self._make_window()
        try:
            bad_project = self.project_dir / "active_project.json"
            bad_project.write_text('{"name": "broken", bad: true}', encoding="utf-8")
            panel = window.agent_panel
            panel._project_display = str(bad_project)

            error = panel._dashboard_json_health_error()

            self.assertIn("Active project JSON check failed", error)
            self.assertIn("active_project.json", error)
            self.assertIn("line 1", error)
        finally:
            window.deleteLater()

    def test_agent_panel_warns_but_does_not_block_unselected_workspace_json(self):
        window = self._make_window()
        try:
            valid_project = self.project_dir / "current_project.json"
            valid_project.write_text('{"name": "valid"}', encoding="utf-8")
            backup = self.project_dir / "old_backup.json"
            backup.write_text('{"name": "backup", bad: true}', encoding="utf-8")
            panel = window.agent_panel
            panel.workspace_dir = str(self.project_dir)
            panel._project_display = str(valid_project)
            panel._context = {}

            self.assertEqual(panel._dashboard_json_health_error(), "")
            warning = panel._dashboard_workspace_json_warning()

            self.assertIn("Workspace contains an invalid JSON file", warning)
            self.assertIn("old_backup.json", warning)
        finally:
            window.deleteLater()

    def test_review_action_tracks_the_active_page_and_advances_only_when_enabled(self):
        from PIL import Image
        from AntSleap.core.training_truth import resolve_part_training_trust
        from PySide6.QtCore import Qt

        window = self._make_window()
        try:
            window.refresh_model_list = lambda: None
            window.ensure_sam_preloaded = lambda: None
            window.ensure_2d_stl_models_preloaded = lambda: None
            window.enter_image_workflow()
            project = window.project
            project.create_project("review", self.project_dir)
            project.project_data.update(taxonomy=["Head", "Eye"], locator_scope=["Head"])
            images = [str(self.project_dir / name) for name in ("a.png", "b.png")]
            for path, color in zip(images, ("green", "blue")):
                Image.new("RGB", (100, 80), color).save(path)
            project.add_images(images, save=False)
            project.set_cascade_route({"parent": "Head", "child": "Eye", "enabled": True}, save=False)
            for path in images:
                project.update_label(path, "Head", [[0, 1], [2, 64], [70, 45]], box=[0, 0, 90, 67], save=False)
                for key, x in (("Eye", 5), ("Eye::2.1", 40), ("Eye::2.2", 58)):
                    project.update_label(path, key, [[x, 10], [x+6, 17], [x+3, 30]], save=False,
                                         training_source="blink_expert", training_review_status="draft",
                                         training_accepted_via="")
            project.save_project()
            window.current_image = images[0]
            window.refresh_ui()
            window.show()
            self.app.processEvents()
            window._select_part_in_tree("Eye")
            for index, key in enumerate(("Eye", "Eye::2.1", "Eye::2.2")):
                window.instance_combo.setCurrentIndex(index)
                context = window._current_blink_context()
                self.assertEqual(context["selected_part"], key)
                self.assertEqual(context["child_part"], "Eye")
                self.assertTrue(context["route_entry"])
            window.tif_workflow_enabled = True
            for switch in (window.open_pdf_evidence_tools, window._show_start_center, window.enter_tif_workflow):
                switch()
                self.assertFalse(window.verify_current_action.isEnabled())
                window._verify_visible_image()
                self.assertFalse(resolve_part_training_trust(window._label_entry_for_image(images[0]), "Eye")["eligible"])
            window.enter_image_workflow()
            self.assertTrue(window.verify_current_action.isEnabled())
            self.assertFalse(window.advance_review_action.isChecked())
            window.advance_review_action.setChecked(True)
            window.verify_current_action.trigger()
            self.app.processEvents()
            self.assertTrue(resolve_part_training_trust(window._label_entry_for_image(images[0]), "Eye")["eligible"])
            self.assertTrue(Path(window.file_list.currentItem().data(Qt.UserRole)).samefile(images[1]))
            self.assertFalse(resolve_part_training_trust(window._label_entry_for_image(images[1]), "Eye")["eligible"])
        finally:
            window.hide()
            window.deleteLater()

    def test_instance_buttons_keep_classic_theme_from_cold_start_into_workbench(self):
        previous = self.app.property("activeTheme")
        self.addCleanup(self.app.setProperty, "activeTheme", previous)
        self.app.setProperty("activeTheme", None)
        window = self._make_window()
        try:
            window.ensure_2d_stl_models_preloaded = lambda: None
            window.ensure_sam_preloaded = lambda: None
            self.assertEqual(window.current_theme, "classic_dark")
            for stage in ("start", "workbench"):
                if stage == "workbench":
                    window.enter_image_workflow()
                with self.subTest(stage=stage):
                    for button in (window.btn_add_instance, window.btn_add_fragment):
                        css = button.styleSheet()
                        self.assertNotIn("qlineargradient", css)
                        for color in ("#1c1c1c", "#242424", "#111111", "#9a9a9a"):
                            self.assertIn(color, css)
                    self.assertIn("#ff8585", window.btn_delete_instance.styleSheet())
        finally:
            window.hide()
            window.deleteLater()

    def test_trait_review_keeps_the_selected_contour_and_saved_text(self):
        from copy import deepcopy
        from PIL import Image

        window = self._make_window()
        try:
            window.ensure_sam_preloaded = lambda: None
            window.ensure_2d_stl_models_preloaded = lambda: None
            window.enter_image_workflow()
            project = window.project
            project.create_project("traits", self.project_dir)
            project.project_data.update(taxonomy=["Head", "Eye"], locator_scope=["Head"])
            path = str(self.project_dir / "head.png")
            Image.new("RGB", (100, 80), "green").save(path)
            project.add_images([path], save=False)
            for key in ("Head", "Eye", "Eye::2.1", "Eye::2.2"):
                project.update_label(path, key, [[4, 4], [5, 25], [40, 25]], save=False)
            original = "Head wider behind eyes."
            zh = "头在眼后较宽。"
            text = f"头部 1\nAntWiki Description · 物种参考 · 头正面\n{original}\n{zh}\n图中轮廓 · 待核\n轮廓略长。"
            project.set_part_description(path, "Head", text, {
                "type": "ant_traits_v1", "reference_url": "https://antwiki.org/wiki/Example"
            }, save=False)
            project.set_part_description(path, "Eye", "Unpaired <note>", save=False)
            project.set_part_description(path, "Eye::2.2", "Saved", {
                "trait_passages": [{"original": "Oval", "zh": "椭圆形"}, {"original": "Other"}]
            }, save=False)
            window.current_image = path
            window.refresh_model_list = lambda: None
            window.refresh_ui()
            window._select_part_in_tree("Head")
            saved = deepcopy(window._label_entry_for_image(path))
            before = window.desc_box.toPlainText()
            window.btn_trait_review.click()
            review = window.trait_review
            self.assertFalse(review.isHidden())
            self.assertTrue(review.both.isChecked())
            self.assertIn(zh, review.content.toPlainText())
            review.original.click()
            self.assertIn(original, review.content.toPlainText())
            self.assertNotIn(zh, review.content.toPlainText())
            self.assertFalse(review.source.isHidden())
            review.chinese.click()
            self.assertIn(zh, review.content.toPlainText())
            self.assertNotIn(original, review.content.toPlainText())
            self.assertEqual(window.desc_box.toPlainText(), before)
            self.assertEqual(window._current_part_name(), "Head")
            review.choices.setCurrentIndex(review.choices.findData("Eye::2.2"))
            self.assertEqual(window.canvas.current_tool_part, "Eye::2.2")
            self.assertIn("椭圆形", review.content.toPlainText())
            self.assertIn("Other", review.content.toPlainText())
            self.assertTrue(review.source.isHidden())
            review.original.click()
            self.assertIn("Oval", review.content.toPlainText())
            window._select_canvas_contour("Eye")
            self.assertEqual(review.choices.currentData(), "Eye")
            self.assertIn("Unpaired <note>", review.content.toPlainText())
            self.assertNotIn("Oval", review.content.toPlainText())
            review.back.click()
            self.assertTrue(review.isHidden())
            self.assertFalse(window.metadata_panel.isHidden())
            self.assertEqual(window._label_entry_for_image(path), saved)
        finally:
            window.hide()
            window.deleteLater()

    def test_antwiki_original_in_editor_and_optional_details_in_review(self):
        from PySide6.QtCore import QUrl
        from PIL import Image
        window = self._make_window()
        try:
            window.ensure_sam_preloaded = lambda: None
            window.ensure_2d_stl_models_preloaded = lambda: None
            window.enter_image_workflow()
            project = window.project
            project.create_project("passages", self.project_dir)
            project.project_data.update(taxonomy=["Head", "Eye"], locator_scope=["Head"])
            path = str(self.project_dir / "worker.png")
            Image.new("RGB", (120, 80), "green").save(path)
            project.add_images([path], save=False)
            raw = "Head broad."
            source = "Worker. " + raw + " Surface shiny."
            project.set_taxon(path, "Test species", taxon_metadata={
                "antwiki_review": {"sections": {"Description": source},
                                   "translations_zh": {"Description": [[0, 19, "工蚁头宽。"], [20, 34, "表面有光泽。"]]}}
            }, save=False)
            passage = dict(section="Description", original=raw, zh="头宽。", start=8, end=19)
            for key in ("Head", "Eye"):
                project.update_label(path, key, [[4, 4], [5, 25], [40, 25]], save=False)
                meta = dict(type="ant_traits_v2", observed="Shape", annotation_note="Drawing note",
                            trait_passages=[passage] if key == "Head" else [],
                            parent_passages=[] if key == "Head" else [passage],
                            clues=[dict(section="Description", original="Surface shiny.", zh="表面有光泽。", start=20, end=34)])
                project.set_part_description(path, key, raw if key == "Head" else "", meta, save=False)
            window.current_image = path
            window.refresh_model_list = lambda: None
            window.refresh_ui()
            window._select_part_in_tree("Head")
            window.current_lang = "zh"
            window.update_db_description("Head")
            self.assertEqual(window.desc_box.toPlainText(), "头宽。")
            self.assertEqual(window._annotation_description_text(), raw)
            window.btn_trait_review.click()
            review = window.trait_review
            plain = review.content.toPlainText
            self.assertIn(raw, plain())
            self.assertIn("头宽。", plain())
            self.assertNotIn("Drawing note", plain())
            review.content.anchorClicked.emit(QUrl("review:passage0"))
            self.assertIn("Worker.", plain())
            review.content.anchorClicked.emit(QUrl("review:passage0"))
            self.assertNotIn("Worker.", plain())
            review.content.anchorClicked.emit(QUrl("review:clues"))
            self.assertIn("Surface shiny.", plain())
            review.content.anchorClicked.emit(QUrl("review:notes"))
            self.assertIn("Drawing note", plain())
            review.content.anchorClicked.emit(QUrl("review:Description"))
            self.assertIn("Worker. Head broad.", plain())
            review.chinese.click()
            self.assertIn("表面有光泽。", plain())
            self.assertIn("工蚁头宽。", plain())
            self.assertNotIn("Surface shiny.", plain())
            self.assertNotIn(raw, plain())
            review.original.click()
            self.assertIn(source, plain())
            review.both.click()
            window._select_canvas_contour("Eye")
            self.assertFalse(review.expanded)
            self.assertNotIn(raw, plain())
            self.assertFalse(window.desc_box.toPlainText())
            self.assertTrue(window.desc_box.placeholderText())
            review.content.anchorClicked.emit(QUrl("review:parent"))
            self.assertIn(raw, plain())
            review.back.click()
            project.save_project()
            project.load_project(project.current_project_path)
            self.assertEqual(project.get_part_description(path, "Head"), raw)
            self.assertEqual(project.get_part_description(path, "Eye"), "")
            self.assertEqual(project.get_description_source(path, "Eye")["annotation_note"], "Drawing note")
            entry = window._label_entry_for_image(path)
            self.assertEqual(entry["taxon_metadata"]["antwiki_review"]["sections"]["Description"], source)
        finally:
            window.hide()
            window.deleteLater()

    def test_parent_masks_and_visibility_on_the_workbench(self):
        from PIL import Image
        window = self._make_window()
        try:
            window.ensure_sam_preloaded = lambda: None
            window.ensure_2d_stl_models_preloaded = lambda: None
            window.enter_image_workflow()
            project = window.project
            project.create_project("hierarchy", self.project_dir)
            project.project_data.update(taxonomy=["Head", "Eye", "Mandible", "Abdomen"], locator_scope=["Head", "Abdomen"])
            path = str(self.project_dir / "head.png")
            Image.new("RGB", (100, 80), "green").save(path)
            project.add_images([path], save=False)
            for child in ("Eye", "Mandible"):
                project.set_cascade_route({"parent": "Head", "child": child, "enabled": False}, save=False)
            project.update_label(path, "Head", [[2, 3], [2, 64], [70, 45]], save=False)
            project.update_label(path, "Mandible", [[5, 63], [30, 76], [28, 55]], save=False)
            window.current_image = path
            window.refresh_model_list = lambda: None
            window.refresh_ui()
            for child in ("Eye", "Mandible"):
                window._select_part_in_tree(child)
                context = window._current_blink_context()
                self.assertEqual(window._part_tree_parent_for(child), "Head")
                self.assertEqual(context["parent_part"], "Head")
                self.assertEqual(list(context["parent_box"]), [2, 3, 70, 64])
                self.assertEqual(context["parent_box_source"], "polygon")
            self.assertFalse(project.get_boxes(path))
            self.assertEqual(project.get_labels(path)["Mandible"][1], [30, 76])
            window._select_part_in_tree("Abdomen")
            combo = window.visibility_combo
            combo.setCurrentIndex(combo.findData("not_visible"))
            self.assertEqual(project.get_part_visibility(path, "Abdomen"), "not_visible")
            window._select_part_in_tree("Head")
            self.assertEqual(combo.currentData(), "unassessed")
            window._select_part_in_tree("Abdomen")
            self.assertEqual(combo.currentData(), "not_visible")
        finally:
            window.hide()
            window.deleteLater()

    def test_start_center_entry_is_navigation_only(self):
        window = self._make_window()
        try:
            window.project.current_project_path = str(self.project_dir / "image_project.json")
            window.current_image = str(self.project_dir / "head.png")
            window.log("sample recent error")
            window.agent_panel._context = {"source_workbench": "previous"}
            window.enter_image_workflow()
            window.return_to_start_center_with_context()

            self.assertEqual(window.active_project_kind, "start")
            self.assertEqual(window.tabs.currentWidget(), window.start_center_widget)
            self.assertEqual(window.agent_panel._context, {"source_workbench": "previous"})
        finally:
            window.deleteLater()

    def test_agent_picture_reaches_draft_without_adding_bytes_to_context(self):
        from PySide6.QtGui import QImage
        window = self._make_window()
        try:
            panel = window.agent_panel
            panel.browser_mode = False
            panel.start_dashboard = lambda: None
            window.enter_image_workflow()
            window.current_image = str(self.project_dir / "preview.png")
            image = QImage(400, 200, QImage.Format_RGB32)
            image.fill(0xff657933)
            self.assertTrue(image.save(window.current_image))
            window.canvas.load_image(window.current_image)
            menu = window.agent_picture.menu()
            menu.aboutToShow.emit()
            menu.actions()[0].trigger()
            self.assertNotIn("_agent_visual", panel._context)
            self.assertEqual(panel._pending_picture["name"], "original.png")
            self.assertNotIn(panel._pending_picture["data"], panel._pending_context_prompt)
            panel.set_context(window._collect_image_workbench_agent_context(), announce=True)
            self.assertIsNone(panel._pending_picture)
        finally:
            window.deleteLater()

    def test_ask_agent_carries_compact_context_only(self):
        window = self._make_window()
        try:
            # This test validates context shaping, not the embedded Dashboard lifecycle.
            window.agent_panel.start_dashboard = lambda: None
            window.project.current_project_path = str(self.project_dir / "image_project.json")
            window.current_image = str(self.project_dir / "head.png")
            window.log("x" * 1200)
            window.enter_image_workflow()
            window.open_agent_from_context(window._collect_image_workbench_agent_context())

            context = window.agent_panel._context
            self.assertEqual(context["source_workbench"], "labeling")
            self.assertIn("head.png", context["active_image_path"])
            self.assertIn("context_policy", context)
            self.assertEqual(context["diagnostic_route"], "labeling_workbench_context")
            self.assertIn("LLM_CONTEXT_DETAILED.md", context["llm_context_refs"])
            self.assertIn("MainWindowAgentContextMixin._collect_image_workbench_agent_context", context["source_code_refs"])
            self.assertIn("[truncated]", context["recent_log_excerpt"])
            self.assertLess(len(str(context)), 5000)
        finally:
            window.deleteLater()

    def test_ask_agent_auto_starts_ant_code_and_queues_context(self):
        window = self._make_window()
        try:
            events = []
            window.agent_panel.is_running = lambda: False
            window.agent_panel.start_dashboard = lambda: events.append("start")

            window.open_agent_from_context({"source_workbench": "general_settings", "project_type": "settings"})

            self.assertEqual(events, ["start"])
            prompt = window.agent_panel._pending_context_prompt or QApplication.clipboard().text()
            self.assertIn("Source workbench: general_settings", prompt)
            self.assertIn("Diagnostic route: general_settings_runtime", prompt)
            self.assertIn("Suggested LLM context references:", prompt)
        finally:
            window.deleteLater()

    def test_ask_agent_reuses_running_ant_code(self):
        window = self._make_window()
        try:
            events = []
            prompts = []
            window.agent_panel.is_running = lambda: True
            window.agent_panel.start_dashboard = lambda: events.append("start")
            window.agent_panel._send_context_prompt = lambda prompt: prompts.append(prompt)

            window.open_agent_from_context({"source_workbench": "general_settings", "project_type": "settings"})

            self.assertEqual(events, [])
            self.assertEqual(window.agent_panel._pending_context_prompt, "")
            self.assertEqual(len(prompts), 1)
            self.assertIn("Project type: settings", prompts[0])
            self.assertIn("Context policy:", prompts[0])
        finally:
            window.deleteLater()

    def test_language_switch_and_model_settings_are_lightweight(self):
        window = self._make_window()
        try:
            window.change_language("zh")
            self.assertEqual(window.current_lang, "zh")
            self.assertIn("TaxaMask Workbench", window.windowTitle())
            self.assertEqual(window.start_title.text(), "启动中心")
            self.assertEqual(window.btn_start_ant_code.text(), "启动 Ant-Code")
            self.assertEqual(window.btn_general_settings.text(), "通用设置")

            dialog = main_module.ModelSettingsDialog(
                {
                    "epochs": 1,
                    "batch": 1,
                    "lr": 1e-4,
                    "wd": 1e-4,
                    "conf": 0.1,
                    "adapt": 0.4,
                    "pad": 0.4,
                    "noise_floor": 0.15,
                    "poly_epsilon": 2.0,
                    "runtime_device": "cpu",
                    "taxonomy": ["Head", "Mesosoma"],
                    "locator_scope": ["Head"],
                },
                lang=window.current_lang,
                parent=window,
            )
            try:
                self.assertEqual(dialog.windowTitle(), "2D/STL 形态学模型设置")
                self.assertIsNotNone(dialog.findChild(main_module.QPushButton, "modelSettingsAskAgentButton"))
                self.assertEqual(dialog.get_values()["runtime_device"], "cpu")
                runtime_group = dialog.findChild(main_module.QWidget, "modelSettingsRuntimeDevicePanel")
                self.assertIsNotNone(runtime_group)
                device_combo = runtime_group.findChild(main_module.QComboBox)
                self.assertIsNotNone(device_combo)
                device_values = {
                    device_combo.itemData(index)
                    for index in range(device_combo.count())
                }
                self.assertEqual(device_values, {"auto", "cpu", "cuda"})
                self.assertNotIn("mps", device_values)
            finally:
                dialog.deleteLater()
        finally:
            window.deleteLater()

    def test_vlm_preannotation_settings_live_in_inference_tab(self):
        dialog = main_module.ModelSettingsDialog(
            {
                "epochs": 1,
                "batch": 1,
                "lr": 1e-4,
                "wd": 1e-4,
                "conf": 0.1,
                "adapt": 0.4,
                "pad": 0.4,
                "noise_floor": 0.15,
                "poly_epsilon": 2.0,
                "runtime_device": "cpu",
                "taxonomy": ["Head", "Mesosoma", "Gaster"],
                "locator_scope": ["Head"],
                "vlm_preannotation": {
                    "target_parts": ["Mesosoma", "Gaster"],
                    "processing_scope": "image_group",
                    "image_group": "split",
                },
            },
            lang="en",
        )
        try:
            def has_ancestor(widget, ancestor):
                current = widget
                while current is not None:
                    if current is ancestor:
                        return True
                    current = current.parentWidget()
                return False

            parent_content = dialog.tabs.widget(dialog.parent_tab_index).widget()
            inference_content = dialog.tabs.widget(dialog.inference_tab_index).widget()
            vlm_panel = dialog.findChild(main_module.QWidget, "modelSettingsVlmPreannotationPanel")
            self.assertIsNotNone(vlm_panel)
            self.assertFalse(has_ancestor(vlm_panel, parent_content))
            self.assertTrue(has_ancestor(vlm_panel, inference_content))
            self.assertEqual(dialog.get_values()["vlm_preannotation"]["processing_scope"], "image_group")
            self.assertEqual(dialog.get_values()["vlm_preannotation"]["image_group"], "split")
            scope_combo = dialog.findChild(main_module.QComboBox, "modelSettingsVlmBatchScopeCombo")
            self.assertIsNotNone(scope_combo)
            scope_values = {scope_combo.itemData(index) for index in range(scope_combo.count())}
            self.assertEqual(scope_values, {"all_images", "image_group"})
            group_combo = dialog.findChild(main_module.QComboBox, "modelSettingsVlmImageGroupCombo")
            self.assertIsNotNone(group_combo)
            self.assertGreaterEqual(group_combo.findData("hard_candidates"), 0)
            profile_combo = dialog.findChild(main_module.QComboBox, "modelSettingsVlmPromptProfileCombo")
            self.assertIsNotNone(profile_combo)
            self.assertTrue(has_ancestor(profile_combo, inference_content))
            self.assertEqual(
                dialog.get_values()["vlm_preannotation"]["target_parts"],
                ["Mesosoma", "Gaster"],
            )
        finally:
            dialog.deleteLater()

    def test_model_settings_vlm_group_combo_accepts_custom_groups(self):
        dialog = main_module.ModelSettingsDialog(
            {
                "epochs": 1,
                "batch": 1,
                "lr": 1e-4,
                "wd": 1e-4,
                "conf": 0.1,
                "adapt": 0.4,
                "pad": 0.4,
                "noise_floor": 0.15,
                "poly_epsilon": 2.0,
                "runtime_device": "cpu",
                "taxonomy": ["Head"],
                "locator_scope": ["Head"],
                "vlm_preannotation": {
                    "target_parts": ["Head"],
                    "processing_scope": "image_group",
                    "image_group": "review_ready",
                },
                "vlm_image_group_definitions": [
                    ("review_ready", "Review Ready"),
                ],
            },
            lang="en",
        )
        try:
            combo = dialog.findChild(main_module.QComboBox, "modelSettingsVlmImageGroupCombo")
            self.assertIsNotNone(combo)
            self.assertGreaterEqual(combo.findData("review_ready"), 0)
            self.assertEqual(combo.currentData(), "review_ready")
            values = dialog.get_values()
            self.assertEqual(values["vlm_preannotation"]["image_group"], "review_ready")
        finally:
            dialog.deleteLater()

    def test_model_settings_vlm_custom_prompt_profile_round_trips(self):
        dialog = main_module.ModelSettingsDialog(
            {
                "epochs": 1,
                "batch": 1,
                "lr": 1e-4,
                "wd": 1e-4,
                "conf": 0.1,
                "adapt": 0.4,
                "pad": 0.4,
                "noise_floor": 0.15,
                "poly_epsilon": 2.0,
                "runtime_device": "cpu",
                "taxonomy": ["Head", "Thorax", "Abdomen"],
                "locator_scope": ["Head"],
                "vlm_preannotation": {
                    "target_parts": ["Head", "Thorax"],
                    "processing_scope": "image_group",
                    "image_group": "split",
                    "prompt_profile_id": "project_custom",
                    "prompt_profile": {
                        "profile_id": "project_custom",
                        "display_name": "Dragonfly prompt",
                        "taxon_context": "蜻蜓图像",
                        "body_focus_rules": "不要把翅纳入胸部主体框。",
                        "part_anchor_rules": "Thorax 位于头和腹之间。",
                        "extra_instructions": "先看节段连接。",
                    },
                },
            },
            lang="zh",
        )
        try:
            values = dialog.get_values()["vlm_preannotation"]
            self.assertEqual(values["prompt_profile_id"], "project_custom")
            self.assertEqual(values["prompt_profile"]["display_name"], "Dragonfly prompt")
            self.assertIn("蜻蜓", values["prompt_profile"]["taxon_context"])
            self.assertIn("不要把翅", values["prompt_profile"]["body_focus_rules"])
        finally:
            dialog.deleteLater()

    def test_vlm_workbench_buttons_use_action_specific_labels(self):
        window = self._make_window()
        try:
            window.change_language("zh")
            self.assertEqual(window.btn_vlm_preannotate_current.text(), "VLM 预标注")
            self.assertEqual(window.btn_vlm_preannotate_batch.text(), "VLM 批量预标注")
            window.change_language("en")
            self.assertEqual(window.btn_vlm_preannotate_current.text(), "VLM Pre-Label")
            self.assertEqual(window.btn_vlm_preannotate_batch.text(), "VLM Batch Pre-Label")
        finally:
            window.deleteLater()

    def test_general_settings_are_not_2d_stl_model_settings(self):
        dialog = main_module.GeneralSettingsDialog(
            {
                "language": "zh",
                "theme": "dark",
                "startup_behavior": "continue_last",
                "project_autosave_interval_sec": 5,
                "runtime_device": "cpu",
            },
            lang="zh",
        )
        try:
            self.assertEqual(dialog.windowTitle(), "软件通用设置")
            values = dialog.get_values()
            self.assertEqual(values["language"], "zh")
            self.assertEqual(values["startup_behavior"], "continue_last")
            self.assertEqual(values["project_autosave_interval_sec"], 5)
            self.assertEqual(values["runtime_device"], "cpu")
            self.assertIsNotNone(dialog.findChild(main_module.QPushButton, "generalSettingsAskAgentButton"))
            context = dialog.get_agent_context()
            self.assertEqual(context["source_workbench"], "general_settings")
            self.assertEqual(context["settings_scope"], "general")
            self.assertEqual(context["runtime_device"], "cpu")
            self.assertIsNone(dialog.findChild(main_module.QWidget, "modelSettingsLocatorScopePanel"))
        finally:
            dialog.deleteLater()

    def test_settings_ask_agent_context_is_compact_and_command_safe(self):
        window = self._make_window()
        try:
            model_dialog = main_module.ModelSettingsDialog(
                {
                    "epochs": 1,
                    "batch": 1,
                    "lr": 1e-4,
                    "wd": 1e-4,
                    "conf": 0.1,
                    "adapt": 0.4,
                    "pad": 0.4,
                    "noise_floor": 0.15,
                    "poly_epsilon": 2.0,
                    "runtime_device": "cpu",
                    "model_backend": main_module.EXTERNAL_BACKEND_ID,
                    "external_backend": {
                        "backend_id": "custom_backend",
                        "display_name": "Custom Backend",
                        "python_executable": "python",
                        "prepare_dataset_command": "python prepare.py --contract {contract_json} --very-long-private-flag secret",
                        "train_command": "python train.py --missing-contract",
                        "predict_command": "",
                        "model_manifest": "{run_dir}/manifest.json",
                    },
                    "taxonomy": ["Head"],
                    "locator_scope": ["Head"],
                },
                lang="en",
                parent=window,
            )
            try:
                model_dialog.child_backend_combo.setCurrentIndex(
                    model_dialog.child_backend_combo.findData(main_module.CHILD_BACKEND_EXTERNAL)
                )
                model_dialog.external_blink_backend_id.setText("child_backend")
                model_dialog.external_blink_display_name.setText("Child Backend")
                model_dialog.external_blink_predict_command.setPlainText("python predict_child.py --contract {contract_json}")
                model_dialog.external_blink_train_command.setPlainText("python train_child.py --missing-contract")
                route_owner = type(
                    "RouteOwner",
                    (),
                    {
                        "project": type(
                            "RouteProject",
                            (),
                            {
                                "iter_cascade_routes": lambda _self: [
                                    {
                                        "parent": "Head",
                                        "child": "Mandible",
                                        "expert_backend": main_module.ROUTE_BACKEND_HEATMAP_BLINK,
                                    }
                                ]
                            },
                        )()
                    },
                )()
                model_dialog.route_panel = type("RoutePanel", (), {"owner": route_owner})()
                context = model_dialog.get_agent_context()
                self.assertEqual(context["settings_scope"], "2d_stl_model")
                self.assertEqual(context["advanced_extension_scope"], "2d_stl_model_profile")
                self.assertEqual(context["parent_model_source"], main_module.PARENT_BACKEND_EXTERNAL)
                self.assertEqual(context["default_child_expert"], main_module.CHILD_BACKEND_EXTERNAL)
                self.assertEqual(context["default_child_route_backend"], main_module.ROUTE_BACKEND_EXTERNAL_BLINK)
                self.assertEqual(context["route_specific_backend_count"], "1")
                self.assertIn("Head->Mandible:heatmap_blink", context["route_specific_backend_summary"])
                self.assertEqual(context["prepare_command_present"], "yes")
                self.assertEqual(context["prepare_command_has_contract"], "yes")
                self.assertEqual(context["train_command_present"], "yes")
                self.assertEqual(context["train_command_has_contract"], "no")
                self.assertEqual(context["child_predict_command_present"], "yes")
                self.assertEqual(context["child_predict_command_has_contract"], "yes")
                self.assertEqual(context["child_train_command_present"], "yes")
                self.assertEqual(context["child_train_command_has_contract"], "no")
                self.assertNotIn("very-long-private-flag", str(context))

                compact = window._compact_agent_context(context)
                self.assertEqual(compact["source_workbench"], "stl_model_settings")
                self.assertEqual(compact["external_backend_id"], "custom_backend")
                self.assertEqual(compact["child_extension_id"], "child_backend")
                self.assertEqual(compact["default_child_expert"], main_module.CHILD_BACKEND_EXTERNAL)
                self.assertIn("Head->Mandible:heatmap_blink", compact["route_specific_backend_summary"])
                self.assertIn("validation_errors", compact)
                self.assertIn("contract_placeholder_missing", compact["diagnostic_route"])
                self.assertIn("docs/contracts/external_backend_contract_v1.md", compact["source_code_refs"])
                self.assertIn("docs/contracts/external_blink_backend_contract_v1.md", compact["source_code_refs"])
                self.assertIn("AntSleap/core/model_profiles.py", compact["source_code_refs"])
                self.assertIn("Advanced Extensions for 2D/STL model profiles", compact["diagnostic_focus"])
                self.assertIn("Advanced Extensions configuration task", compact["suggested_agent_action"])
                self.assertIn("contract_placeholder=missing", compact["health_check_summary"])
                self.assertLess(len(str(compact)), 5000)
            finally:
                model_dialog.deleteLater()

        finally:
            window.deleteLater()

    def test_agent_context_compaction_keeps_pdf_and_tif_route_fields(self):
        window = self._make_window()
        try:
            tif_compact = window._compact_agent_context(
                {
                    "source_workbench": "tif_volume",
                    "project_type": "tif_volume",
                    "project_path": "C:/taxamask/project.tif_sqlite_manifest.json",
                    "active_specimen_id": "ANTSCAN_0001",
                    "active_volume_scope": "part",
                    "active_part_id": "head",
                    "active_reslice_id": "head_local_axis_001",
                    "active_part_parent_bbox_zyx": "[[1, 3], [2, 4], [5, 7]]",
                    "active_part_group_tags": "Review batch",
                    "display_mode": "volume",
                    "volume_projection_mode": "mip",
                    "volume_mask_mode": "boundary",
                    "volume_performance_diagnosis": "gpu_ok",
                    "volume_uploaded_shape_zyx": "128/128/128",
                    "volume_texture_sampling": "linear",
                    "volume_display_scaling": "source_spacing",
                    "active_label_schema_id": "head_regions",
                    "train_ready_part_sample_count": "2",
                    "train_ready_top_level_sample_count": "0",
                    "training_selection_scope": "part_reslice",
                    "registered_tif_model_count": "1",
                    "selected_tif_model_id": "taxamask_tif_nnunet_v2_backend/train_1",
                    "selected_model_manifest": "C:/taxamask/model_manifest.json",
                    "backend_run_active": "no",
                    "backend_run_dir": "C:/taxamask/runs/train/train_1",
                    "backend_result_json": "C:/taxamask/runs/train/train_1/result.json",
                    "predict_group_filter": "tag:review_batch",
                    "predict_group_filter_label": "Review batch",
                    "predict_target_summary": "Listed 3; selected 1; this run would replace editable results for 0 of the selected items; 2 ready, 1 incomplete.",
                    "predict_selected_target_count": "1",
                    "predict_selected_targets": "ANTSCAN_0001/head/head_local_axis_001",
                    "tif_task_summary": "{'running_count': 1, 'busy_locked': True}",
                    "tif_state_summary": "{'local_axis': {'reslice_id': 'head_local_axis_001'}}",
                    "preview_resource_summary": "{'resource_limited': False}",
                    "local_axis_state_summary": "{'draft_active': True, 'reslice_id': 'head_local_axis_001'}",
                    "volume_lifecycle_summary": "selection_loading=no, preview_build_active=yes, selection_render_pending=no, array_release_active=yes",
                    "volume_surface_refine": "on",
                    "volume_clip_plane": "on",
                    "volume_clip_plane_depth": "45%",
                    "volume_roi_high_detail": "on",
                    "volume_roi_inspect": "off",
                    "volume_roi_scale": "2.5x",
                    "volume_roi_budget": "1.0 GB",
                    "volume_uploaded_gb": "0.40",
                    "volume_upload_ms": "38",
                    "volume_draw_ms": "7.4",
                    "tif_next_requirement": "annotation_training_loop",
                }
            )

            self.assertEqual(tif_compact["active_volume_scope"], "part")
            self.assertEqual(tif_compact["active_part_id"], "head")
            self.assertEqual(tif_compact["active_reslice_id"], "head_local_axis_001")
            self.assertEqual(tif_compact["active_part_group_tags"], "Review batch")
            self.assertEqual(tif_compact["active_label_schema_id"], "head_regions")
            self.assertEqual(tif_compact["train_ready_part_sample_count"], "2")
            self.assertEqual(tif_compact["training_selection_scope"], "part_reslice")
            self.assertEqual(tif_compact["selected_tif_model_id"], "taxamask_tif_nnunet_v2_backend/train_1")
            self.assertIn("model_manifest.json", tif_compact["selected_model_manifest"])
            self.assertIn("result.json", tif_compact["backend_result_json"])
            self.assertEqual(tif_compact["volume_projection_mode"], "mip")
            self.assertEqual(tif_compact["volume_performance_diagnosis"], "gpu_ok")
            self.assertEqual(tif_compact["predict_group_filter"], "tag:review_batch")
            self.assertIn("Listed 3", tif_compact["predict_target_summary"])
            self.assertEqual(tif_compact["predict_selected_target_count"], "1")
            self.assertIn("head_local_axis_001", tif_compact["predict_selected_targets"])
            self.assertIn("running_count", tif_compact["tif_task_summary"])
            self.assertIn("local_axis", tif_compact["tif_state_summary"])
            self.assertIn("resource_limited", tif_compact["preview_resource_summary"])
            self.assertIn("draft_active", tif_compact["local_axis_state_summary"])
            self.assertIn("preview_build_active=yes", tif_compact["volume_lifecycle_summary"])
            self.assertIn("array_release_active=yes", tif_compact["volume_lifecycle_summary"])
            self.assertEqual(tif_compact["volume_clip_plane"], "on")
            self.assertEqual(tif_compact["volume_roi_high_detail"], "on")
            self.assertEqual(tif_compact["volume_uploaded_gb"], "0.40")
            self.assertIn("ant3d_tif_backend_contract_v1.md", tif_compact["source_code_refs"])
            self.assertIn("tif_local_axis_backend_contract_v1.md", tif_compact["source_code_refs"])
            self.assertIn("tif_agent_context.py", tif_compact["source_code_refs"])

            prompt = window.agent_panel._context_prompt(tif_compact)
            self.assertIn("Active reslice: head_local_axis_001", prompt)
            self.assertIn("TIF task summary", prompt)
            self.assertIn("TIF preview resource summary", prompt)
            self.assertIn("Volume loading and preview lifecycle", prompt)
            self.assertIn("preview_build_active=yes", prompt)

            pdf_compact = window._compact_agent_context(
                {
                    "source_workbench": "pdf_evidence",
                    "project_type": "pdf_evidence",
                    "screener_profile": "Ant screening",
                    "figure_profile": "Ant figure review",
                    "part_description_profile": "Ant part descriptions",
                    "extract_result_folder": "TaxaMask_outputs",
                    "extract_db_name": "ant_literature.db",
                    "extract_db_path": "TaxaMask_outputs/ant_literature.db",
                }
            )

            self.assertEqual(pdf_compact["part_description_profile"], "Ant part descriptions")
            self.assertEqual(pdf_compact["extract_result_folder"], "TaxaMask_outputs")
            self.assertEqual(pdf_compact["extract_db_name"], "ant_literature.db")
            self.assertIn("pdf_evidence_context", pdf_compact["diagnostic_route"])
        finally:
            window.deleteLater()

    def test_project_create_and_open_lightweight_path(self):
        window = self._make_window()
        try:
            preload_events = []
            window.ensure_sam_preloaded = lambda: preload_events.append("preload")
            window.project.create_project("smoke_project", str(self.project_dir), template_id=PROJECT_TEMPLATE_GENERIC)
            created_path = self.project_dir / "smoke_project.sqlite_manifest.json"
            self.assertTrue(created_path.exists())
            self.assertTrue((self.project_dir / "smoke_project.taxamask.sqlite").exists())

            window.open_project_path(str(created_path))
            self.assertEqual(window.project.project_data["name"], "smoke_project")
            self.assertEqual(window.project.get_locator_scope(), ["Object"])
            self.assertEqual(window.active_project_kind, "image")
            self.assertEqual(window.tabs.currentWidget(), window.workbench_widget)
            self.assertTrue(self._wait_until(lambda: preload_events == ["preload"]))
            self.assertEqual(preload_events, ["preload"])
            self.assertIsNone(window.sam_worker)
            self.assertIsNone(window.sam_thread)
        finally:
            window.deleteLater()

    def test_open_legacy_2d_json_migrates_to_sqlite_manifest(self):
        window = self._make_window()
        try:
            preload_events = []
            window.ensure_sam_preloaded = lambda: preload_events.append("preload")
            legacy_path = self.project_dir / "legacy_project.json"
            _write_json(legacy_path, _legacy_project_payload())

            with patch.object(project_lifecycle_module, "themed_yes_no_question", return_value=main_module.QMessageBox.Yes):
                window.open_project_path(str(legacy_path))

            manifest_path = self.project_dir / "legacy_project.sqlite_manifest.json"
            db_path = self.project_dir / "legacy_project.taxamask.sqlite"
            report_dir = self.project_dir / "legacy_project.migration_reports"
            self.assertTrue(manifest_path.exists())
            self.assertTrue(db_path.exists())
            self.assertTrue(any(report_dir.glob("*.json")))
            self.assertEqual(window.project.current_storage_backend, "sqlite")
            self.assertEqual(Path(window.project.current_project_path), manifest_path.resolve())
            self.assertEqual(Path(window.project.current_database_path), db_path.resolve())
            self.assertEqual(window.project.project_data["name"], "Legacy ants")
            self.assertEqual(window.config.get("last_project_path"), str(manifest_path.resolve()))
            self.assertTrue(self._wait_until(lambda: preload_events == ["preload"]))
        finally:
            window.deleteLater()

    def test_open_already_migrated_legacy_json_uses_existing_manifest(self):
        window = self._make_window()
        try:
            legacy_path = self.project_dir / "legacy_project.json"
            _write_json(legacy_path, _legacy_project_payload())

            with patch.object(project_lifecycle_module, "themed_yes_no_question", return_value=main_module.QMessageBox.Yes):
                window.open_project_path(str(legacy_path))
                manifest_path = Path(window.project.current_project_path)
                first_db_path = Path(window.project.current_database_path)
                window.open_project_path(str(legacy_path))

            self.assertEqual(Path(window.project.current_project_path), manifest_path)
            self.assertEqual(Path(window.project.current_database_path), first_db_path)
            self.assertEqual(window.project.current_storage_backend, "sqlite")
            self.assertTrue(manifest_path.exists())
            self.assertTrue(first_db_path.exists())
        finally:
            window.deleteLater()

    def test_open_2d_sqlite_database_redirects_to_project_entry_manifest(self):
        window = self._make_window()
        try:
            legacy_path = self.project_dir / "legacy_project.json"
            _write_json(legacy_path, _legacy_project_payload())

            with patch.object(project_lifecycle_module, "themed_yes_no_question", return_value=main_module.QMessageBox.Yes):
                window.open_project_path(str(legacy_path))

            manifest_path = self.project_dir / "legacy_project.sqlite_manifest.json"
            db_path = self.project_dir / "legacy_project.taxamask.sqlite"
            window.open_project_path(str(db_path))

            self.assertEqual(Path(window.project.current_project_path), manifest_path.resolve())
            self.assertEqual(Path(window.project.current_database_path), db_path.resolve())
            self.assertEqual(window.active_project_kind, "image")
            self.assertEqual(window.config.get("last_project_path"), str(manifest_path.resolve()))
        finally:
            window.deleteLater()

    def test_sqlite_project_maintenance_menu_actions_create_backup_and_legacy_export(self):
        window = self._make_window()
        try:
            window.project.create_project("maintenance", str(self.project_dir), template_id=PROJECT_TEMPLATE_GENERIC)
            window.active_project_kind = "image"
            image_path = self.project_dir / "ant.png"
            image_path.write_bytes(b"image")
            window.project.add_images([str(image_path)], save=False)
            window.project.update_label(
                str(image_path),
                "Object",
                [[1, 1], [5, 1], [5, 5], [1, 5]],
                save=False,
            )

            with patch.object(main_module.QMessageBox, "information", return_value=main_module.QMessageBox.Ok):
                window.backup_current_sqlite_project()

            backup_dir = self.project_dir / "project.sqlite_backups"
            self.assertTrue(any(backup_dir.glob("maintenance.taxamask.*.sqlite_manifest.json")))

            export_path = self.project_dir / "audit" / "maintenance.json"
            with patch.object(main_module.QFileDialog, "getSaveFileName", return_value=(str(export_path), "JSON (*.json)")), \
                 patch.object(main_module.QMessageBox, "information", return_value=main_module.QMessageBox.Ok):
                window.export_current_project_legacy_json()

            self.assertTrue(export_path.exists())
            payload = json.loads(export_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["name"], "maintenance")
            self.assertEqual(len(payload["images"]), 1)
        finally:
            window.deleteLater()

    def test_open_legacy_tif_json_migrates_to_sqlite_manifest(self):
        window = self._make_window()
        try:
            window.tif_workflow_enabled = True
            legacy_root = self.project_dir / "legacy_tif"
            legacy_path = _build_legacy_tif_project(legacy_root)

            with patch.object(project_lifecycle_module, "themed_yes_no_question", return_value=main_module.QMessageBox.Yes):
                window.open_project_path(str(legacy_path))

            manifest_path = legacy_root / "project.tif_sqlite_manifest.json"
            db_path = legacy_root / "project.taxamask_tif.sqlite"
            report_dir = legacy_root / "project.tif_migration_reports"
            self.assertTrue(manifest_path.exists())
            self.assertTrue(db_path.exists())
            self.assertTrue(any(report_dir.glob("*.json")))
            self.assertEqual(window.tif_project.current_storage_backend, "sqlite")
            self.assertEqual(Path(window.tif_project.current_project_path), manifest_path.resolve())
            self.assertEqual(Path(window.tif_project.current_database_path), db_path.resolve())
            self.assertEqual(window.tif_project.project_data["name"], "Legacy TIF ants")
            self.assertEqual(window.active_project_kind, "tif")
            self.assertEqual(window.config.get("last_project_path"), str(manifest_path.resolve()))
        finally:
            window.tif_workbench.close_project(prompt_unsaved=False)
            window.deleteLater()
            gc.collect()

    def test_open_already_migrated_legacy_tif_json_uses_existing_manifest(self):
        window = self._make_window()
        try:
            window.tif_workflow_enabled = True
            legacy_root = self.project_dir / "legacy_tif"
            legacy_path = _build_legacy_tif_project(legacy_root)

            with patch.object(project_lifecycle_module, "themed_yes_no_question", return_value=main_module.QMessageBox.Yes):
                window.open_project_path(str(legacy_path))
                manifest_path = Path(window.tif_project.current_project_path)
                first_db_path = Path(window.tif_project.current_database_path)
                window.open_project_path(str(legacy_path))

            self.assertEqual(Path(window.tif_project.current_project_path), manifest_path)
            self.assertEqual(Path(window.tif_project.current_database_path), first_db_path)
            self.assertEqual(window.tif_project.current_storage_backend, "sqlite")
            self.assertTrue(manifest_path.exists())
            self.assertTrue(first_db_path.exists())
        finally:
            window.tif_workbench.close_project(prompt_unsaved=False)
            window.deleteLater()
            gc.collect()

    def test_open_tif_sqlite_database_redirects_to_project_entry_manifest(self):
        window = self._make_window()
        try:
            window.tif_workflow_enabled = True
            legacy_root = self.project_dir / "legacy_tif"
            legacy_path = _build_legacy_tif_project(legacy_root)

            with patch.object(project_lifecycle_module, "themed_yes_no_question", return_value=main_module.QMessageBox.Yes):
                window.open_project_path(str(legacy_path))

            manifest_path = legacy_root / "project.tif_sqlite_manifest.json"
            db_path = legacy_root / "project.taxamask_tif.sqlite"
            window.open_project_path(str(db_path))

            self.assertEqual(Path(window.tif_project.current_project_path), manifest_path.resolve())
            self.assertEqual(Path(window.tif_project.current_database_path), db_path.resolve())
            self.assertEqual(window.active_project_kind, "tif")
            self.assertEqual(window.config.get("last_project_path"), str(manifest_path.resolve()))
        finally:
            window.tif_workbench.close_project(prompt_unsaved=False)
            window.deleteLater()
            gc.collect()

    def test_continue_last_large_project_opens_with_collapsed_image_groups(self):
        window = self._make_window()
        try:
            image_paths = [str(self.project_dir / f"large_plate_{index:04d}.png") for index in range(1200)]
            labels = {
                image_path: {
                    "parts": {},
                    "boxes": {},
                    "auto_boxes": {},
                    "descriptions": {},
                    "status": "unlabeled",
                    "genus": "Unknown",
                }
                for image_path in image_paths
            }
            project_path = self.project_dir / "large_continue_project.json"
            project_payload = {
                "name": "large_continue_project",
                "project_template": PROJECT_TEMPLATE_GENERIC,
                "taxonomy": ["Object"],
                "locator_scope": ["Object"],
                "images": image_paths,
                "labels": labels,
                "image_provenance": {},
            }
            project_path.write_text(json.dumps(project_payload), encoding="utf-8")
            window.config.set("last_project_path", str(project_path))

            with patch.object(project_lifecycle_module, "themed_yes_no_question", return_value=main_module.QMessageBox.Yes):
                window.open_last_project()

            self.assertEqual(window.active_project_kind, "image")
            self.assertEqual(window.tabs.currentWidget(), window.workbench_widget)
            self.assertTrue(window.image_list_group_collapsed.get("original"))
            self.assertIsNone(window.current_image)
            self.assertEqual(window.file_list.count(), 1)
            header = window.file_list.item(0)
            self.assertEqual(header.data(main_module.Qt.UserRole + 1), "original")
            self.assertIn("1200", header.text())
            self.assertIsNone(window.file_list.currentItem())
            self.assertEqual(window.engine.ensure_locator_loaded_calls, 0)
            self.assertIsNone(window.sam_worker)
            self.assertIsNone(window.sam_thread)
        finally:
            window.deleteLater()

    def test_open_small_project_after_large_project_restores_expanded_image_list(self):
        window = self._make_window()
        try:
            large_paths = [str(self.project_dir / f"large_plate_{index:04d}.png") for index in range(600)]
            large_path = self.project_dir / "large_project.json"
            large_path.write_text(
                json.dumps(
                    {
                        "name": "large_project",
                        "project_template": PROJECT_TEMPLATE_GENERIC,
                        "taxonomy": ["Object"],
                        "locator_scope": ["Object"],
                        "images": large_paths,
                        "labels": {path: {"parts": {}, "status": "unlabeled"} for path in large_paths},
                    }
                ),
                encoding="utf-8",
            )
            with patch.object(project_lifecycle_module, "themed_yes_no_question", return_value=main_module.QMessageBox.Yes):
                window.open_project_path(str(large_path))
            self.assertTrue(window.image_list_group_collapsed.get("original"))
            self.assertEqual(window.file_list.count(), 1)

            preload_events = []
            window.ensure_sam_preloaded = lambda: preload_events.append("preload")
            small_paths = [str(self.project_dir / f"small_plate_{index}.png") for index in range(2)]
            small_path = self.project_dir / "small_project.json"
            small_path.write_text(
                json.dumps(
                    {
                        "name": "small_project",
                        "project_template": PROJECT_TEMPLATE_GENERIC,
                        "taxonomy": ["Object"],
                        "locator_scope": ["Object"],
                        "images": small_paths,
                        "labels": {path: {"parts": {}, "status": "unlabeled"} for path in small_paths},
                    }
                ),
                encoding="utf-8",
            )

            with patch.object(project_lifecycle_module, "themed_yes_no_question", return_value=main_module.QMessageBox.Yes):
                window.open_project_path(str(small_path))

            self.assertFalse(window.image_list_group_collapsed.get("original"))
            self.assertEqual(window.file_list.count(), 2)
            self.assertTrue(_same_path(window.current_image, small_paths[0]))
            self.assertTrue(self._wait_until(lambda: preload_events == ["preload"]))
        finally:
            window.deleteLater()

    def test_new_project_dialogs_default_to_output_roots(self):
        window = self._make_window()
        try:
            preload_events = []
            window.ensure_2d_stl_models_preloaded = lambda: preload_events.append("preload")
            image_root = self.project_dir / "TaxaMask_outputs" / "2d_stl_projects"
            created_image_dir = image_root / "review_run"
            calls = []

            def fake_get_existing_directory(_parent, title, start_dir=""):
                calls.append((title, Path(start_dir)))
                created_image_dir.mkdir(parents=True, exist_ok=True)
                return str(created_image_dir)

            with patch.object(main_module.QFileDialog, "getExistingDirectory", fake_get_existing_directory), \
                 patch.object(main_module.QInputDialog, "getText", return_value=("review", True)), \
                 patch.object(window, "_choose_project_template", return_value={"template_id": PROJECT_TEMPLATE_GENERIC}):
                window.new_project()

            self.assertEqual(calls[0][1], image_root)
            self.assertEqual(len(calls), 1)
            self.assertTrue(_same_path(window.project.current_project_path, created_image_dir / "review.sqlite_manifest.json"))
            self.assertTrue((created_image_dir / "review.sqlite_manifest.json").exists())
            self.assertTrue((created_image_dir / "review.taxamask.sqlite").exists())
            self.assertEqual(preload_events, ["preload"])
            self.assertEqual(window.active_project_kind, "image")
        finally:
            window.deleteLater()

    def test_open_and_export_defaults_stay_out_of_program_package(self):
        window = self._make_window()
        try:
            ant_project_dir = Path(main_module.PACKAGE_DIR)
            window.config.set("last_project_path", str(ant_project_dir / "TaxaMask_Project.json"))
            self.assertTrue(_same_path(window._default_open_project_dir(), self.project_dir / "TaxaMask_outputs"))

            project_dir = self.project_dir / "TaxaMask_outputs" / "2d_stl_projects" / "review"
            window.project.create_project("review", str(project_dir), template_id=PROJECT_TEMPLATE_GENERIC)
            self.assertTrue(_same_path(window._default_2d_export_dir(), project_dir / "exports"))
            self.assertTrue(_same_path(window._vlm_preannotation_artifacts_dir(), project_dir / "vlm_preannotation"))

            dialog = main_module.ExportDialog(window, "en", default_dir=window._default_2d_export_dir())
            try:
                self.assertTrue(_same_path(dialog.path_edit.text(), project_dir / "exports"))
            finally:
                dialog.deleteLater()
        finally:
            window.deleteLater()

    def test_vlm_preannotation_progress_ui_tracks_steps(self):
        window = self._make_window()
        try:
            long_name = "specimen_" + ("verylongname_" * 8) + "001.png"
            window.vlm_preannotation_run_active = True
            window.vlm_preannotation_total_images = 2
            window.vlm_preannotation_completed_images = 0
            window.vlm_preannotation_total_steps = 12
            window.vlm_preannotation_completed_steps = 0
            window.vlm_preannotation_current_image = str(self.project_dir / long_name)
            window._create_vlm_progress_dialog()

            window._advance_vlm_progress("prepare")

            progress = window.vlm_preannotation_progress_dialog
            self.assertIsNotNone(progress)
            self.assertEqual(progress.windowModality(), main_module.Qt.NonModal)
            progress_bar = window.vlm_preannotation_progress_bar
            progress_label = window.vlm_preannotation_progress_label
            progress_path_label = window.vlm_preannotation_progress_path_label
            self.assertEqual(progress_bar.value(), 8)
            self.assertIn("8%", progress_label.text())
            self.assertIn("0/2", progress_label.text())
            self.assertIn("prepare", progress_label.text())
            self.assertIn("...", progress_path_label.text())
            self.assertLessEqual(len(progress_path_label.text()), 92)
            self.assertEqual(progress_path_label.toolTip(), str(self.project_dir / long_name))
            self.assertGreaterEqual(progress.minimumWidth(), 560)
            self.assertGreater(progress.maximumWidth(), progress.minimumWidth())
            notice = window.vlm_preannotation_progress_notice_label
            self.assertIsNotNone(notice)
            self.assertGreaterEqual(
                notice.minimumHeight(),
                notice.fontMetrics().lineSpacing() * 2,
            )

            window._mark_current_vlm_image_done("done")

            self.assertIn("1/2", progress_label.text())
        finally:
            if getattr(window, "vlm_preannotation_progress_dialog", None) is not None:
                window.vlm_preannotation_progress_dialog.close()
                window.vlm_preannotation_progress_dialog.deleteLater()
                window.vlm_preannotation_progress_dialog = None
            window.deleteLater()

    def test_prepare_progress_dialog_does_not_pin_exact_windows_geometry(self):
        window = self._make_window()
        dialog = None
        try:
            dialog = main_module.QDialog(window)
            window._prepare_progress_dialog(dialog, width=560)
            self.assertGreaterEqual(dialog.minimumWidth(), 560)
            self.assertGreater(dialog.maximumWidth(), 560)
            self.assertEqual(dialog.minimumHeight(), 0)
        finally:
            if dialog is not None:
                dialog.deleteLater()
            window.deleteLater()

    def test_vlm_result_refreshes_current_canvas_with_project_relative_path(self):
        window = self._make_window()
        try:
            project_dir = self.project_dir / "review_project"
            project_dir.mkdir(parents=True, exist_ok=True)
            image_path = project_dir / "specimen.png"
            Image.new("RGB", (120, 80), color=(140, 150, 160)).save(image_path)
            window.project.create_project("review", str(project_dir), template_id=PROJECT_TEMPLATE_GENERIC)
            window.project.add_images([str(image_path)])

            relative_current = os.path.relpath(str(image_path), str(project_dir))
            window.current_image = relative_current
            window.canvas.load_image(str(image_path))
            window.vlm_preannotation_total_images = 1
            window.vlm_preannotation_completed_images = 0
            window.vlm_preannotation_total_steps = 6
            window.vlm_preannotation_completed_steps = 3
            window.vlm_preannotation_current_image_steps_completed = 3
            window.vlm_preannotation_current_image = str(image_path)
            window.vlm_preannotation_records = []
            window.vlm_preannotation_saved_total = 0
            refresh_calls = []
            original_refresh = window._refresh_vlm_canvas_if_current
            window._refresh_vlm_canvas_if_current = lambda path: (refresh_calls.append(path), original_refresh(path))

            window.engine.predict_base_sam_polygon = lambda *_args, **_kwargs: None
            window._on_vlm_preannotation_image_result(
                {
                    "status": "passed",
                    "image_path": str(image_path),
                    "candidates": [
                        {
                            "part": "Head",
                            "box_xyxy": [10.0, 12.0, 50.0, 44.0],
                            "confidence": 0.8,
                            "reason": "visible head",
                        },
                        {
                            "part": "Mesosoma",
                            "box_xyxy": [40.0, 18.0, 90.0, 55.0],
                            "confidence": 0.75,
                            "reason": "visible mesosoma",
                        }
                    ],
                    "report_path": str(project_dir / "vlm_report.json"),
                }
            )

            project_image_key = window.project.project_data["images"][0]
            self.assertEqual(window.project.get_auto_boxes(project_image_key)["Head"], [10.0, 12.0, 50.0, 44.0])
            self.assertEqual(window.canvas.vlm_boxes["Head"], [10.0, 12.0, 50.0, 44.0])
            self.assertEqual(window.canvas.vlm_boxes["Mesosoma"], [40.0, 18.0, 90.0, 55.0])
            self.assertGreaterEqual(len(refresh_calls), 1)
        finally:
            window.deleteLater()

    def test_vlm_result_logs_requested_returned_and_missing_parts(self):
        window = self._make_window()
        try:
            project_dir = self.project_dir / "coverage_log_project"
            project_dir.mkdir(parents=True, exist_ok=True)
            image_path = project_dir / "specimen.png"
            Image.new("RGB", (120, 80), color=(140, 150, 160)).save(image_path)
            window.project.create_project("review", str(project_dir), template_id=PROJECT_TEMPLATE_GENERIC)
            window.project.add_images([str(image_path)])
            image_key = window.project.project_data["images"][0]
            window.current_image = image_key
            window.canvas.load_image(str(image_path))
            window.vlm_preannotation_total_images = 1
            window.vlm_preannotation_completed_images = 0
            window.vlm_preannotation_total_steps = 6
            window.vlm_preannotation_completed_steps = 3
            window.vlm_preannotation_current_image_steps_completed = 3
            window.vlm_preannotation_current_image = str(image_path)
            window.vlm_preannotation_target_parts = ["Head", "Eye", "Mandible"]
            window.vlm_preannotation_records = []
            window.vlm_preannotation_saved_total = 0
            log_lines = []
            window.log = lambda message: log_lines.append(str(message))

            window.engine.predict_base_sam_polygon = lambda *_args, **_kwargs: None
            window._on_vlm_preannotation_image_result(
                {
                    "status": "passed",
                    "image_path": str(image_path),
                    "target_parts": ["Head", "Eye", "Mandible"],
                    "candidates": [
                        {
                            "part": "Head",
                            "box_xyxy": [10.0, 12.0, 50.0, 44.0],
                            "confidence": 0.8,
                            "reason": "visible head",
                        }
                    ],
                    "report_path": str(project_dir / "vlm_report.json"),
                }
            )

            coverage_lines = [line for line in log_lines if "VLM part coverage" in line]
            self.assertEqual(len(coverage_lines), 1)
            self.assertIn("requested [Head, Eye, Mandible]", coverage_lines[0])
            self.assertIn("returned [Head]", coverage_lines[0])
            self.assertIn("missing [Eye, Mandible]", coverage_lines[0])
        finally:
            window.deleteLater()

    def test_vlm_no_candidate_result_logs_all_requested_parts_missing(self):
        window = self._make_window()
        try:
            image_path = self.project_dir / "specimen.png"
            Image.new("RGB", (120, 80), color=(140, 150, 160)).save(image_path)
            window.project.add_images([str(image_path)])
            window.current_image = str(image_path)
            window.vlm_preannotation_total_images = 1
            window.vlm_preannotation_completed_images = 0
            window.vlm_preannotation_total_steps = 6
            window.vlm_preannotation_completed_steps = 3
            window.vlm_preannotation_current_image_steps_completed = 3
            window.vlm_preannotation_current_image = str(image_path)
            window.vlm_preannotation_target_parts = ["Head", "Eye"]
            window.vlm_preannotation_records = []
            window.vlm_preannotation_saved_total = 0
            log_lines = []
            window.log = lambda message: log_lines.append(str(message))

            window._on_vlm_preannotation_image_result(
                {
                    "status": "passed",
                    "image_path": str(image_path),
                    "target_parts": ["Head", "Eye"],
                    "candidates": [],
                    "report_path": str(self.project_dir / "vlm_report.json"),
                }
            )

            coverage_lines = [line for line in log_lines if "VLM part coverage" in line]
            self.assertEqual(len(coverage_lines), 1)
            self.assertIn("requested [Head, Eye]", coverage_lines[0])
            self.assertIn("returned [none]", coverage_lines[0])
            self.assertIn("missing [Head, Eye]", coverage_lines[0])
        finally:
            window.deleteLater()

    def test_vlm_result_repaints_canvas_while_progress_dialog_is_open(self):
        window = self._make_window()
        try:
            project_dir = self.project_dir / "visible_refresh_project"
            project_dir.mkdir(parents=True, exist_ok=True)
            image_path = project_dir / "specimen.png"
            Image.new("RGB", (120, 80), color=(36, 38, 40)).save(image_path)
            window.project.create_project("review", str(project_dir), template_id=PROJECT_TEMPLATE_GENERIC)
            window.project.add_images([str(image_path)])
            image_key = window.project.project_data["images"][0]
            window.current_image = image_key
            window.canvas.resize(360, 240)
            window.canvas.load_image(str(image_path))
            window.refresh_file_list()
            window.vlm_preannotation_total_images = 1
            window.vlm_preannotation_completed_images = 0
            window.vlm_preannotation_total_steps = 6
            window.vlm_preannotation_completed_steps = 3
            window.vlm_preannotation_current_image_steps_completed = 3
            window.vlm_preannotation_current_image = str(image_path)
            window.vlm_preannotation_records = []
            window.vlm_preannotation_saved_total = 0
            window._create_vlm_progress_dialog()

            window.engine.predict_base_sam_polygon = lambda *_args, **_kwargs: [
                [20, 20],
                [80, 20],
                [80, 60],
                [20, 60],
            ]
            window._on_vlm_preannotation_image_result(
                {
                    "status": "passed",
                    "image_path": str(image_path),
                    "candidates": [
                        {
                            "part": "Head",
                            "box_xyxy": [20.0, 20.0, 80.0, 60.0],
                            "confidence": 0.8,
                            "reason": "visible head",
                        }
                    ],
                    "report_path": str(project_dir / "vlm_report.json"),
                }
            )

            self.assertEqual(window.canvas.vlm_boxes["Head"], [20.0, 20.0, 80.0, 60.0])
            self.assertEqual(len(window.canvas.polygons["Head"]), 4)
            pixmap = window.canvas.grab()
            image = pixmap.toImage()
            colored_pixels = 0
            for y in range(image.height()):
                for x in range(image.width()):
                    color = image.pixelColor(x, y)
                    if color.red() > 170 and color.blue() > 200 and 45 <= color.green() <= 140:
                        colored_pixels += 1
            self.assertGreater(colored_pixels, 20)
        finally:
            if getattr(window, "vlm_preannotation_progress_dialog", None) is not None:
                window.vlm_preannotation_progress_dialog.close()
                window.vlm_preannotation_progress_dialog.deleteLater()
                window.vlm_preannotation_progress_dialog = None
            window.deleteLater()

    def test_vlm_preannotation_scope_can_target_split_crop_group(self):
        window = self._make_window()
        try:
            original_image = self.project_dir / "plate.png"
            crop_image = self.project_dir / "plate__crop_001.jpg"
            manual_image = self.project_dir / "manual_plate.png"
            for path in [original_image, crop_image, manual_image]:
                Image.new("RGB", (32, 32), "white").save(path)
            window.project.add_images([str(original_image), str(crop_image), str(manual_image)])
            window.project.set_image_provenance(
                str(crop_image),
                {
                    "source_type": "image_crop",
                    "derived_from": {"image_path": str(original_image), "crop_index": 1},
                },
                save=False,
            )
            window._set_panel_split_review(str(manual_image), "manual_required", reason="hard_seam_panel_split")
            window.project.set_vlm_preannotation_settings(
                {
                    "target_parts": ["Head"],
                    "processing_scope": "image_group",
                    "image_group": "split",
                },
                save=False,
            )
            window.current_image = str(original_image)

            batch_paths = window._vlm_image_paths_for_scope(window._current_vlm_batch_scope())
            self.assertEqual(len(batch_paths), 1)
            self.assertTrue(_same_path(batch_paths[0], crop_image))
            current_paths = window._vlm_image_paths_for_scope("current_image")
            self.assertEqual(len(current_paths), 1)
            self.assertTrue(_same_path(current_paths[0], original_image))
            self.assertEqual(window.btn_vlm_preannotate_current.objectName(), "workbenchVlmPreannotateCurrentButton")
            self.assertEqual(window.btn_vlm_preannotate_batch.objectName(), "workbenchVlmPreannotateBatchButton")
            groups = window._project_image_groups()
            self.assertEqual([Path(path).name for path in groups["original"]], [original_image.name])
            self.assertEqual([Path(path).name for path in groups["split"]], [crop_image.name])
            self.assertEqual([Path(path).name for path in groups["manual"]], [manual_image.name])
        finally:
            window.deleteLater()

    def test_vlm_result_updates_workbench_without_file_list_rebuild(self):
        window = self._make_window()
        try:
            project_dir = self.project_dir / "blocked_selection_project"
            project_dir.mkdir(parents=True, exist_ok=True)
            image_path = project_dir / "specimen.png"
            Image.new("RGB", (120, 80), color=(36, 38, 40)).save(image_path)
            window.project.create_project("review", str(project_dir), template_id=PROJECT_TEMPLATE_GENERIC)
            window.project.add_images([str(image_path)])
            image_key = window.project.project_data["images"][0]
            window.current_image = image_key
            window.canvas.resize(360, 240)
            window.canvas.load_image(str(image_path))
            window.refresh_file_list()
            window.vlm_preannotation_total_images = 1
            window.vlm_preannotation_completed_images = 0
            window.vlm_preannotation_total_steps = 6
            window.vlm_preannotation_completed_steps = 3
            window.vlm_preannotation_current_image_steps_completed = 3
            window.vlm_preannotation_current_image = str(image_path)
            window.vlm_preannotation_records = []
            window.vlm_preannotation_saved_total = 0

            window.engine.predict_base_sam_polygon = lambda *_args, **_kwargs: [
                [20, 20],
                [80, 20],
                [80, 60],
                [20, 60],
            ]

            with patch.object(window, "refresh_file_list", wraps=window.refresh_file_list) as full_refresh:
                window._on_vlm_preannotation_image_result(
                    {
                        "status": "passed",
                        "image_path": str(image_path),
                        "candidates": [
                            {
                                "part": "Head",
                                "box_xyxy": [20.0, 20.0, 80.0, 60.0],
                                "confidence": 0.8,
                                "reason": "visible head",
                            }
                        ],
                        "report_path": str(project_dir / "vlm_report.json"),
                    }
                )
                full_refresh.assert_not_called()

            self.assertEqual(window.canvas.vlm_boxes["Head"], [20.0, 20.0, 80.0, 60.0])
            self.assertEqual(len(window.canvas.polygons["Head"]), 4)
        finally:
            window.deleteLater()

    def test_vlm_auto_box_is_painted_after_refresh(self):
        window = self._make_window()
        try:
            project_dir = self.project_dir / "paint_project"
            project_dir.mkdir(parents=True, exist_ok=True)
            image_path = project_dir / "specimen.png"
            Image.new("RGB", (120, 80), color=(40, 42, 44)).save(image_path)
            window.project.create_project("review", str(project_dir), template_id=PROJECT_TEMPLATE_GENERIC)
            window.project.add_images([str(image_path)])
            image_key = window.project.project_data["images"][0]
            window.current_image = image_key
            window.canvas.resize(360, 240)
            window.canvas.load_image(str(image_path))
            window.project.update_auto_box(
                image_key,
                "Head",
                [20, 20, 80, 60],
                source_meta={"source": "vlm_first_mile", "review_status": "draft"},
                save=False,
            )

            window._refresh_vlm_canvas_if_current(image_key)

            self.assertEqual(window.canvas.vlm_boxes["Head"], [20.0, 20.0, 80.0, 60.0])
            pixmap = window.canvas.grab()
            image = pixmap.toImage()
            vlm_pixels = 0
            for y in range(image.height()):
                for x in range(image.width()):
                    color = image.pixelColor(x, y)
                    if color.red() > 170 and color.blue() > 200 and 45 <= color.green() <= 140:
                        vlm_pixels += 1
            self.assertGreater(vlm_pixels, 20)
        finally:
            window.deleteLater()

    def test_vlm_candidate_writes_box_and_polygon_without_progress_dialog_reentry(self):
        window = self._make_window()
        try:
            image_path = self.project_dir / "specimen.png"
            Image.new("RGB", (120, 80), color=(140, 150, 160)).save(image_path)
            window.project.add_images([str(image_path)])
            image_key = window.project.project_data["images"][0]

            def fake_sam(*_args, **_kwargs):
                return [[10, 12], [50, 12], [50, 44], [10, 44]]

            window.engine.predict_base_sam_polygon = fake_sam
            ok, mode = window._apply_vlm_candidate(
                image_key,
                None,
                {
                    "part": "Head",
                    "box_xyxy": [10.0, 12.0, 50.0, 44.0],
                    "confidence": 0.8,
                    "reason": "visible head",
                },
                {"report_path": str(self.project_dir / "vlm_report.json")},
            )

            self.assertTrue(ok)
            self.assertEqual(mode, "polygon")
            self.assertEqual(window.project.get_auto_boxes(image_key)["Head"], [10.0, 12.0, 50.0, 44.0])
            self.assertEqual(len(window.project.get_labels(image_key)["Head"]), 4)
        finally:
            window.deleteLater()

    def test_vlm_grid_box_is_mapped_before_sam_prompt(self):
        from AntSleap.core.vlm_preannotation import parse_vlm_response

        window = self._make_window()
        try:
            image_path = self.project_dir / "large_specimen.png"
            Image.new("RGB", (1200, 800), color=(140, 150, 160)).save(image_path)
            window.project.add_images([str(image_path)])
            image_key = window.project.project_data["images"][0]
            raw_response = json.dumps(
                {
                    "detections": [
                        {
                            "part": "Head",
                            "bbox_grid_xyxy": [1, 2, 4, 5],
                            "confidence": 0.82,
                        }
                    ]
                }
            )
            candidates, _rejected, _parsed = parse_vlm_response(
                raw_response,
                ["Head"],
                image_size=(1200, 800),
                overlay_size=(600, 400),
                grid_cols=8,
                grid_rows=8,
                min_confidence=0.25,
                default_coordinate_space="grid",
            )
            captured_boxes = []

            def fake_sam(_image_rgb, prompt_box, **_kwargs):
                captured_boxes.append(list(prompt_box))
                return [[150, 200], [600, 200], [600, 500], [150, 500]]

            window.engine.predict_base_sam_polygon = fake_sam
            ok, mode = window._apply_vlm_candidate(
                image_key,
                None,
                candidates[0],
                {"report_path": str(self.project_dir / "vlm_report.json")},
            )

            self.assertTrue(ok)
            self.assertEqual(mode, "polygon")
            self.assertEqual(captured_boxes, [[150.0, 200.0, 600.0, 500.0]])
            self.assertEqual(window.project.get_auto_boxes(image_key)["Head"], [150.0, 200.0, 600.0, 500.0])
            mapping = candidates[0]["coordinate_mapping"]
            self.assertEqual(mapping["source_box"], [1.0, 2.0, 4.0, 5.0])
            self.assertEqual(mapping["coordinate_space"], "grid")
            self.assertEqual(mapping["grid_cols"], 8)
            self.assertEqual(mapping["grid_rows"], 8)
        finally:
            window.deleteLater()

    def test_refresh_file_list_restores_selection_with_project_relative_path(self):
        window = self._make_window()
        try:
            project_dir = self.project_dir / "relative_selection_project"
            project_dir.mkdir(parents=True, exist_ok=True)
            image_path = project_dir / "specimen.png"
            Image.new("RGB", (120, 80), color=(140, 150, 160)).save(image_path)
            window.project.create_project("review", str(project_dir), template_id=PROJECT_TEMPLATE_GENERIC)
            window.project.add_images([str(image_path)])

            window.current_image = os.path.relpath(str(image_path), str(project_dir))
            window.refresh_file_list()

            self.assertIsNotNone(window.file_list.currentItem())
            self.assertTrue(
                window._same_project_image_path(
                    window.file_list.currentItem().data(main_module.Qt.UserRole),
                    str(image_path.resolve()),
                )
            )
        finally:
            window.deleteLater()

    def test_bulk_image_import_uses_background_progress_thread(self):
        window = self._make_window()
        try:
            project_dir = self.project_dir / "bulk_import_project"
            project_dir.mkdir(parents=True, exist_ok=True)
            window.project.create_project("review", str(project_dir), template_id=PROJECT_TEMPLATE_GENERIC)
            image_paths = []
            for index in range(main_module.BACKGROUND_IMAGE_IMPORT_THRESHOLD):
                image_path = project_dir / f"specimen_{index:03d}.png"
                Image.new("RGB", (16, 16), color=(index, 90, 120)).save(image_path)
                image_paths.append(str(image_path))

            starts = []

            class FakeImportThread:
                def __init__(self, project, paths):
                    self.project = project
                    self.paths = list(paths)
                    self.progress_signal = SmokeSignal()
                    self.success_signal = SmokeSignal()
                    self.error_signal = SmokeSignal()
                    self.finished_signal = SmokeSignal()
                    self.deleted = False
                    starts.append(self)

                def isRunning(self):
                    return False

                def start(self):
                    added = self.project.add_images(
                        self.paths,
                        progress_callback=lambda done, total, label: self.progress_signal.emit(done, total, label),
                    )
                    self.success_signal.emit(added, len(self.paths))
                    self.finished_signal.emit()

                def deleteLater(self):
                    self.deleted = True

            with patch.object(image_navigation_module, "ImageImportThread", FakeImportThread):
                started = window._start_image_import(image_paths)

            self.assertTrue(started)
            self.assertEqual(len(starts), 1)
            self.assertEqual(len(starts[0].paths), len(image_paths))
            self.assertTrue(all(_same_path(actual, expected) for actual, expected in zip(starts[0].paths, image_paths)))
            self.assertTrue(starts[0].deleted)
            self.assertIsNone(window.image_import_thread)
            self.assertIsNone(window.image_import_progress_dialog)
            self.assertEqual(len(window.project.project_data["images"]), len(image_paths))
            self.assertEqual(
                window.label_project_images.text(),
                f"PROJECT IMAGES (confirmed 0 · pending 0 · empty/check {len(image_paths)} / {len(image_paths)})",
            )
        finally:
            window.deleteLater()

    def test_external_batch_inference_uses_background_thread_and_single_save(self):
        window = self._make_window()
        try:
            project_dir = self.project_dir / "external_batch_project"
            project_dir.mkdir(parents=True, exist_ok=True)
            window.project.create_project("review", str(project_dir), template_id=PROJECT_TEMPLATE_GENERIC)
            window.project.project_data["taxonomy"] = ["Head"]
            image_paths = []
            for index in range(3):
                image_path = project_dir / f"specimen_{index:03d}.png"
                Image.new("RGB", (16, 16), color=(index, 90, 120)).save(image_path)
                image_paths.append(str(image_path))
            window.project.add_images(image_paths, save=False)
            window.model_backend = main_module.EXTERNAL_BACKEND_ID

            starts = []
            saved_before = window.project.current_project_path
            save_calls = []
            original_save = window.project.save_project

            def counted_save(*args, **kwargs):
                save_calls.append("save")
                return original_save(*args, **kwargs)

            window.project.save_project = counted_save

            class FakeExternalBatchThread:
                def __init__(self, project, backend_config, paths, model_manifest="", lang="en"):
                    self.project = project
                    self.backend_config = dict(backend_config)
                    self.paths = list(paths)
                    self.model_manifest = model_manifest
                    self.lang = lang
                    self.log_signal = SmokeSignal()
                    self.progress_signal = SmokeSignal()
                    self.result_signal = SmokeSignal()
                    self.error_signal = SmokeSignal()
                    self.finished_signal = SmokeSignal()
                    self.deleted = False
                    self._running = False
                    starts.append(self)

                def isRunning(self):
                    return self._running

                def start(self):
                    self._running = True
                    for index, path in enumerate(self.paths, start=1):
                        self.progress_signal.emit(index - 1, len(self.paths), path)
                        self.result_signal.emit(
                            path,
                            {
                                "payload": {
                                    "polygons": {"Head": [[1, 1], [8, 1], [8, 8]]},
                                    "auto_boxes": {"Head": [1, 1, 8, 8]},
                                }
                            },
                        )
                        self.progress_signal.emit(index, len(self.paths), path)
                    self._running = False
                    self.finished_signal.emit()

                def deleteLater(self):
                    self.deleted = True

            with patch.object(prediction_module, "_runtime_parent_backend", lambda *_args, **_kwargs: main_module.EXTERNAL_BACKEND_ID), \
                 patch.object(prediction_module, "themed_yes_no_question", lambda *args, **kwargs: main_module.QMessageBox.Yes), \
                 patch.object(prediction_module, "ExternalBatchInferenceThread", FakeExternalBatchThread):
                window.run_batch_inference()

            self.assertEqual(window.project.current_project_path, saved_before)
            self.assertEqual(len(starts), 1)
            self.assertEqual(len(starts[0].paths), len(image_paths))
            self.assertTrue(all(_same_path(actual, expected) for actual, expected in zip(starts[0].paths, image_paths)))
            self.assertTrue(starts[0].deleted)
            self.assertIsNone(window.external_batch_inference_thread)
            self.assertIsNone(window.external_batch_inference_progress_dialog)
            self.assertEqual(save_calls, ["save"])
            for image_path in image_paths:
                self.assertIn("Head", window.project.get_labels(image_path))
                self.assertEqual(window.project.get_part_description(image_path, "Head"), "Auto-Annotated")
        finally:
            window.deleteLater()

    def test_remove_selected_images_uses_batch_project_remove(self):
        window = self._make_window()
        try:
            project_dir = self.project_dir / "batch_remove_project"
            project_dir.mkdir(parents=True, exist_ok=True)
            window.project.create_project("review", str(project_dir), template_id=PROJECT_TEMPLATE_GENERIC)
            image_paths = []
            for index in range(4):
                image_path = project_dir / f"candidate_{index:03d}.png"
                Image.new("RGB", (16, 16), color=(index, 90, 120)).save(image_path)
                image_paths.append(str(image_path))
            window.project.add_images(image_paths, save=False)
            window.current_image = image_paths[0]
            window.refresh_file_list()

            for index in range(window.file_list.count()):
                item = window.file_list.item(index)
                path = item.data(main_module.Qt.UserRole)
                if any(_same_path(path, candidate) for candidate in image_paths[:3]):
                    item.setSelected(True)

            save_calls = []
            original_save = window.project.save_project

            def counted_save(*args, **kwargs):
                save_calls.append("save")
                return original_save(*args, **kwargs)

            window.project.save_project = counted_save

            with patch.object(image_navigation_module, "themed_yes_no_question", lambda *args, **kwargs: main_module.QMessageBox.Yes):
                window.remove_selected_images()

            self.assertEqual(save_calls, [])
            self.assertTrue(window.project_save_pending)
            self.assertEqual(len(window.project.project_data["images"]), 1)
            self.assertTrue(_same_path(window.project.project_data["images"][0], image_paths[3]))
            self.assertFalse(any(_same_path(path, image_paths[0]) for path in window.project.project_data["labels"]))
            self.assertTrue(_same_path(window.current_image, image_paths[3]))
            window.project_save_timer.stop()
        finally:
            window.deleteLater()

    def test_external_training_uses_background_thread(self):
        window = self._make_window()
        try:
            project_dir = self.project_dir / "external_training_project"
            project_dir.mkdir(parents=True, exist_ok=True)
            window.project.create_project("review", str(project_dir), template_id=PROJECT_TEMPLATE_GENERIC)
            starts = []

            class FakeExternalTrainingThread:
                def __init__(self, project, backend_config):
                    self.project = project
                    self.backend_config = dict(backend_config)
                    self.log_signal = SmokeSignal()
                    self.success_signal = SmokeSignal()
                    self.error_signal = SmokeSignal()
                    self.finished_signal = SmokeSignal()
                    self.deleted = False
                    self._running = False
                    starts.append(self)

                def isRunning(self):
                    return self._running

                def start(self):
                    self._running = True
                    self.log_signal.emit("External backend training started.")
                    self.success_signal.emit(
                        {
                            "contract_json": str(project_dir / "external_runs" / "contract.json"),
                            "model_manifest": str(project_dir / "external_runs" / "model_manifest.json"),
                        }
                    )
                    self._running = False
                    self.finished_signal.emit()

                def deleteLater(self):
                    self.deleted = True

            with patch.object(training_module, "ExternalTrainingThread", FakeExternalTrainingThread):
                window.run_external_training()

            self.assertEqual(len(starts), 1)
            self.assertTrue(starts[0].deleted)
            self.assertIsNone(window.external_training_thread)
            self.assertTrue(window.btn_train.isEnabled())
            self.assertFalse(window.btn_stop_training.isEnabled())
            self.assertEqual(window.progress.value(), 100)
        finally:
            window.deleteLater()

    def test_pdf_evidence_tools_open_on_demand(self):
        window = self._make_window()
        try:
            window.enter_image_workflow()
            self.assertEqual(window.tabs.count(), 1)
            window.open_pdf_evidence_tools()
            self.assertEqual(window.tabs.currentWidget(), window.pdf_widget)
            self.assertEqual(window.tabs.tabText(window.tabs.currentIndex()), "Material Processing Center")
            self.assertEqual(window.tabs.count(), 2)
            self.assertEqual(window.pdf_widget.btn_start_center.text(), "Start Center")
            self.assertEqual(window.pdf_widget.btn_ask_agent.text(), "Ask with current material state")
            self.assertIsNotNone(getattr(main_module, "LiteratureDescriptionDialog", None))
            self.assertEqual(window.pdf_widget.lbl_ext_db.text(), "Result Folder:")
            self.assertEqual(window.pdf_widget.btn_db.text(), "Choose Result Folder")
            self.assertIn("_v2_artifacts", window.pdf_widget.edit_db_path.toolTip())
            self.assertEqual(window.pdf_widget.lbl_ext_db_name.text(), "Database File:")
            self.assertEqual(window.pdf_widget.edit_db_name.text(), "taxamask_literature.db")
            self.assertEqual(window.pdf_widget.btn_browse_db.text(), "Open Database File")
            result_dir = self.project_dir / "pdf_results"
            result_dir.mkdir()
            window.pdf_widget.edit_out_folder.setText(str(result_dir))
            self.assertEqual(
                Path(window.pdf_widget._resolve_extract_db_path("")),
                result_dir / "taxamask_literature.db",
            )
            self.assertEqual(
                Path(window.pdf_widget._resolve_extract_db_path(str(result_dir))),
                result_dir / "taxamask_literature.db",
            )
            self.assertEqual(
                Path(window.pdf_widget._resolve_extract_db_path(str(result_dir / "custom.db"))),
                result_dir / "custom.db",
            )
            window.pdf_widget.edit_db_name.setText("named_run")
            self.assertEqual(
                Path(window.pdf_widget._resolve_extract_db_path(str(result_dir))),
                result_dir / "named_run.db",
            )
            selected_db = result_dir / "selected_review.db"
            selected_db.write_bytes(b"")
            opened = []

            class DummyDatabaseViewer:
                def __init__(self, db_path, *_args, **_kwargs):
                    opened.append(Path(db_path))

                def exec(self):
                    return None

            with patch.object(pdf_widget_module.QFileDialog, "getOpenFileName", return_value=(str(selected_db), "SQLite DB (*.db)")), \
                 patch.object(pdf_widget_module, "DatabaseViewerDialog", DummyDatabaseViewer):
                window.pdf_widget.browse_database()

            self.assertEqual(opened, [selected_db])
            self.assertEqual(Path(window.pdf_widget.edit_db_path.text()), result_dir)
            self.assertEqual(window.pdf_widget.edit_db_name.text(), "selected_review.db")
            window.pdf_widget.edit_out_folder.clear()
            window.pdf_widget.edit_ext_src.clear()
            window.pdf_widget.edit_db_path.clear()
            window.pdf_widget.edit_db_name.setText("taxamask_literature.db")
            self.assertEqual(
                Path(window.pdf_widget._resolve_extract_db_path("")),
                PROJECT_ROOT / "TaxaMask_outputs" / "pdf_extraction" / "taxamask_literature.db",
            )
            context = window.pdf_widget.get_agent_context()
            self.assertEqual(context["source_workbench"], "pdf_evidence")
            self.assertEqual(context["workbench_import_allowed"], "yes")
            self.assertEqual(context["active_material_page_id"], "literature_screening")
            self.assertEqual(context["material_center_label"], "Material Processing Center")
            self.assertEqual(context["intake_pathway_label"], "PDF literature evidence pathway")
            window.pdf_widget.edit_ext_src.setText(str(result_dir))
            window.pdf_widget.tabs.setCurrentIndex(0)
            screening_context = window.pdf_widget.get_agent_context()
            self.assertEqual(screening_context["active_material_page_id"], "literature_screening")
            self.assertNotEqual(
                screening_context["settings_question_focus"],
                "stage_3_figure_extraction_review_and_import_ready_export",
            )
            window.pdf_widget.tabs.setCurrentIndex(1)
            extraction_context = window.pdf_widget.get_agent_context()
            self.assertEqual(extraction_context["active_material_page_id"], "data_extraction")
            self.assertEqual(
                extraction_context["settings_question_focus"],
                "stage_3_figure_extraction_review_and_import_ready_export",
            )
            window.pdf_widget.tabs.setCurrentIndex(0)
            window.pdf_widget.edit_ext_src.clear()
            self.assertEqual(
                context["settings_question_focus"],
                "stage_0_confirm_existing_pdfs_or_discovery_mode",
            )
            self.assertEqual(context["harvest_skill"], "taxonomy-paper-finder")
            self.assertIn("screening-report.json", context["harvest_outputs"])
            self.assertEqual(context["text_llm_key_configured"], "no")
            self.assertEqual(context["text_llm_model"], "gpt-5.4")
            self.assertEqual(context["extract_db_name"], "taxamask_literature.db")
            self.assertEqual(
                Path(context["extract_db_path"]),
                PROJECT_ROOT / "TaxaMask_outputs" / "pdf_extraction" / "taxamask_literature.db",
            )
            window.pdf_widget.edit_api_key.setText("secret-not-sent")
            window.pdf_widget.edit_mllm_api_key.setText("vision-secret-not-sent")
            context = window.pdf_widget.get_agent_context()
            self.assertEqual(context["text_llm_key_configured"], "yes")
            self.assertEqual(context["multimodal_llm_key_configured"], "yes")
            self.assertNotIn("secret-not-sent", str(context))
            self.assertNotIn("vision-secret-not-sent", str(context))
            self.assertEqual(
                context["settings_question_focus"],
                "stage_0_confirm_existing_pdfs_or_discovery_mode",
            )
            prompt = window._pdf_agent_prompt()
            self.assertIn("key、base URL、model", prompt)
            self.assertIn("五个阶段", prompt)
            self.assertIn("每轮只处理当前阶段", prompt)
            self.assertIn("最多问 3 个问题", prompt)
            self.assertIn("需求确认式交互", prompt)
            self.assertIn("taxonomy-paper-finder", prompt)
            self.assertIn("每日推荐、专题检索、精选获取还是批量采集", prompt)
            self.assertIn("下载前必须确认", prompt)
            self.assertNotIn("taxonomy-pdf-harvest", prompt)
            self.assertNotIn("规划时请覆盖这些点", prompt)
        finally:
            window.deleteLater()

    def test_pdf_database_viewer_paginates_figure_records(self):
        db_path = self.project_dir / "paged_figures.db"
        conn = sqlite3.connect(db_path)
        try:
            cur = conn.cursor()
            cur.execute(
                """
                CREATE TABLE figure_records (
                    id INTEGER PRIMARY KEY,
                    image_file_name TEXT,
                    image_file_path TEXT,
                    final_confidence REAL,
                    accepted INTEGER,
                    page_number INTEGER,
                    species_candidate TEXT
                )
                """
            )
            for idx in range(1, 8):
                (self.project_dir / f"fig_{idx}.png").write_bytes(f"image-{idx}".encode("utf-8"))
                cur.execute(
                    """
                    INSERT INTO figure_records
                        (id, image_file_name, image_file_path, final_confidence, accepted, page_number, species_candidate)
                    VALUES (?, ?, ?, 0.9, 1, ?, ?)
                    """,
                    (idx, f"fig_{idx}.png", str(self.project_dir / f"fig_{idx}.png"), idx, f"Species {idx}"),
                )
            conn.commit()
        finally:
            conn.close()

        dialog = pdf_widget_module.DatabaseViewerDialog(str(db_path), lang="en")
        try:
            dialog.page_size_edit.setText("3")
            dialog.apply_page_controls()
            self.assertEqual(dialog.total_rows, 7)
            self.assertEqual(dialog.total_pages, 3)
            self.assertEqual(dialog.table.rowCount(), 3)
            self.assertEqual(dialog.table.item(0, 0).text(), "7")
            self.assertIn("Showing 1-3 of 7 | Page 1/3", dialog.page_status.text())

            dialog.goto_page(2)
            self.assertEqual(dialog.table.item(0, 0).text(), "4")
            self.assertIn("Showing 4-6 of 7 | Page 2/3", dialog.page_status.text())

            dialog.goto_page(3)
            self.assertEqual(dialog.table.rowCount(), 1)
            self.assertEqual(dialog.table.item(0, 0).text(), "1")
            self.assertFalse(dialog.btn_next.isEnabled())
            self.assertTrue(dialog.btn_prev.isEnabled())

            dialog.search_edit.setText("Species 6")
            dialog.apply_filters()
            self.assertEqual(dialog.total_rows, 1)
            self.assertEqual(dialog.table.item(0, 0).text(), "6")

            dialog.table.selectRow(0)
            dialog.human_status_buttons["human_rejected"].setChecked(True)
            dialog.review_note_edit.setText("good dorsal plate")
            dialog.save_current_review()

            def saved_review_row():
                conn = sqlite3.connect(db_path)
                try:
                    return conn.execute(
                        "SELECT human_status, review_note FROM figure_human_reviews WHERE source_table='figure_records' AND record_id=6"
                    ).fetchone()
                finally:
                    conn.close()

            self.assertTrue(self._wait_until(lambda: saved_review_row() == ("human_rejected", "good dorsal plate")))
            row = saved_review_row()
            self.assertEqual(row, ("human_rejected", "good dorsal plate"))

            dialog.search_edit.clear()
            dialog.apply_filters()
            with patch.object(pdf_widget_module, "themed_yes_no_question", return_value=pdf_widget_module.QMessageBox.Yes), \
                 patch.object(pdf_widget_module.QMessageBox, "information"):
                dialog.mark_filtered_import_ready()
            conn = sqlite3.connect(db_path)
            try:
                statuses = dict(
                    conn.execute(
                        "SELECT record_id, human_status FROM figure_human_reviews WHERE source_table='figure_records'"
                    ).fetchall()
                )
                rejected_note = conn.execute(
                    "SELECT review_note FROM figure_human_reviews WHERE source_table='figure_records' AND record_id=6"
                ).fetchone()[0]
            finally:
                conn.close()
            self.assertEqual(statuses[6], "human_rejected")
            self.assertEqual(rejected_note, "good dorsal plate")
            self.assertEqual(
                {record_id: status for record_id, status in statuses.items() if record_id != 6},
                {1: "import_ready", 2: "import_ready", 3: "import_ready", 4: "import_ready", 5: "import_ready", 7: "import_ready"},
            )

            dialog.search_edit.setText("Species 6")
            with patch.object(pdf_widget_module, "themed_yes_no_question", return_value=pdf_widget_module.QMessageBox.No):
                dialog.clear_filters()
            self.assertEqual(dialog.search_edit.text(), "Species 6")
            with patch.object(pdf_widget_module, "themed_yes_no_question", return_value=pdf_widget_module.QMessageBox.Yes):
                dialog.clear_filters()
            self.assertEqual(dialog.search_edit.text(), "")

            dialog.search_edit.setText("Species 6")
            dialog.apply_filters()
            export_path = self.project_dir / "filtered.csv"
            with patch.object(pdf_widget_module.QFileDialog, "getSaveFileName", return_value=(str(export_path), "CSV (*.csv)")), \
                 patch.object(pdf_widget_module.QMessageBox, "information"):
                dialog.export_filtered_csv()
            self.assertIn("Species 6", export_path.read_text(encoding="utf-8-sig"))

            copy_dir = self.project_dir / "copied"
            copy_dir.mkdir()
            with patch.object(pdf_widget_module.QFileDialog, "getExistingDirectory", return_value=str(copy_dir)), \
                 patch.object(pdf_widget_module.QMessageBox, "information"):
                dialog.copy_filtered_images()
            self.assertTrue((copy_dir / "fig_6.png").exists())
        finally:
            dialog.deleteLater()

    def test_pdf_candidate_crop_inherits_parent_provenance(self):
        window = self._make_window()
        try:
            parent_image = self.project_dir / "paper__accepted_000007__figure.jpg"
            crop_image = self.project_dir / "paper__accepted_000007__figure__crop_001.jpg"
            parent_image.write_bytes(b"parent")
            crop_image.write_bytes(b"crop")
            window.project.add_images([str(parent_image), str(crop_image)])
            parent_provenance = {
                "source_type": "pdf_candidate",
                "source_db": str(self.project_dir / "literature.db"),
                "source_ref": {"table": "figure_records", "row_id": 7},
                "pdf_id": 3,
                "pdf_file": "paper.pdf",
                "species_candidate": "Aphaenogaster gamagumayaa",
            }
            window.project.set_image_provenance(str(parent_image), parent_provenance, save=False)

            window._inherit_crop_provenance(
                [
                    {
                        "path": str(crop_image),
                        "source_image": str(parent_image),
                        "crop_index": 1,
                        "crop_box": [10, 20, 80, 100],
                        "source_size": [160, 120],
                    }
                ]
            )

            crop_provenance = window.project.get_image_provenance(str(crop_image))
            self.assertEqual(crop_provenance["source_type"], "pdf_candidate_crop")
            self.assertEqual(crop_provenance["source_ref"]["row_id"], 7)
            self.assertEqual(crop_provenance["species_candidate"], "Aphaenogaster gamagumayaa")
            self.assertEqual(crop_provenance["derived_from"]["crop_box"], [10, 20, 80, 100])
            self.assertTrue(window._is_pdf_candidate_provenance(crop_provenance))
            self.assertEqual(
                window.project.get_image_provenance(str(parent_image))["panel_split_review"]["status"],
                "manual_done",
            )
        finally:
            window.deleteLater()

    def test_plain_image_crop_gets_traceable_provenance_for_grouping(self):
        window = self._make_window()
        try:
            parent_image = self.project_dir / "plain_plate.png"
            crop_image = self.project_dir / "plain_plate__panel_001.jpg"
            parent_image.write_bytes(b"parent")
            crop_image.write_bytes(b"crop")
            window.project.add_images([str(parent_image), str(crop_image)])

            window._inherit_crop_provenance(
                [
                    {
                        "path": str(crop_image),
                        "source_image": str(parent_image),
                        "crop_index": 1,
                        "crop_box": [0, 0, 50, 50],
                        "source_size": [100, 100],
                        "crop_source": "white_separator_panel_split",
                    }
                ]
            )

            crop_provenance = window.project.get_image_provenance(str(crop_image))
            self.assertEqual(crop_provenance["source_type"], "image_crop")
            self.assertTrue(_same_path(crop_provenance["derived_from"]["image_path"], parent_image))
            self.assertEqual(crop_provenance["derived_from"]["crop_source"], "white_separator_panel_split")
            self.assertTrue(window._is_split_crop_image(str(crop_image)))
        finally:
            window.deleteLater()

    def test_crop_from_manual_required_parent_leaves_manual_queue(self):
        window = self._make_window()
        try:
            parent_image = self.project_dir / "manual_plate.png"
            crop_image = self.project_dir / "manual_plate__crop_001.jpg"
            parent_image.write_bytes(b"parent")
            crop_image.write_bytes(b"crop")
            window.project.add_images([str(parent_image), str(crop_image)])
            window._set_panel_split_review(str(parent_image), "manual_required", reason="hard_seam_panel_split")

            window._inherit_crop_provenance(
                [
                    {
                        "path": str(crop_image),
                        "source_image": str(parent_image),
                        "crop_index": 1,
                        "crop_box": [0, 0, 50, 50],
                        "source_size": [100, 100],
                        "crop_source": "hard_seam_panel_split",
                    }
                ]
            )

            parent_review = window.project.get_image_provenance(str(parent_image))["panel_split_review"]
            crop_provenance = window.project.get_image_provenance(str(crop_image))
            self.assertEqual(parent_review["status"], "manual_done")
            self.assertNotIn("panel_split_review", crop_provenance)
            self.assertFalse(window._needs_manual_panel_split(str(parent_image)))
            self.assertFalse(window._needs_manual_panel_split(str(crop_image)))

            window.refresh_file_list()
            list_texts = [window.file_list.item(index).text().strip() for index in range(window.file_list.count())]
            self.assertFalse(any("Manual Split Needed" in text for text in list_texts))
            self.assertTrue(any("Hard-joined Candidates" in text for text in list_texts))
        finally:
            window.deleteLater()

    def test_existing_crop_from_manual_required_parent_is_not_manual_queue(self):
        window = self._make_window()
        try:
            parent_image = self.project_dir / "legacy_manual_plate.png"
            crop_image = self.project_dir / "legacy_manual_plate__crop_001.jpg"
            parent_image.write_bytes(b"parent")
            crop_image.write_bytes(b"crop")
            window.project.add_images([str(parent_image), str(crop_image)])
            window.project.set_image_provenance(
                str(crop_image),
                {
                    "source_type": "image_crop",
                    "derived_from": {"image_path": str(parent_image), "crop_index": 1},
                },
                save=False,
            )
            window._set_panel_split_review(str(parent_image), "manual_required", reason="hard_seam_panel_split")

            self.assertTrue(window._has_split_crops_from_image(str(parent_image)))
            self.assertFalse(window._needs_manual_panel_split(str(parent_image)))
            self.assertFalse(window._needs_manual_panel_split(str(crop_image)))

            window.refresh_file_list()
            list_texts = [window.file_list.item(index).text().strip() for index in range(window.file_list.count())]
            self.assertFalse(any("Manual Split Needed" in text for text in list_texts))
            self.assertTrue(any("Split Crops" in text for text in list_texts))
            self.assertIn(crop_image.name, list_texts)
        finally:
            window.deleteLater()

    def test_user_can_adjust_panel_split_status_from_image_list(self):
        window = self._make_window()
        try:
            image_path = self.project_dir / "status_plate.png"
            image_path.write_bytes(b"image")
            window.project.add_images([str(image_path)])
            window.refresh_file_list()
            for index in range(window.file_list.count()):
                item = window.file_list.item(index)
                if _same_path(item.data(256), image_path):
                    window.file_list.setCurrentItem(item)
                    break

            window.mark_selected_manual_split_needed()
            self.assertTrue(window._needs_manual_panel_split(str(image_path)))
            window.refresh_file_list()
            list_texts = [window.file_list.item(index).text().strip() for index in range(window.file_list.count())]
            self.assertTrue(any("Manual Split Needed" in text for text in list_texts))

            window.mark_selected_manual_split_done()
            self.assertFalse(window._needs_manual_panel_split(str(image_path)))
            self.assertEqual(
                window.project.get_image_provenance(str(image_path))["panel_split_review"]["status"],
                "manual_done",
            )
            window.refresh_file_list()
            list_texts = [window.file_list.item(index).text().strip() for index in range(window.file_list.count())]
            self.assertFalse(any("Manual Split Needed" in text for text in list_texts))
            self.assertTrue(any("Manual Split Done" in text for text in list_texts))

            window.clear_selected_split_status()
            self.assertNotIn("panel_split_review", window.project.get_image_provenance(str(image_path)))
        finally:
            window.deleteLater()

    def test_multi_selected_manual_split_done_moves_to_done_group(self):
        window = self._make_window()
        try:
            image_a = self.project_dir / "manual_a.png"
            image_b = self.project_dir / "manual_b.png"
            image_a.write_bytes(b"a")
            image_b.write_bytes(b"b")
            window.project.add_images([str(image_a), str(image_b)])
            window._set_panel_split_review(str(image_a), "manual_required", reason="hard_seam_panel_split")
            window._set_panel_split_review(str(image_b), "manual_required", reason="hard_seam_panel_split")
            window.refresh_file_list()

            for index in range(window.file_list.count()):
                item = window.file_list.item(index)
                if _same_path(item.data(256), image_a) or _same_path(item.data(256), image_b):
                    item.setSelected(True)

            window.mark_selected_manual_split_done()

            groups = window._project_image_groups()
            self.assertEqual(
                {Path(path).name for path in groups["manual_done"]},
                {image_a.name, image_b.name},
            )
            self.assertEqual(groups["manual"], [])
            list_texts = [window.file_list.item(index).text().strip() for index in range(window.file_list.count())]
            self.assertTrue(any("Manual Split Done" in text for text in list_texts))
            self.assertFalse(any("Manual Split Needed" in text for text in list_texts))
        finally:
            window.deleteLater()

    def test_manual_done_images_can_be_moved_into_split_group(self):
        window = self._make_window()
        try:
            image_path = self.project_dir / "manual_done_plate.png"
            image_path.write_bytes(b"image")
            window.project.add_images([str(image_path)])
            window._set_panel_split_review(str(image_path), "manual_done", reason="user_marked_done")

            self.assertEqual([Path(path).name for path in window._project_image_groups()["manual_done"]], [image_path.name])

            window.move_images_to_group([str(image_path)], "split")
            groups = window._project_image_groups()
            self.assertEqual([Path(path).name for path in groups["split"]], [image_path.name])
            self.assertEqual(groups["manual_done"], [])
            self.assertEqual(
                window.project.get_image_provenance(str(image_path))["manual_image_group"],
                "split",
            )
        finally:
            window.deleteLater()

    def test_rework_shortcut_keeps_annotations_and_advances_in_source_group(self):
        from copy import deepcopy
        from PIL import Image
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from AntSleap.core.project import ProjectManager

        window = self._make_window()
        try:
            window.refresh_model_list = lambda: None
            window.ensure_sam_preloaded = lambda: None
            window.ensure_2d_stl_models_preloaded = lambda: None
            window.enter_image_workflow()
            project = window.project
            # macOS aliases /var to /private/var. Use the same paths as the project loader.
            project_dir = self.project_dir.resolve()
            project.create_project("rework", project_dir)
            project.project_data.update(taxonomy=["Eye"], image_groups={"custom_groups": [
                {"id": "checking", "name": "Review"}, {"id": "rework", "name": "Another group"},
            ]})
            paths = [str(project_dir / f"ant{x}.png") for x in range(4)]
            for path in paths:
                Image.new("RGB", (100, 80), "green").save(path)
            project.add_images(paths, save=False)
            for path in paths:
                project.set_image_provenance(path, {"manual_image_group": "checking", "specimen_code": "ant"}, save=False)
                project.update_label(path, "Eye", [[4, 5], [17, 6], [6, 16]], description_text="Eye surface",
                                     training_source="external_model_prediction", training_review_status="draft",
                                     training_accepted_via="", save=False)
            project.save_project()
            window.current_image = paths[0]
            window.refresh_ui()
            window.refresh_file_list()
            window.show()
            window.activateWindow()
            window.file_list.setFocus()
            self.app.processEvents()
            self.assertFalse(window.shortcut_rework.autoRepeat())
            before = deepcopy(project.project_data["labels"])
            window.canvas.is_drawing = True
            window.btn_rework_image.click()
            self.assertFalse(window._rework_group_id())
            window.canvas.is_drawing = False
            QTest.keyClick(window.file_list, Qt.Key_F8)
            self.app.processEvents()
            group = window._rework_group_id()
            self.assertEqual(group, "rework_2")
            self.assertEqual(window.current_image, paths[1])
            self.assertEqual(window._project_image_groups()[group], paths[:1])
            window.change_language("zh")
            self.assertIn("重做分组", window.btn_rework_image.text())
            window.btn_rework_image.click()
            self.assertEqual(window.current_image, paths[2])
            window._move_to_rework(paths[2:])
            self.assertEqual(window.current_image, paths[2])
            self.assertFalse(window.btn_rework_image.isEnabled())
            self.assertEqual(project.project_data["labels"], before)
            self.assertEqual(window._project_image_groups()[group], paths)
            self.assertTrue(window.project_save_pending)
            window._flush_pending_project_save(force=True)
            restored = ProjectManager()
            restored.load_project(project.current_project_path)
            for path in paths:
                self.assertEqual(restored.get_image_provenance(path)["manual_image_group"], group)
                self.assertEqual(restored.get_image_provenance(path)["specimen_code"], "ant")
                self.assertEqual(restored.get_labels(path), before[path]["parts"])
                self.assertEqual(restored.project_data["labels"][path]["descriptions"], before[path]["descriptions"])
        finally:
            window.hide()
            window.deleteLater()

    def test_custom_image_group_can_collect_images_and_feed_vlm_scope(self):
        window = self._make_window()
        try:
            image_a = self.project_dir / "review_a.png"
            image_b = self.project_dir / "review_b.png"
            image_a.write_bytes(b"a")
            image_b.write_bytes(b"b")
            window.project.add_images([str(image_a), str(image_b)])
            window.project.project_data["image_groups"] = {
                "custom_groups": [{"id": "review_ready", "name": "Review Ready"}]
            }

            window.move_images_to_group([str(image_b)], "review_ready")

            groups = window._project_image_groups()
            self.assertEqual([Path(path).name for path in groups["review_ready"]], [image_b.name])
            self.assertEqual([Path(path).name for path in groups["original"]], [image_a.name])
            self.assertEqual(window._vlm_image_group_label("review_ready"), "Review Ready")

            window.project.set_vlm_preannotation_settings(
                {
                    "target_parts": ["Head"],
                    "processing_scope": "image_group",
                    "image_group": "review_ready",
                },
                save=False,
            )
            self.assertEqual(window._current_vlm_image_group(), "review_ready")
            paths = window._vlm_image_paths_for_scope("image_group")
            self.assertEqual(len(paths), 1)
            self.assertTrue(_same_path(paths[0], image_b))
        finally:
            window.deleteLater()

    def test_labeled_images_sort_to_top_within_custom_image_group(self):
        window = self._make_window()
        try:
            image_a = self.project_dir / "review_unlabeled_a.png"
            image_b = self.project_dir / "review_labeled_b.png"
            image_c = self.project_dir / "review_unlabeled_c.png"
            image_a.write_bytes(b"a")
            image_b.write_bytes(b"b")
            image_c.write_bytes(b"c")
            window.project.add_images([str(image_a), str(image_b), str(image_c)])
            window.project.project_data["image_groups"] = {
                "custom_groups": [{"id": "review_ready", "name": "Review Ready"}]
            }
            window.move_images_to_group([str(image_a), str(image_b), str(image_c)], "review_ready")
            window.project.update_label(
                str(image_b),
                "Head",
                [[1, 1], [4, 1], [4, 4]],
                "reviewed",
                save=False,
            )

            groups = window._project_image_groups()

            self.assertEqual(
                [Path(path).name for path in groups["review_ready"]],
                [image_b.name, image_a.name, image_c.name],
            )
        finally:
            window.deleteLater()

    def test_empty_custom_image_group_is_removed_from_move_targets(self):
        window = self._make_window()
        try:
            image_a = self.project_dir / "review_a.png"
            image_b = self.project_dir / "review_b.png"
            image_a.write_bytes(b"a")
            image_b.write_bytes(b"b")
            window.project.add_images([str(image_a), str(image_b)])
            window.project.project_data["image_groups"] = {
                "custom_groups": [{"id": "review_ready", "name": "Review Ready"}]
            }
            window.project.project_data["vlm_preannotation"] = {
                "target_parts": [],
                "processing_scope": "image_group",
                "image_group": "review_ready",
            }

            window.move_images_to_group([str(image_b)], "review_ready")
            self.assertIn("review_ready", {group_id for group_id, _label in window._image_group_move_target_definitions()})

            window.move_images_to_group([str(image_b)], "original")

            self.assertEqual(window._custom_image_group_definitions(), [])
            self.assertEqual(window.project.project_data["image_groups"]["custom_groups"], [])
            self.assertNotIn("review_ready", {group_id for group_id, _label in window._image_group_move_target_definitions()})
            self.assertEqual(window.project.get_vlm_preannotation_settings()["image_group"], "split")
        finally:
            window.deleteLater()

    def test_file_list_context_menu_shows_new_group_at_top_level_only(self):
        window = self._make_window()
        try:
            image_a = self.project_dir / "menu_a.png"
            image_b = self.project_dir / "menu_b.png"
            Image.new("RGB", (16, 16), color=(120, 80, 40)).save(image_a)
            Image.new("RGB", (16, 16), color=(40, 120, 80)).save(image_b)
            window.project.add_images([str(image_a), str(image_b)])
            window.project.project_data["image_groups"] = {
                "custom_groups": [
                    {"id": "filled_group", "name": "Filled Group"},
                    {"id": "empty_group", "name": "Empty Group"},
                ]
            }
            window.move_images_to_group([str(image_b)], "filled_group")
            window.refresh_file_list()
            for index in range(window.file_list.count()):
                item = window.file_list.item(index)
                if item.data(main_module.Qt.UserRole) and _same_path(item.data(main_module.Qt.UserRole), image_a):
                    window.file_list.setCurrentItem(item)
                    break

            captured_menus = []

            class FakeMenu:
                def __init__(self, *args, **kwargs):
                    self.title = ""
                    self.entries = []
                    captured_menus.append(self)

                def addAction(self, text, *args, **kwargs):
                    self.entries.append(("action", str(text), None))
                    return None

                def addSeparator(self):
                    self.entries.append(("separator", "", None))
                    return None

                def addMenu(self, text):
                    menu = FakeMenu()
                    menu.title = str(text)
                    self.entries.append(("menu", str(text), menu))
                    return menu

                def exec(self, *args, **kwargs):
                    return None

            with patch.object(image_navigation_module, "QMenu", FakeMenu):
                window.show_file_list_context_menu(window.file_list.rect().center())

            root_menu = captured_menus[0]
            top_level_actions = [text for kind, text, _menu in root_menu.entries if kind == "action"]
            self.assertIn("New Image Group", top_level_actions)
            self.assertIn("Move selection to Rework", top_level_actions)
            move_menu = next(menu for kind, text, menu in root_menu.entries if kind == "menu" and text == "Move to Image Group")
            move_actions = [text for kind, text, _menu in move_menu.entries if kind == "action"]
            self.assertNotIn("New Image Group", move_actions)
            self.assertIn("Filled Group", move_actions)
            self.assertNotIn("Empty Group", move_actions)
        finally:
            window.deleteLater()

    def test_legacy_panel_crop_filename_is_grouped_as_split_crop(self):
        window = self._make_window()
        try:
            parent_image = self.project_dir / "legacy_plate.png"
            crop_image = self.project_dir / "legacy_plate__panel_001.jpg"
            unrelated_crop = self.project_dir / "orphan_plate__panel_001.jpg"
            parent_image.write_bytes(b"parent")
            crop_image.write_bytes(b"crop")
            unrelated_crop.write_bytes(b"orphan")
            window.project.add_images([str(parent_image), str(crop_image), str(unrelated_crop)])

            self.assertTrue(window._is_split_crop_image(str(crop_image)))
            self.assertFalse(window._is_split_crop_image(str(unrelated_crop)))

            window.refresh_file_list()
            list_texts = [window.file_list.item(index).text().strip() for index in range(window.file_list.count())]
            self.assertTrue(any("Split Crops" in text for text in list_texts))
            split_index = next(index for index, text in enumerate(list_texts) if "Split Crops" in text)
            self.assertGreater(list_texts.index(crop_image.name), split_index)
        finally:
            window.deleteLater()

    def test_batch_panel_split_starts_worker_without_running_detection_on_ui_thread(self):
        window = self._make_window()
        try:
            source_images = []
            for index in range(3):
                source_image = self.project_dir / f"background_plate_{index:03d}.jpg"
                Image.new("RGB", (80, 60), (100 + index, 120, 140)).save(source_image)
                source_images.append(str(source_image))
            window.project.add_images(source_images)
            SmokeBatchPanelSplitThread.instances.clear()
            messages = []

            with patch.object(panel_split_module, "BatchPanelSplitThread", SmokeBatchPanelSplitThread), \
                 patch.object(panel_split_module, "themed_yes_no_question", lambda *args, **kwargs: main_module.QMessageBox.Yes), \
                 patch.object(workers_module, "detect_panel_crops") as detect_mock, \
                 patch.object(main_module.QMessageBox, "information", lambda *args: messages.append(args)):
                window.batch_split_panel_images()

                self.assertEqual(len(SmokeBatchPanelSplitThread.instances), 1)
                worker = SmokeBatchPanelSplitThread.instances[0]
                self.assertEqual(len(worker.source_images), len(source_images))
                self.assertTrue(
                    all(
                        _same_path(actual, expected)
                        for actual, expected in zip(worker.source_images, source_images)
                    )
                )
                self.assertEqual(len(worker.reserved_output_paths), len(source_images))
                self.assertTrue(
                    all(
                        _same_path(actual, expected)
                        for actual, expected in zip(
                            worker.reserved_output_paths, source_images
                        )
                    )
                )
                self.assertTrue(worker.wait_for_result_ack)
                self.assertTrue(worker.started)
                self.assertTrue(worker.isRunning())
                self.assertIs(window.batch_panel_split_thread, worker)
                self.assertIsNotNone(window.batch_panel_split_progress_dialog)
                self.assertFalse(window.btn_batch_split_panels.isEnabled())
                detect_mock.assert_not_called()

                # The native QThread can stop just before its queued finished
                # callback runs. Do not allow a second batch in that gap.
                worker.running = False
                window.batch_split_panel_images()
                self.assertEqual(len(SmokeBatchPanelSplitThread.instances), 1)
                self.assertTrue(any("already running" in str(args[2]).lower() for args in messages if len(args) > 2))

                worker.finish({"cancelled": False, "processed": 0, "total": len(source_images)})

            self.assertTrue(worker.deleted)
            self.assertIsNone(window.batch_panel_split_thread)
            self.assertIsNone(window.batch_panel_split_progress_dialog)
            self.assertTrue(window.btn_batch_split_panels.isEnabled())
        finally:
            window.deleteLater()

    def test_batch_panel_split_blocks_while_project_task_is_running(self):
        window = self._make_window()
        try:
            source_image = self.project_dir / "busy_plate.jpg"
            Image.new("RGB", (80, 60), (120, 130, 140)).save(source_image)
            window.project.add_images([str(source_image)])
            window.inf_thread = SmokeThread()
            window.inf_thread.start()
            messages = []

            with patch.object(
                panel_split_module,
                "themed_yes_no_question",
                side_effect=AssertionError("confirmation must not open while inference is running"),
            ), patch.object(
                main_module.QMessageBox,
                "information",
                lambda *args: messages.append(args),
            ):
                window.batch_split_panel_images()

            self.assertIsNone(window.batch_panel_split_thread)
            self.assertTrue(any("Batch Inference" in str(args[2]) for args in messages if len(args) > 2))
        finally:
            window.inf_thread = None
            window.deleteLater()

    def test_batch_panel_split_worker_writes_complete_jpegs_and_summary(self):
        source_image = self.project_dir / "worker_plate.png"
        image = Image.new("RGB", (120, 80), (30, 40, 50))
        image.paste((180, 160, 140), (60, 0, 120, 80))
        image.save(source_image)
        detections = [
            {"box": [0, 0, 60, 80], "source": "white_separator_panel_split"},
            {"box": [60, 0, 120, 80], "source": "white_separator_panel_split"},
        ]
        progress_events = []
        image_results = []
        errors = []
        summaries = []
        worker = workers_module.BatchPanelSplitThread([str(source_image)])
        worker.progress_signal.connect(lambda done, total, path: progress_events.append((done, total, path)))
        worker.image_result_signal.connect(image_results.append)
        worker.error_signal.connect(lambda path, message: errors.append((path, message)))
        worker.finished_signal.connect(summaries.append)

        with patch.object(workers_module, "detect_panel_crops", return_value=detections):
            worker.run()

        self.assertEqual(errors, [])
        self.assertEqual([(done, total) for done, total, _path in progress_events], [(0, 1), (1, 1)])
        self.assertEqual(len(image_results), 1)
        result = image_results[0]
        self.assertEqual(result["review_status"], "auto_split")
        self.assertEqual(len(result["crop_records"]), 2)
        staged_paths = []
        for record in result["crop_records"]:
            output_path = Path(record["path"])
            staged_path = Path(record["staged_path"])
            staged_paths.append(staged_path)
            self.assertFalse(output_path.exists())
            self.assertTrue(staged_path.is_file())
            with Image.open(staged_path) as crop:
                self.assertEqual(crop.format, "JPEG")
                self.assertEqual(crop.size, (60, 80))

        promoted_records = workers_module.promote_staged_panel_crops(
            result["crop_records"],
            worker.reserved_output_identities,
        )
        self.assertEqual(len(promoted_records), 2)
        self.assertTrue(all(not staged_path.exists() for staged_path in staged_paths))
        for record in promoted_records:
            self.assertNotIn("staged_path", record)
            output_path = Path(record["path"])
            self.assertTrue(output_path.is_file())
            with Image.open(output_path) as crop:
                self.assertEqual(crop.format, "JPEG")
                self.assertEqual(crop.size, (60, 80))
        self.assertEqual(list(self.project_dir.glob(".worker_plate__panel_*.tmp")), [])
        self.assertEqual(len(summaries), 1)
        self.assertEqual(summaries[0]["processed"], 1)
        self.assertEqual(summaries[0]["total"], 1)
        self.assertEqual(summaries[0]["crop_count"], 2)
        self.assertFalse(summaries[0]["cancelled"])

    def test_batch_panel_split_cancel_without_result_ack_discards_staging(self):
        source_image = self.project_dir / "cancel_without_ack.png"
        Image.new("RGB", (100, 60), (90, 110, 130)).save(source_image)
        detections = [
            {"box": [0, 0, 50, 60], "source": "white_separator_panel_split"},
        ]
        image_results = []
        worker = workers_module.BatchPanelSplitThread(
            [str(source_image)],
            wait_for_result_ack=True,
        )

        def cancel_without_ack(result):
            image_results.append(result)
            worker.cancel()

        worker.image_result_signal.connect(cancel_without_ack)
        with patch.object(workers_module, "detect_panel_crops", return_value=detections):
            worker.run()

        self.assertEqual(len(image_results), 1)
        staged_path = Path(image_results[0]["crop_records"][0]["staged_path"])
        self.assertFalse(staged_path.exists())
        self.assertFalse(Path(image_results[0]["crop_records"][0]["path"]).exists())
        self.assertTrue(worker.summary["cancelled"])

    def test_batch_panel_split_processing_error_remains_retryable(self):
        window = self._make_window()
        try:
            source_image = self.project_dir / "retryable_plate.jpg"
            Image.new("RGB", (80, 60), (120, 130, 140)).save(source_image)
            window.project.add_images([str(source_image)])
            messages = []

            with patch.object(workers_module, "detect_panel_crops", side_effect=OSError("decode failed")), \
                 patch.object(panel_split_module, "themed_yes_no_question", lambda *args, **kwargs: main_module.QMessageBox.Yes), \
                 patch.object(main_module.QMessageBox, "information", lambda *args: messages.append(args)):
                window.batch_split_panel_images()
                self.assertTrue(self._wait_until(lambda: window.batch_panel_split_thread is None, timeout=10.0))

            review = window.project.get_image_provenance(str(source_image))["panel_split_review"]
            self.assertEqual(review["status"], "retryable_error")
            self.assertIn("decode failed", review["reason"])
            retry_candidates = window._candidate_panel_split_sources()
            self.assertEqual(len(retry_candidates), 1)
            self.assertTrue(_same_path(retry_candidates[0], source_image))
            self.assertTrue(
                any("retryable failures: 1" in str(args[2]).lower() for args in messages if len(args) > 2),
                repr(messages),
            )
        finally:
            window.deleteLater()

    def test_batch_panel_split_reserved_missing_output_uses_new_suffix(self):
        source_image = self.project_dir / "reserved_plate.png"
        reserved_output = self.project_dir / "reserved_plate__panel_001.jpg"
        Image.new("RGB", (100, 60), (90, 110, 130)).save(source_image)
        detections = [
            {"box": [0, 0, 50, 60], "source": "white_separator_panel_split"},
        ]
        image_results = []
        worker = workers_module.BatchPanelSplitThread(
            [str(source_image)],
            reserved_output_paths=[str(reserved_output)],
        )
        worker.image_result_signal.connect(image_results.append)

        with patch.object(workers_module, "detect_panel_crops", return_value=detections):
            worker.run()

        self.assertEqual(len(image_results), 1)
        staged_record = image_results[0]["crop_records"][0]
        self.assertEqual(Path(staged_record["path"]).name, "reserved_plate__panel_001_2.jpg")
        self.assertFalse(reserved_output.exists())
        promoted = workers_module.promote_staged_panel_crops(
            [staged_record],
            worker.reserved_output_identities,
        )
        self.assertEqual(Path(promoted[0]["path"]).name, "reserved_plate__panel_001_2.jpg")
        self.assertTrue(Path(promoted[0]["path"]).is_file())
        self.assertFalse(reserved_output.exists())

    def test_batch_panel_split_metadata_failure_removes_promoted_file(self):
        window = self._make_window()
        try:
            source_image = self.project_dir / "metadata_failure_plate.jpg"
            staged_crop = self.project_dir / ".metadata_failure_plate__panel_pending.tmp"
            final_crop = self.project_dir / "metadata_failure_plate__panel_001.jpg"
            Image.new("RGB", (100, 60), (90, 110, 130)).save(source_image)
            Image.new("RGB", (50, 60), (90, 110, 130)).save(staged_crop, format="JPEG")
            window.project.add_images([str(source_image)])
            original_provenance = {"source_type": "manual_import", "note": "preserve me"}
            window.project.set_image_provenance(str(source_image), original_provenance)
            SmokeBatchPanelSplitThread.instances.clear()

            with patch.object(panel_split_module, "BatchPanelSplitThread", SmokeBatchPanelSplitThread), \
                 patch.object(panel_split_module, "themed_yes_no_question", lambda *args, **kwargs: main_module.QMessageBox.Yes), \
                 patch.object(main_module.QMessageBox, "critical", lambda *args, **kwargs: None), \
                 patch.object(window, "_set_panel_split_review", side_effect=RuntimeError("metadata update failed")):
                window.batch_split_panel_images()
                worker = SmokeBatchPanelSplitThread.instances[0]
                worker.image_result_signal.emit(
                    {
                        "source_image": str(source_image),
                        "detections": [
                            {"box": [0, 0, 50, 60], "source": "white_separator_panel_split"},
                        ],
                        "crop_records": [
                            {
                                "path": str(final_crop),
                                "staged_path": str(staged_crop),
                                "source_image": str(source_image),
                                "crop_index": 1,
                                "crop_box": [0, 0, 50, 60],
                                "source_size": [100, 60],
                                "crop_source": "white_separator_panel_split",
                            }
                        ],
                        "review_status": "auto_split",
                        "review_reason": "white_separator_panel_split",
                        "error": "",
                    }
                )
                self.assertTrue(worker.cancel_requested)
                worker.finish({"cancelled": True, "processed": 1, "total": 1})

            self.assertEqual(worker.result_acknowledgements, 1)
            self.assertFalse(staged_crop.exists())
            self.assertFalse(final_crop.exists())
            self.assertEqual(window.project.get_image_provenance(str(source_image)), original_provenance)
            self.assertFalse(any(_same_path(path, final_crop) for path in window.project.project_data["images"]))
        finally:
            window.deleteLater()

    def test_batch_panel_split_save_failure_rolls_back_pending_result(self):
        window = self._make_window()
        try:
            source_image = self.project_dir / "save_failure_plate.jpg"
            staged_crop = self.project_dir / ".save_failure_plate__panel_pending.tmp"
            final_crop = self.project_dir / "save_failure_plate__panel_001.jpg"
            Image.new("RGB", (100, 60), (90, 110, 130)).save(source_image)
            Image.new("RGB", (50, 60), (90, 110, 130)).save(staged_crop, format="JPEG")
            window.project.add_images([str(source_image)])
            original_provenance = window.project.get_image_provenance(str(source_image))
            SmokeBatchPanelSplitThread.instances.clear()

            with patch.object(panel_split_module, "BatchPanelSplitThread", SmokeBatchPanelSplitThread), \
                 patch.object(panel_split_module, "themed_yes_no_question", lambda *args, **kwargs: main_module.QMessageBox.Yes), \
                 patch.object(main_module.QMessageBox, "critical", lambda *args, **kwargs: None):
                window.batch_split_panel_images()
                worker = SmokeBatchPanelSplitThread.instances[0]
                with patch.object(window.project, "save_project", side_effect=OSError("database unavailable")):
                    worker.image_result_signal.emit(
                        {
                            "source_image": str(source_image),
                            "detections": [
                                {"box": [0, 0, 50, 60], "source": "white_separator_panel_split"},
                            ],
                            "crop_records": [
                                {
                                    "path": str(final_crop),
                                    "staged_path": str(staged_crop),
                                    "source_image": str(source_image),
                                    "crop_index": 1,
                                    "crop_box": [0, 0, 50, 60],
                                    "source_size": [100, 60],
                                    "crop_source": "white_separator_panel_split",
                                }
                            ],
                            "review_status": "auto_split",
                            "review_reason": "white_separator_panel_split",
                            "error": "",
                        }
                    )
                self.assertTrue(worker.cancel_requested)
                worker.finish({"cancelled": True, "processed": 1, "total": 1})

            self.assertEqual(worker.result_acknowledgements, 1)
            self.assertFalse(staged_crop.exists())
            self.assertFalse(final_crop.exists())
            self.assertEqual(window.project.get_image_provenance(str(source_image)), original_provenance)
            self.assertFalse(any(_same_path(path, final_crop) for path in window.project.project_data["images"]))
        finally:
            window.deleteLater()

    def test_batch_panel_split_merges_per_image_results_and_reports_progress(self):
        window = self._make_window()
        try:
            split_source = self.project_dir / "progress_split_plate.jpg"
            skipped_source = self.project_dir / "progress_plain_plate.jpg"
            generated_crop = self.project_dir / "progress_split_plate__panel_001.jpg"
            Image.new("RGB", (120, 80), (90, 110, 130)).save(split_source)
            Image.new("RGB", (120, 80), (140, 150, 160)).save(skipped_source)
            Image.new("RGB", (50, 60), (90, 110, 130)).save(generated_crop)
            window.project.add_images([str(split_source), str(skipped_source)])
            SmokeBatchPanelSplitThread.instances.clear()
            messages = []

            with patch.object(panel_split_module, "BatchPanelSplitThread", SmokeBatchPanelSplitThread), \
                 patch.object(panel_split_module, "themed_yes_no_question", lambda *args, **kwargs: main_module.QMessageBox.Yes), \
                 patch.object(main_module.QMessageBox, "information", lambda *args: messages.append(args)):
                window.batch_split_panel_images()
                worker = SmokeBatchPanelSplitThread.instances[0]
                progress = window.batch_panel_split_progress_dialog

                worker.progress_signal.emit(1, 2, str(split_source))
                self.assertEqual(progress.value(), 1)
                self.assertIn("1/2", progress.labelText())
                self.assertIn(split_source.name, progress.labelText())

                worker.image_result_signal.emit(
                    {
                        "source_image": str(split_source),
                        "detections": [
                            {
                                "box": [0, 0, 50, 60],
                                "source": "white_separator_panel_split",
                            }
                        ],
                        "crop_records": [
                            {
                                "path": str(generated_crop),
                                "source_image": str(split_source),
                                "crop_index": 1,
                                "crop_box": [0, 0, 50, 60],
                                "source_size": [120, 80],
                                "crop_source": "white_separator_panel_split",
                            }
                        ],
                        "review_status": "auto_split",
                        "review_reason": "white_separator_panel_split",
                        "error": "",
                    }
                )
                worker.progress_signal.emit(2, 2, str(skipped_source))
                worker.image_result_signal.emit(
                    {
                        "source_image": str(skipped_source),
                        "detections": [],
                        "crop_records": [],
                        "error": "",
                    }
                )
                worker.finish({"cancelled": False, "processed": 2, "total": 2})

            self.assertEqual(worker.result_acknowledgements, 2)
            self.assertTrue(any(_same_path(path, generated_crop) for path in window.project.project_data["images"]))
            split_review = window.project.get_image_provenance(str(split_source))["panel_split_review"]
            skipped_review = window.project.get_image_provenance(str(skipped_source))["panel_split_review"]
            self.assertEqual(split_review["status"], "auto_split")
            self.assertEqual(skipped_review["status"], "skipped")
            crop_provenance = window.project.get_image_provenance(str(generated_crop))
            self.assertTrue(_same_path(crop_provenance["derived_from"]["image_path"], split_source))
            self.assertEqual(crop_provenance["derived_from"]["crop_source"], "white_separator_panel_split")
            self.assertTrue(any("1 crop(s) from 1 image(s)" in str(args[2]) for args in messages if len(args) > 2))
            self.assertIsNone(window.batch_panel_split_thread)
            self.assertIsNone(window.batch_panel_split_progress_dialog)
        finally:
            window.deleteLater()

    def test_batch_panel_split_cancel_keeps_only_completed_results(self):
        window = self._make_window()
        try:
            first_source = self.project_dir / "cancel_first_plate.jpg"
            queued_source = self.project_dir / "cancel_queued_plate.jpg"
            completed_crop = self.project_dir / "cancel_first_plate__panel_001.jpg"
            Image.new("RGB", (120, 80), (90, 110, 130)).save(first_source)
            Image.new("RGB", (120, 80), (140, 150, 160)).save(queued_source)
            Image.new("RGB", (50, 60), (90, 110, 130)).save(completed_crop)
            window.project.add_images([str(first_source), str(queued_source)])
            SmokeBatchPanelSplitThread.instances.clear()
            messages = []

            with patch.object(panel_split_module, "BatchPanelSplitThread", SmokeBatchPanelSplitThread), \
                 patch.object(panel_split_module, "themed_yes_no_question", lambda *args, **kwargs: main_module.QMessageBox.Yes), \
                 patch.object(main_module.QMessageBox, "information", lambda *args: messages.append(args)):
                window.batch_split_panel_images()
                worker = SmokeBatchPanelSplitThread.instances[0]
                worker.image_result_signal.emit(
                    {
                        "source_image": str(first_source),
                        "detections": [
                            {
                                "box": [0, 0, 50, 60],
                                "source": "white_separator_panel_split",
                            }
                        ],
                        "crop_records": [
                            {
                                "path": str(completed_crop),
                                "source_image": str(first_source),
                                "crop_index": 1,
                                "crop_box": [0, 0, 50, 60],
                                "source_size": [120, 80],
                                "crop_source": "white_separator_panel_split",
                            }
                        ],
                        "review_status": "auto_split",
                        "review_reason": "white_separator_panel_split",
                        "error": "",
                    }
                )

                window.batch_panel_split_progress_dialog.canceled.emit()
                self.assertTrue(worker.cancel_requested)
                worker.finish({"cancelled": True, "processed": 1, "total": 2})

            self.assertEqual(worker.result_acknowledgements, 1)
            images = list(window.project.project_data["images"])
            self.assertTrue(any(_same_path(path, completed_crop) for path in images))
            self.assertEqual(window.project.get_image_provenance(str(first_source))["panel_split_review"]["status"], "auto_split")
            self.assertNotIn("panel_split_review", window.project.get_image_provenance(str(queued_source)))
            self.assertTrue(any("stopped after 1/2" in str(args[2]).lower() for args in messages if len(args) > 2))
            self.assertIsNone(window.batch_panel_split_thread)
            self.assertIsNone(window.batch_panel_split_progress_dialog)
            self.assertTrue(window.btn_batch_split_panels.isEnabled())
        finally:
            window.deleteLater()

    def test_batch_panel_split_stale_result_discards_staging_and_acknowledges(self):
        window = self._make_window()
        try:
            source_image = self.project_dir / "stale_source.jpg"
            final_crop = self.project_dir / "stale_source__panel_001.jpg"
            staged_crop = self.project_dir / ".stale_source__panel_pending.tmp"
            Image.new("RGB", (80, 60), (120, 130, 140)).save(source_image)
            Image.new("RGB", (40, 60), (120, 130, 140)).save(staged_crop, format="JPEG")
            window.project.add_images([str(source_image)])
            SmokeBatchPanelSplitThread.instances.clear()

            with patch.object(panel_split_module, "BatchPanelSplitThread", SmokeBatchPanelSplitThread), \
                 patch.object(panel_split_module, "themed_yes_no_question", lambda *args, **kwargs: main_module.QMessageBox.Yes), \
                 patch.object(main_module.QMessageBox, "information", lambda *args, **kwargs: None):
                window.batch_split_panel_images()
                worker = SmokeBatchPanelSplitThread.instances[0]
                stale_result = {
                    "source_image": str(source_image),
                    "detections": [
                        {"box": [0, 0, 40, 60], "source": "white_separator_panel_split"},
                    ],
                    "crop_records": [
                        {
                            "path": str(final_crop),
                            "staged_path": str(staged_crop),
                            "source_image": str(source_image),
                            "crop_index": 1,
                            "crop_box": [0, 0, 40, 60],
                            "source_size": [80, 60],
                            "crop_source": "white_separator_panel_split",
                        }
                    ],
                    "review_status": "auto_split",
                    "review_reason": "white_separator_panel_split",
                    "error": "",
                }

                with patch.object(window, "_project_task_context_matches", return_value=False):
                    worker.image_result_signal.emit(stale_result)

                self.assertFalse(staged_crop.exists())
                self.assertFalse(final_crop.exists())
                self.assertTrue(worker.cancel_requested)
                self.assertEqual(worker.result_acknowledgements, 1)
                self.assertNotIn("panel_split_review", window.project.get_image_provenance(str(source_image)))
                worker.finish({"cancelled": True, "processed": 0, "total": 1})

            self.assertIsNone(window.batch_panel_split_thread)
            self.assertIsNone(window.batch_panel_split_progress_dialog)
        finally:
            window.deleteLater()

    def test_batch_panel_split_rollback_preserves_source_dirty_state(self):
        window = self._make_window()
        try:
            source_image = str(self.project_dir / "concurrent_source.jpg")
            generated_crop = str(self.project_dir / "concurrent_source__panel_001.jpg")
            Image.new("RGB", (80, 60), (120, 130, 140)).save(source_image)
            Image.new("RGB", (40, 60), (120, 130, 140)).save(generated_crop)
            window.project.add_images([source_image, generated_crop], save=False)
            window.project._sqlite_dirty_images = {source_image, generated_crop}
            window.project._sqlite_label_dirty_images = {source_image, generated_crop}

            window._rollback_batch_panel_split_checkpoint(
                {
                    "pending_generated_crop_paths": [generated_crop],
                    "pending_source_provenance": {
                        source_image: {"existed": False, "value": {}},
                    },
                    "crop_records": [{"path": generated_crop}],
                    "pending_crop_records": [{"path": generated_crop}],
                }
            )

            self.assertIn(source_image, window.project._sqlite_dirty_images)
            self.assertIn(source_image, window.project._sqlite_label_dirty_images)
            self.assertNotIn(generated_crop, window.project._sqlite_dirty_images)
            self.assertNotIn(generated_crop, window.project._sqlite_label_dirty_images)
            self.assertFalse(Path(generated_crop).exists())
        finally:
            window.deleteLater()

    def test_batch_panel_split_candidates_skip_previously_processed_sources(self):
        window = self._make_window()
        try:
            split_source = self.project_dir / "already_split_plate.jpg"
            existing_crop = self.project_dir / "already_split_plate__panel_001.jpg"
            skipped_source = self.project_dir / "already_checked_plain_plate.jpg"
            untouched_source = self.project_dir / "new_plate.jpg"
            for path in (split_source, existing_crop, skipped_source, untouched_source):
                Image.new("RGB", (40, 30), (120, 130, 140)).save(path)
            window.project.add_images([str(split_source), str(existing_crop), str(skipped_source), str(untouched_source)])
            window.project.set_image_provenance(
                str(existing_crop),
                {
                    "source_type": "image_crop",
                    "derived_from": {
                        "image_path": str(split_source),
                        "crop_index": 1,
                        "crop_source": "white_separator_panel_split",
                    },
                },
                save=False,
            )
            window._set_panel_split_review(str(skipped_source), "skipped", reason="no_split_detected")

            with patch.object(
                window.project,
                "get_image_provenance",
                side_effect=AssertionError("candidate scan must stay linear and use project_data"),
            ):
                candidates = window._candidate_panel_split_sources()

            self.assertEqual(len(candidates), 1)
            self.assertTrue(_same_path(candidates[0], untouched_source))

            window._clear_panel_split_review(str(split_source))
            with patch.object(
                window.project,
                "get_image_provenance",
                side_effect=AssertionError("candidate scan must stay linear and use project_data"),
            ):
                rerun_candidates = window._candidate_panel_split_sources()

            self.assertEqual(len(rerun_candidates), 2)
            self.assertTrue(any(_same_path(path, split_source) for path in rerun_candidates))
            self.assertTrue(any(_same_path(path, untouched_source) for path in rerun_candidates))
            self.assertFalse(any(_same_path(path, skipped_source) for path in rerun_candidates))
        finally:
            window.deleteLater()

    def test_batch_panel_split_rerun_failure_keeps_source_eligible_with_existing_crop(self):
        window = self._make_window()
        try:
            source_image = self.project_dir / "rerun_failure_plate.jpg"
            existing_crop = self.project_dir / "rerun_failure_plate__panel_001.jpg"
            Image.new("RGB", (80, 60), (120, 130, 140)).save(source_image)
            Image.new("RGB", (40, 60), (120, 130, 140)).save(existing_crop)
            window.project.add_images([str(source_image), str(existing_crop)])
            window.project.set_image_provenance(
                str(existing_crop),
                {
                    "source_type": "image_crop",
                    "derived_from": {
                        "image_path": str(source_image),
                        "crop_index": 1,
                        "crop_source": "white_separator_panel_split",
                    },
                },
                save=False,
            )
            window._set_panel_split_review(
                str(source_image),
                "auto_split",
                reason="white_separator_panel_split",
            )
            self.assertEqual(window._candidate_panel_split_sources(), [])

            window._clear_panel_split_review(str(source_image))
            rerun_candidates = window._candidate_panel_split_sources()
            self.assertEqual(len(rerun_candidates), 1)
            self.assertTrue(_same_path(rerun_candidates[0], source_image))
            SmokeBatchPanelSplitThread.instances.clear()

            with patch.object(panel_split_module, "BatchPanelSplitThread", SmokeBatchPanelSplitThread), \
                 patch.object(panel_split_module, "themed_yes_no_question", lambda *args, **kwargs: main_module.QMessageBox.Yes), \
                 patch.object(main_module.QMessageBox, "information", lambda *args, **kwargs: None):
                window.batch_split_panel_images()
                worker = SmokeBatchPanelSplitThread.instances[0]
                worker.image_result_signal.emit(
                    {
                        "source_image": str(source_image),
                        "detections": [],
                        "crop_records": [],
                        "review_status": "retryable_error",
                        "review_reason": "processing_error: decode failed",
                        "error": "decode failed",
                    }
                )
                worker.finish(
                    {
                        "cancelled": False,
                        "processed": 1,
                        "total": 1,
                        "failed": 1,
                    }
                )

            provenance = window.project.get_image_provenance(str(source_image))
            self.assertEqual(provenance["panel_split_review"]["status"], "retryable_error")
            self.assertTrue(provenance["panel_split_rerun_requested"])
            retry_candidates = window._candidate_panel_split_sources()
            self.assertEqual(len(retry_candidates), 1)
            self.assertTrue(_same_path(retry_candidates[0], source_image))
            self.assertEqual(worker.result_acknowledgements, 1)
        finally:
            window.deleteLater()

    def test_batch_panel_split_sqlite_roundtrip_preserves_traceability(self):
        window = self._make_window()
        try:
            project_dir = self.project_dir / "panel_split_sqlite_project"
            project_dir.mkdir(parents=True, exist_ok=True)
            project_path = window.project.create_project(
                "panel_split_roundtrip",
                str(project_dir),
                template_id=PROJECT_TEMPLATE_GENERIC,
            )
            source_image = project_dir / "sqlite_plate.png"
            Image.new("RGB", (100, 60), (90, 110, 130)).save(source_image)
            window.project.add_images([str(source_image)])
            detections = [
                {"box": [0, 0, 50, 60], "source": "white_separator_panel_split"},
            ]

            with patch.object(workers_module, "detect_panel_crops", return_value=detections), \
                 patch.object(panel_split_module, "themed_yes_no_question", lambda *args, **kwargs: main_module.QMessageBox.Yes), \
                 patch.object(main_module.QMessageBox, "information", lambda *args, **kwargs: None):
                window.batch_split_panel_images()
                self.assertTrue(self._wait_until(lambda: window.batch_panel_split_thread is None, timeout=10.0))

            generated = [
                path
                for path in window.project.project_data["images"]
                if not _same_path(path, source_image)
            ]
            self.assertEqual(len(generated), 1)
            generated_crop = generated[0]
            source_uid = window.project.get_image_uid(str(source_image), create=False)
            crop_uid = window.project.get_image_uid(generated_crop, create=False)
            self.assertTrue(source_uid)
            self.assertTrue(crop_uid)
            self.assertNotEqual(source_uid, crop_uid)

            reloaded = type(window.project)()
            reloaded.load_project(project_path)
            reloaded_source_review = reloaded.get_image_provenance(str(source_image))["panel_split_review"]
            reloaded_crop_provenance = reloaded.get_image_provenance(generated_crop)
            self.assertEqual(reloaded_source_review["status"], "auto_split")
            self.assertTrue(
                _same_path(reloaded_crop_provenance["derived_from"]["image_path"], source_image)
            )
            self.assertEqual(
                reloaded_crop_provenance["derived_from"]["crop_source"],
                "white_separator_panel_split",
            )
            self.assertEqual(reloaded.get_image_uid(str(source_image), create=False), source_uid)
            self.assertEqual(reloaded.get_image_uid(generated_crop, create=False), crop_uid)

            active_project = window.project
            try:
                window.project = reloaded
                self.assertEqual(window._candidate_panel_split_sources(), [])
            finally:
                window.project = active_project
        finally:
            window.deleteLater()

    def test_batch_panel_split_no_results_closes_progress_and_does_not_import(self):
        window = self._make_window()
        try:
            source_image = self.project_dir / "no_separator_plate.jpg"
            Image.new("RGB", (80, 60), (120, 130, 140)).save(source_image)
            window.project.add_images([str(source_image)])
            SmokeBatchPanelSplitThread.instances.clear()
            messages = []

            with patch.object(panel_split_module, "BatchPanelSplitThread", SmokeBatchPanelSplitThread), \
                 patch.object(panel_split_module, "themed_yes_no_question", lambda *args, **kwargs: main_module.QMessageBox.Yes), \
                 patch.object(window, "_start_image_import") as import_mock, \
                 patch.object(main_module.QMessageBox, "information", lambda *args: messages.append(args)):
                window.batch_split_panel_images()
                worker = SmokeBatchPanelSplitThread.instances[0]
                progress = window.batch_panel_split_progress_dialog
                worker.image_result_signal.emit(
                    {
                        "source_image": str(source_image),
                        "detections": [],
                        "crop_records": [],
                        "error": "",
                    }
                )
                worker.finish({"cancelled": False, "processed": 1, "total": 1})

            self.assertEqual(worker.result_acknowledgements, 1)
            import_mock.assert_not_called()
            self.assertEqual(window.project.get_image_provenance(str(source_image))["panel_split_review"]["status"], "skipped")
            self.assertTrue(
                any("No panel crops were detected" in str(args[2]) for args in messages if len(args) > 2),
                repr(messages),
            )
            self.assertFalse(progress.isVisible())
            self.assertTrue(worker.deleted)
            self.assertIsNone(window.batch_panel_split_thread)
            self.assertIsNone(window.batch_panel_split_progress_dialog)
            self.assertTrue(window.btn_batch_split_panels.isEnabled())
        finally:
            window.deleteLater()

    def test_batch_panel_split_adds_white_and_hard_seam_candidate_crops(self):
        window = self._make_window()
        try:
            parent_image = self.project_dir / "paper__accepted_000008__figure.jpg"
            image = Image.new("RGB", (420, 260), "white")
            image.paste((118, 92, 70), (0, 0, 200, 260))
            image.paste((188, 194, 184), (220, 0, 420, 260))
            image.save(parent_image)

            hard_seam_image = self.project_dir / "paper__accepted_000009__figure.jpg"
            hard_image = Image.new("RGB", (420, 260), (118, 92, 70))
            hard_image.paste((188, 194, 184), (210, 0, 420, 260))
            hard_image.save(hard_seam_image)

            window.project.add_images([str(parent_image), str(hard_seam_image)])
            window.project.set_image_provenance(
                str(parent_image),
                {
                    "source_type": "pdf_candidate",
                    "source_ref": {"table": "figure_records", "row_id": 8},
                    "species_candidate": "Aphaenogaster test",
                },
                save=False,
            )
            with patch.object(panel_split_module, "themed_yes_no_question", lambda *args, **kwargs: main_module.QMessageBox.Yes):
                with patch.object(main_module.QMessageBox, "information", lambda *args, **kwargs: None):
                    window.batch_split_panel_images()
                    self.assertTrue(self._wait_until(lambda: window.batch_panel_split_thread is None, timeout=10.0))

            images = list(window.project.project_data["images"])
            self.assertTrue(_same_path(images[0], parent_image))
            self.assertTrue(_same_path(images[1], hard_seam_image))
            generated_paths = images[2:]
            self.assertGreaterEqual(len(generated_paths), 3)
            white_generated = [
                generated
                for generated in generated_paths
                if Path(generated).name.startswith("paper__accepted_000008__figure__panel_")
            ]
            hard_generated = [
                generated
                for generated in generated_paths
                if Path(generated).name.startswith("paper__accepted_000009__figure__panel_")
            ]
            self.assertGreaterEqual(len(white_generated), 1)
            self.assertEqual(len(hard_generated), 2)
            for generated in white_generated:
                self.assertTrue(Path(generated).name.startswith("paper__accepted_000008__figure__panel_"))
                provenance = window.project.get_image_provenance(generated)
                self.assertEqual(provenance["source_type"], "pdf_candidate_crop")
                self.assertEqual(provenance["derived_from"]["crop_source"], "white_separator_panel_split")
                self.assertTrue(window._is_split_crop_image(generated))
                self.assertFalse(window._needs_manual_panel_split(generated))
            for generated in hard_generated:
                provenance = window.project.get_image_provenance(generated)
                self.assertEqual(provenance["source_type"], "image_crop")
                self.assertEqual(provenance["derived_from"]["crop_source"], "hard_seam_panel_split")
                self.assertTrue(window._is_split_crop_image(generated))
                self.assertFalse(window._needs_manual_panel_split(generated))
            hard_review = window.project.get_image_provenance(str(hard_seam_image))["panel_split_review"]
            self.assertEqual(hard_review["status"], "candidate_split")
            self.assertEqual(hard_review["reason"], "hard_seam_panel_split_candidate")

            groups = window._project_image_groups()
            self.assertEqual({Path(path).name for path in groups["hard_candidates"]}, {Path(path).name for path in hard_generated})
            self.assertFalse(any(Path(path).name in {Path(item).name for item in hard_generated} for path in groups["split"]))

            list_texts = [window.file_list.item(index).text().strip() for index in range(window.file_list.count())]
            original_index = next(index for index, text in enumerate(list_texts) if "Original Images" in text)
            split_index = next(index for index, text in enumerate(list_texts) if "Split Crops" in text)
            hard_index = next(index for index, text in enumerate(list_texts) if "Hard-joined Candidates" in text)
            self.assertLess(original_index, split_index)
            self.assertLess(split_index, hard_index)
            for generated in white_generated:
                self.assertGreater(list_texts.index(Path(generated).name), split_index)
                self.assertLess(list_texts.index(Path(generated).name), hard_index)
            for generated in hard_generated:
                self.assertGreater(list_texts.index(Path(generated).name), hard_index)
            self.assertFalse(any("Manual Split Needed" in text for text in list_texts))
        finally:
            window.deleteLater()

    def test_batch_panel_split_does_not_force_equal_grid_from_labels(self):
        window = self._make_window()
        try:
            source_image = self.project_dir / "letter_guided_plate.jpg"
            image = Image.new("RGB", (520, 420), (152, 168, 145))
            draw = ImageDraw.Draw(image)
            try:
                font = ImageFont.truetype("arial.ttf", 34)
            except Exception:
                font = ImageFont.load_default(size=34)
            fills = [
                (126, 104, 78),
                (185, 172, 132),
                (92, 118, 96),
                (164, 150, 112),
            ]
            for row in range(2):
                for col in range(2):
                    x0 = col * 260
                    y0 = row * 210
                    draw.rectangle((x0, y0, x0 + 259, y0 + 209), fill=fills[row * 2 + col])
                    draw.ellipse((x0 + 80, y0 + 55, x0 + 205, y0 + 160), fill=(80 + row * 30, 68 + col * 28, 48))
            for letter, pos in zip("ABCD", [(12, 10), (272, 10), (12, 220), (272, 220)]):
                draw.text(pos, letter, fill=(255, 255, 255), font=font)
            image.save(source_image)
            window.project.add_images([str(source_image)])

            with patch.object(panel_split_module, "themed_yes_no_question", lambda *args, **kwargs: main_module.QMessageBox.Yes):
                with patch.object(main_module.QMessageBox, "information", lambda *args, **kwargs: None):
                    window.batch_split_panel_images()
                    self.assertTrue(self._wait_until(lambda: window.batch_panel_split_thread is None, timeout=10.0))

            generated_paths = list(window.project.project_data["images"])[1:]
            self.assertEqual(generated_paths, [])
            source_review = window.project.get_image_provenance(str(source_image))["panel_split_review"]
            self.assertEqual(source_review["status"], "skipped")
            self.assertEqual(source_review["reason"], "no_split_detected")
            groups = window._project_image_groups()
            self.assertEqual(groups["hard_candidates"], [])
        finally:
            window.deleteLater()

    def test_literature_context_prefers_image_artifact_db_over_current_pdf_widget_db(self):
        window = self._make_window()
        try:
            right_db = self.project_dir / "right_run.db"
            wrong_db = self.project_dir / "wrong_run.db"
            source_image = self.project_dir / "right_run_v2_artifacts" / "figure_images" / "paper_source.png"
            exported_image = self.project_dir / "right_run_v2_artifacts" / "accepted_figures" / "paper__accepted_000007__paper_source.png"
            source_image.parent.mkdir(parents=True)
            exported_image.parent.mkdir(parents=True)
            source_image.write_bytes(b"source")
            exported_image.write_bytes(b"exported")

            self._create_literature_db(right_db, source_image, pdf_id=3, figure_id=7)
            stats_dir = self.project_dir / "right_run_v2_artifacts" / "stats"
            stats_dir.mkdir(parents=True)
            with open(stats_dir / "paper_import_ready_figures.csv", "w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=[
                        "pdf_file_id",
                        "figure_id",
                        "status",
                        "pdf_name",
                        "page_number",
                        "species_candidate",
                        "final_confidence",
                        "category",
                        "review_status",
                        "source_image_path",
                        "exported_image_path",
                        "exported_image_name",
                    ],
                )
                writer.writeheader()
                writer.writerow(
                    {
                        "pdf_file_id": 3,
                        "figure_id": 7,
                        "status": "accepted",
                        "pdf_name": "paper.pdf",
                        "page_number": 2,
                        "species_candidate": "Aphaenogaster gamagumayaa",
                        "final_confidence": 0.91,
                        "category": "taxonomic",
                        "review_status": "accepted",
                        "source_image_path": str(source_image),
                        "exported_image_path": str(exported_image),
                        "exported_image_name": exported_image.name,
                    }
                )

            wrong_image = self.project_dir / "wrong_run_v2_artifacts" / "accepted_figures" / exported_image.name
            wrong_image.parent.mkdir(parents=True)
            wrong_image.write_bytes(b"wrong")
            self._create_literature_db(wrong_db, wrong_image, pdf_id=9, figure_id=7, species="Wrong species")

            window.project.add_images([str(exported_image)])
            window.current_image = str(exported_image)
            window._ensure_pdf_widget()
            window.pdf_widget.edit_db_path.setText(str(wrong_db))

            db_path, context, reason = window._resolve_current_literature_context()

            self.assertEqual(Path(db_path), right_db)
            self.assertEqual(reason, "")
            self.assertTrue(context["available"])
            self.assertEqual(context["pdf_file_id"], 3)
            self.assertEqual(context["species_candidate"], "Aphaenogaster gamagumayaa")
        finally:
            window.deleteLater()

    def test_manual_image_can_reference_same_taxon_literature_db(self):
        window = self._make_window()
        try:
            output_db = self.project_dir / "TaxaMask_outputs" / "pdf_extraction" / "taxamask_literature.db"
            output_db.parent.mkdir(parents=True, exist_ok=True)
            literature_image = self.project_dir / "paper_source.jpg"
            manual_image = self.project_dir / "manual_camera_image.jpg"
            literature_image.write_bytes(b"literature")
            manual_image.write_bytes(b"manual")
            self._create_literature_db(output_db, literature_image)
            window._ensure_pdf_widget()
            window.pdf_widget.edit_db_path.setText(str(output_db))

            window.project.project_data["images"] = [str(manual_image)]
            window.project.project_data["labels"] = {
                str(manual_image): {
                    "parts": {},
                    "descriptions": {},
                    "taxon": "Aphaenogaster gamagumayaa",
                    "genus": "Aphaenogaster gamagumayaa",
                }
            }
            window.current_image = str(manual_image)
            window.genus_combo.addItem("Aphaenogaster gamagumayaa")
            window.genus_combo.setCurrentText("Aphaenogaster gamagumayaa")

            db_path, context, reason = window._resolve_current_literature_context()

            self.assertEqual(Path(db_path), output_db)
            self.assertEqual(reason, "")
            self.assertTrue(context["available"])
            self.assertEqual(context["species_candidate"], "Aphaenogaster gamagumayaa")
            self.assertEqual(context["link_mode"], "taxon_match_not_image_provenance")
            self.assertIsNone(context["figure_id"])
        finally:
            window.deleteLater()

    def test_manual_image_finds_literature_db_from_other_project_pdf_image(self):
        window = self._make_window()
        try:
            literature_db = self.project_dir / "pdf_results" / "custom_literature.db"
            literature_db.parent.mkdir(parents=True, exist_ok=True)
            literature_image = self.project_dir / "paper_source.jpg"
            manual_image = self.project_dir / "manual_camera_image.jpg"
            literature_image.write_bytes(b"literature")
            manual_image.write_bytes(b"manual")
            self._create_literature_db(literature_db, literature_image)

            window._ensure_pdf_widget()
            window.pdf_widget.edit_db_path.clear()
            window.pdf_widget.edit_db_name.setText("taxamask_literature.db")
            window.project.project_data["images"] = [str(literature_image), str(manual_image)]
            window.project.project_data["labels"] = {
                str(literature_image): {"parts": {}, "descriptions": {}},
                str(manual_image): {
                    "parts": {},
                    "descriptions": {},
                    "taxon": "Aphaenogaster gamagumayaa",
                    "genus": "Aphaenogaster gamagumayaa",
                },
            }
            window.project.set_image_provenance(
                str(literature_image),
                {
                    "source_type": "pdf_candidate",
                    "source_db": str(literature_db),
                    "source_ref": {"table": "figure_records", "row_id": 7},
                    "species_candidate": "Aphaenogaster gamagumayaa",
                },
                save=False,
            )
            window.current_image = str(manual_image)
            window.genus_combo.addItem("Aphaenogaster gamagumayaa")
            window.genus_combo.setCurrentText("Aphaenogaster gamagumayaa")

            db_path, context, reason = window._resolve_current_literature_context()

            self.assertEqual(Path(db_path), literature_db)
            self.assertEqual(reason, "")
            self.assertTrue(context["available"])
            self.assertEqual(context["link_mode"], "taxon_match_not_image_provenance")
        finally:
            window.deleteLater()

    def test_manual_image_can_choose_literature_db_when_auto_paths_are_missing(self):
        window = self._make_window()
        try:
            literature_db = self.project_dir / "external_pdf_results" / "chosen_literature.db"
            literature_db.parent.mkdir(parents=True, exist_ok=True)
            literature_image = self.project_dir / "paper_source.jpg"
            manual_image = self.project_dir / "manual_camera_image.jpg"
            literature_image.write_bytes(b"literature")
            manual_image.write_bytes(b"manual")
            self._create_literature_db(literature_db, literature_image)

            window._ensure_pdf_widget()
            window.pdf_widget.edit_db_path.clear()
            window.pdf_widget.edit_db_name.setText("taxamask_literature.db")
            window.project.project_data["images"] = [str(manual_image)]
            window.project.project_data["labels"] = {
                str(manual_image): {
                    "parts": {},
                    "descriptions": {},
                    "taxon": "Aphaenogaster gamagumayaa",
                    "genus": "Aphaenogaster gamagumayaa",
                },
            }
            window.current_image = str(manual_image)
            window.genus_combo.addItem("Aphaenogaster gamagumayaa")
            window.genus_combo.setCurrentText("Aphaenogaster gamagumayaa")

            with patch.object(main_module.QFileDialog, "getOpenFileName", return_value=(str(literature_db), "SQLite Database (*.db)")):
                db_path, context, reason = window._choose_literature_db_for_current_taxon()

            self.assertEqual(Path(db_path), literature_db)
            self.assertEqual(reason, "")
            self.assertTrue(context["available"])
            self.assertEqual(context["link_mode"], "taxon_match_not_image_provenance")
            self.assertEqual(Path(window.pdf_widget.edit_db_path.text()), literature_db.parent)
            self.assertEqual(window.pdf_widget.edit_db_name.text(), literature_db.name)
        finally:
            window.deleteLater()

    def test_literature_dialog_exposes_structured_and_raw_text_layers(self):
        context = {
            "source_db": str(self.project_dir / "literature.db"),
            "pdf_file_id": 3,
            "pdf_file": "paper.pdf",
            "species_candidate": "Aphaenogaster gamagumayaa",
        }
        structured = [
            {
                "taxon_name": "Aphaenogaster gamagumayaa",
                "caste_or_stage": "worker",
                "part_label": "触角/柄节",
                "part_key": "antenna_scape",
                "source_pages": [4],
                "source_block_refs": ["p004_b0009"],
                "confidence": 0.91,
                "review_status": "auto_extracted",
                "description_text": "Scapes elongate and slim.",
            }
        ]
        raw = [
            {
                "file_name": "paper.pdf",
                "page_number": 4,
                "block_ref": "p004_b0009",
                "llm_taxon_name": "Aphaenogaster gamagumayaa",
                "llm_role": "morphological_description",
                "llm_confidence": 0.82,
                "text_content": "Scape is remarkably elongate in workers.",
            }
        ]

        with patch.object(main_window_dialogs_module, "query_literature_part_descriptions", return_value=structured), \
             patch.object(main_window_dialogs_module, "query_literature_text_blocks", return_value=raw):
            dialog = main_module.LiteratureDescriptionDialog(
                db_path=str(self.project_dir / "literature.db"),
                context=context,
                image_path=str(self.project_dir / "image.jpg"),
                current_part="scape",
                taxon_hint="Aphaenogaster gamagumayaa",
                parent=None,
                lang="en",
            )
        try:
            self.assertEqual(dialog.result_tabs.tabText(0), "Structured Descriptions")
            self.assertEqual(dialog.result_tabs.tabText(1), "Raw Text Blocks")
            self.assertEqual(dialog.raw_scope_combo.itemText(0), "Current Taxon First")
            self.assertEqual(dialog.btn_replace.text(), "Replace Current Description")
            self.assertEqual(dialog.btn_append.text(), "Append to Current Description")
            self.assertEqual(dialog.table.rowCount(), 1)
            self.assertEqual(dialog.raw_table.rowCount(), 1)
            dialog.result_tabs.setCurrentWidget(dialog.raw_table)
            self.assertIn("remarkably elongate", dialog.selected_description_text())
            self.assertEqual(dialog.selected_source()["source"], "pdf_text_block")
        finally:
            dialog.deleteLater()

    def test_literature_dialog_chinese_action_buttons_are_explicit(self):
        context = {
            "source_db": str(self.project_dir / "literature.db"),
            "pdf_file_id": 3,
            "pdf_file": "paper.pdf",
            "species_candidate": "Aphaenogaster gamagumayaa",
        }
        with patch.object(main_window_dialogs_module, "query_literature_part_descriptions", return_value=[]), \
             patch.object(main_window_dialogs_module, "query_literature_text_blocks", return_value=[]):
            dialog = main_module.LiteratureDescriptionDialog(
                db_path=str(self.project_dir / "literature.db"),
                context=context,
                image_path=str(self.project_dir / "image.jpg"),
                current_part="scape",
                taxon_hint="Aphaenogaster gamagumayaa",
                parent=None,
                lang="zh",
            )
        try:
            self.assertEqual(dialog.btn_replace.text(), "替换当前描述")
            self.assertEqual(dialog.btn_append.text(), "追加到当前描述末尾")
        finally:
            dialog.deleteLater()

    def test_pdf_multimodal_same_as_text_shows_effective_text_settings(self):
        window = self._make_window()
        try:
            window.open_pdf_evidence_tools()
            widget = window.pdf_widget
            widget.edit_api_key.setText("text-key")
            widget.edit_base_url.setText("https://example.test/v1")
            widget.edit_model.setText("gpt-5.4")
            responses_index = widget.combo_api_protocol.findData("responses")
            widget.combo_api_protocol.setCurrentIndex(responses_index)
            widget.chk_remember_api_key.setChecked(True)
            widget.check_mllm_same_as_text.setChecked(False)
            widget.edit_mllm_api_key.setText("old-vision-key")
            widget.edit_mllm_base_url.setText("https://old-vision.test/v1")
            widget.edit_mllm_model.setText("old-vision-model")

            widget.check_mllm_same_as_text.setChecked(True)
            self.app.processEvents()

            self.assertEqual(widget.edit_mllm_api_key.text(), "text-key")
            self.assertEqual(widget.edit_mllm_base_url.text(), "https://example.test/v1")
            self.assertEqual(widget.edit_mllm_model.text(), "gpt-5.4")
            self.assertEqual(widget.combo_mllm_api_protocol.currentData(), "responses")
            self.assertTrue(widget.chk_remember_mllm_api_key.isChecked())
            config = widget._current_multimodal_api_settings()
            self.assertEqual(config["api_key"], "text-key")
            self.assertEqual(config["base_url"], "https://example.test/v1")
            self.assertEqual(config["model"], "gpt-5.4")
            context = widget.get_agent_context()
            self.assertEqual(context["multimodal_llm_uses_text_provider"], "yes")
            self.assertEqual(context["multimodal_llm_model"], "gpt-5.4")
            self.assertEqual(context["multimodal_llm_api_protocol"], "responses")
        finally:
            window.deleteLater()

    def test_multimodal_connection_test_uses_nontrivial_generated_png(self):
        worker = LLMConnectionTestWorker(
            "multimodal",
            {"api_key": "k", "base_url": "https://example.test/v1", "model": "vision"},
        )
        prefix = "data:image/png;base64,"
        self.assertTrue(worker.test_image_data_url.startswith(prefix))
        png = base64.b64decode(worker.test_image_data_url[len(prefix):])
        image = Image.open(io.BytesIO(png))
        self.assertEqual(image.size, (128, 96))
        self.assertGreater(len(png), 200)
        self.assertGreaterEqual(worker.TEST_MAX_OUTPUT_TOKENS, 256)
        self.assertNotIn("JSON", str(worker._vision_content_chat()))

    def test_connection_test_accepts_reasoning_content_when_chat_content_is_empty(self):
        worker = LLMConnectionTestWorker(
            "multimodal",
            {"api_key": "k", "base_url": "https://example.test/v1", "model": "vision"},
        )
        text, finish_reason = worker._extract_chat_completions_text(
            {
                "choices": [
                    {
                        "finish_reason": "length",
                        "message": {
                            "content": "",
                            "reasoning_content": "The image shows a red square and a blue circle.",
                        },
                    }
                ]
            }
        )

        self.assertEqual(finish_reason, "length")
        self.assertIn("red square", text)
        self.assertGreaterEqual(worker.TEST_MAX_OUTPUT_TOKENS, 1024)

    def test_stl_project_open_path_registers_views_into_labeling_workbench(self):
        window = self._make_window()
        try:
            preload_events = []
            window.ensure_sam_preloaded = lambda: preload_events.append("preload")
            source = self.project_dir / "stl_source"
            source.mkdir()
            Image.new("RGB", (32, 24), "red").save(source / "01_0101_02_dorsal.png")

            stl_project = StlRenderedProjectManager()
            stl_path = stl_project.create_project("stl_smoke", self.project_dir / "stl_smoke")
            stl_project.import_rendered_view_directory(source, copy_files=True, known_views=["dorsal"])
            (self.project_dir / "review").mkdir()
            window.project.create_project("review", str(self.project_dir / "review"), template_id=PROJECT_TEMPLATE_GENERIC)

            self.assertTrue(window._is_stl_project_file(stl_path))
            with patch.object(main_module.QFileDialog, "getOpenFileName", return_value=(stl_path, "JSON (*.json)")):
                window.open_project()

            self.assertEqual(window.active_project_kind, "image")
            self.assertEqual(window.tabs.currentWidget(), window.workbench_widget)
            self.assertEqual(window.tabs.count(), 1)
            self.assertEqual(len(window.project.project_data["images"]), 1)
            image_path = window.project.project_data["images"][0]
            provenance = window.project.get_image_provenance(image_path)
            self.assertEqual(provenance["source_type"], "stl_rendered_view")
            self.assertEqual(window.project.project_data["labels"][image_path]["review_mode"], "stl_rendered_view")
            self.assertTrue(_same_path(window._active_recent_project_path(), stl_path))
            self.assertTrue(_same_path(window.config.values["last_project_path"], stl_path))
            context = window._collect_image_workbench_agent_context()
            self.assertEqual(context["project_source_kind"], "stl")
            self.assertTrue(_same_path(context["project_path"], stl_path))
            self.assertEqual(context["review_project_path"], window.project.current_project_path)
            self.assertIn("STL rendered-view project", window._start_console_project_summary()[0])
            self.assertIn("1 STL rendered 2D view", window._start_console_image_summary()[0])
            self.assertTrue(self._wait_until(lambda: preload_events == ["preload"]))
            self.assertEqual(preload_events, ["preload"])
            self.assertIsNone(window.sam_worker)
            self.assertIsNone(window.sam_thread)
        finally:
            window.deleteLater()


if __name__ == "__main__":
    unittest.main()

import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from AntSleap.core.blink_dataset import BlinkTrajectoryDataset
from AntSleap.core.blink_heatmap_dataset import BlinkHeatmapDataset
from AntSleap.core.dataset import TwoStageDataset
from AntSleap.core.project import ProjectManager
from AntSleap.core.project_integrity_bridge import _confirmed_label_snapshot
from AntSleap.core.training_preflight import build_training_preflight
from AntSleap.ui.main_window_dialogs import BlinkEntryDialog, ExportDialog
from AntSleap.ui.main_window_workers import DatasetExportThread


class ReviewWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.project = ProjectManager()
        self.manifest = self.project.create_project("review", self.root)
        self.taxonomy = ["Head", "Eye", "Abdomen"]
        self.project.project_data.update(taxonomy=self.taxonomy, locator_scope=self.taxonomy)
        self.images = [str(self.root / name) for name in ("head.png", "draft.png")]
        for path, color in zip(self.images, ("white", "green")):
            Image.new("RGB", (90, 80), color).save(path)
        self.project.add_images(self.images, save=False)
        self.draft = dict(training_source="blink_expert", training_review_status="draft", training_accepted_via="")
        for index, part in enumerate(("Head", "Eye", "Eye::2.1", "Eye::2.2")):
            x = 14 * index + 5
            self.project.update_label(self.images[0], part, [[x, 3], [x+9, 3], [x, 14]],
                                      part, save=False, **(self.draft if index == 3 else {}))
        self.project.update_label(self.images[1], "Eye", [[5, 5], [25, 5], [5, 14]], "eye", save=False, **self.draft)
        self.entry = self.project.project_data["labels"][self.images[0]]

    def test_visibility_per_view_controls_review_training_and_export(self):
        from AntSleap.core.training_truth import resolve_part_training_trust
        p = self.project
        path, other = self.images
        p.set_part_visibility(path, "Head", "partial", save=False)
        p.set_part_visibility(path, "Eye::2.1", "uncertain", save=False)
        p.set_part_visibility(path, "Abdomen", "not_visible", save=False)
        p.set_part_visibility(other, "Abdomen", "absent", save=False)
        p.verify_image_labels(path, save=False)
        self.assertEqual(resolve_part_training_trust(self.entry, "Eye::2.2")["state"], "draft")
        p.save_project(force=True)
        saved = ProjectManager()
        saved.load_project(self.manifest)
        self.assertEqual(saved.get_part_visibility(path, "Eye"), "uncertain")
        self.assertEqual(saved.get_part_visibility(path, "Eye::2.2"), "uncertain")
        self.assertEqual(saved.get_part_visibility(other, "Eye"), "unassessed")
        self.assertEqual(saved.get_part_visibility(other, "Abdomen"), "absent")
        self.assertEqual(saved.get_part_visibility(path, "Abdomen"), "not_visible")
        self.assertEqual(len(saved.get_labels(path)), 4)
        preflight = build_training_preflight(self.images, saved.project_data["labels"], self.taxonomy, self.taxonomy)
        for stage in ("parts_samples", "locator_samples"):
            self.assertEqual(set(preflight[stage][0][1]["parts"]), {"Head"})
        snapshot, _ = _confirmed_label_snapshot(saved, path, "uid")
        self.assertEqual(set(json.loads(snapshot)["parts"]), {"Head"})
        self.assertEqual(json.loads(snapshot)["visibility"]["Head"], "partial")
        out = self.root / "visibility"
        saved.export_coco(out)
        self.assertEqual(len(json.loads((out / "annotations.json").read_text(encoding="utf8"))["annotations"]), 1)
        states = json.loads((out / "visibility.json").read_text(encoding="utf8"))
        self.assertEqual(next(row for row in states if row["image"] == "head.png")["visibility"]["Abdomen"], "not_visible")
        saved.set_part_visibility(path, "Eye", "visible", save=False)
        self.assertEqual(set(saved._export_contours(path, "confirmed")[0]), {"Head", "Eye"})
        saved.rename_taxonomy_part("Eye", "Compound eye", save=False)
        self.assertEqual(saved.get_part_visibility(path, "Compound eye::2.1"), "visible")
        saved.set_part_visibility(path, "Compound eye", "unassessed", save=False)
        self.assertEqual(saved.get_part_visibility(path, "Compound eye"), "unassessed")

    def test_missing_parts_and_incomplete_fragments_are_ignored(self):
        result = build_training_preflight(self.images, self.project.project_data["labels"], self.taxonomy, self.taxonomy)
        self.assertEqual(len(result["parts_samples"]), 1)
        self.assertEqual(set(result["parts_samples"][0][1]["parts"]), {"Head", "Eye"})
        sample = TwoStageDataset(result["locator_samples"], self.taxonomy, mode="locator", input_size=(64, 64))[0]
        self.assertEqual(sample[3].tolist(), [1, 1, 0])
        snapshot, _ = _confirmed_label_snapshot(self.project, self.images[0], "uid")
        self.assertEqual(set(json.loads(snapshot)["parts"]), {"Head", "Eye"})

    def test_exports_do_not_create_empty_negatives_and_keep_fragment_ids(self):
        for kind in ("coco", "yolo", "multimodal_dataset"):
            out = self.root / kind
            count = getattr(self.project, "export_" + kind)(str(out))
            self.assertEqual(count, 2 if kind == "multimodal_dataset" else 1)
            self.assertFalse(list(out.rglob("draft.png")))
        coco = json.loads((self.root / "coco/annotations.json").read_text(encoding="utf8"))
        self.assertEqual(len(coco["annotations"]), 2)
        self.assertEqual(len((self.root / "yolo/labels/head.txt").read_text().splitlines()), 2)
        rows = (self.root / "multimodal_dataset/multimodal_dataset.jsonl").read_text(encoding="utf8").splitlines()
        self.assertEqual({json.loads(r)["review_status"] for r in rows}, {"confirmed"})
        self.project.export_coco(str(self.root / "all"), review_scope="all")
        anns = json.loads((self.root / "all/annotations.json").read_text(encoding="utf8"))["annotations"]
        eye = next(a for a in anns if a["instance_id"] == 2)
        self.assertEqual(eye["review_status"], "mixed")
        self.assertEqual(len(eye["segmentation"]), 2)
        self.project.verify_image_labels(self.images[0], save=False)
        self.project.export_yolo(str(self.root / "reviewed"))
        rows = json.loads((self.root / "reviewed/instances.json").read_text(encoding="utf8"))
        self.assertEqual([r["fragment_id"] for r in rows if r["instance_id"] == 2], [1, 2])

    def test_export_dialog_scope_and_nonempty_destination(self):
        dlg = ExportDialog(lang="zh")
        self.assertEqual(dlg.get_review_scope(), "confirmed")
        dlg.scope_combo.setCurrentIndex(dlg.scope_combo.findData("draft"))
        out = self.root / "old"
        out.mkdir()
        (out / "annotations.json").write_text("existing")
        worker = DatasetExportThread(self.project, str(out), "coco", review_scope=dlg.get_review_scope())
        failures = []
        worker.error_signal.connect(failures.append)
        worker.run()
        self.assertFalse(failures)
        self.assertEqual((out / "annotations.json").read_text(), "existing")
        data = json.loads((Path(worker.output_dir) / "annotations.json").read_text(encoding="utf8"))
        self.assertEqual([a["review_status"] for a in data["annotations"]], ["draft", "draft"])

    def test_blink_route_uses_category_and_keeps_individual_contours(self):
        dialog = BlinkEntryDialog(self.images[0], self.taxonomy, "Eye::2.2",
                                  [{"part": "Head", "source": "manual", "box": [0, 0, 70, 70]}],
                                  remembered_parent_map={"Eye": "Head"})
        self.assertEqual(dialog.get_session_spec(self.images[0])["target_part"], "Eye::2.2")
        self.entry["trajectories"] = {
            key: {"frames": [{"box": [1, 1, 10, 10]}],
                  "parent_context": {"parent_part": "Head", "parent_box": [0, 0, 75, 70]}}
            for key in ("Eye", "Eye::2.1", "Eye::2.2")
        }
        for dataset in (BlinkHeatmapDataset, BlinkTrajectoryDataset):
            for expected in ({"Eye"}, {"Eye", "Eye::2.1", "Eye::2.2"}):
                if len(expected) > 1:
                    self.project.verify_image_labels(self.images[0], save=False)
                sample = dataset(self.manifest, "Eye", "Head", training_records=[(self.images[0], self.entry)])
                self.assertEqual({item["contour_key"] for item in sample.samples}, expected)
            self.project.update_label(self.images[0], "Eye::2.2", self.entry["parts"]["Eye::2.2"], save=False, **self.draft)
        summary = self.project.summarize_blink_trajectory_datasets()
        self.assertEqual([(x["image_count"], x["frame_count"]) for x in summary], [(1, 3)])
        self.assertEqual(self.project.delete_blink_trajectory_dataset("Head", "Eye", save=False), 3)
        self.assertFalse(self.project.summarize_blink_trajectory_datasets())

    def test_instance_filters_and_unfinished_polygon(self):
        from AntSleap.core.instance_project import InstanceProject
        from AntSleap.ui.instance_workbench import InstanceWorkbench
        project = InstanceProject.create(self.root / "instances")
        cat = project.category("Ant")
        imported, errors = project.import_images([Path(path) for path in self.images])
        self.assertEqual(len(imported), 2, errors)
        panel = InstanceWorkbench()
        try:
            panel.set_project(project)
            panel.resize(1420, 830)
            panel.show()
            self.app.processEvents()
            panel.categories.setCurrentIndex(panel.categories.findData(cat))
            first = panel.image_id
            panel.geometry({"polygon": [[2, 3], [14, 3], [13, 16], [2, 16]]})
            active = panel.canvas.active_id
            project.batch([active], "confirm")
            panel.refresh()
            old = project.get("instances", active)
            panel.geometry({"box": [20, 20, 40, 40], "replace": True})
            self.assertEqual(project.get("instances", active), old)
            panel.object_filter.setCurrentIndex(1)
            self.assertFalse(panel.canvas.active_id)
            self.assertFalse(panel.canvas.objects)
            panel.image_filter.setCurrentIndex(panel.image_filter.findData("unreviewed"))
            self.assertNotEqual(panel.image_id, first)
            second = panel.image_id
            self.assertTrue(second)
            panel.image_filter.setCurrentIndex(0)
            panel.tool.setCurrentIndex(panel.tool.findData("polygon"))
            for xy in [(10, 10), (35, 10), (35, 35), (15, 40)]:
                QTest.mouseClick(panel.canvas, Qt.LeftButton, pos=panel.canvas.image_to_screen(*xy).toPoint())
            self.assertFalse(panel.review_actions[1].isEnabled())
            panel.review("confirmed_empty")
            panel.images.setCurrentRow(0)
            self.assertEqual(panel.image_id, second)
            self.assertEqual(len(panel.canvas.vertices), 4)
            self.assertEqual(project.get("images", second)["review"], "unreviewed")
            QTest.keyClick(panel.canvas, Qt.Key_Escape)
            panel.images.setCurrentRow(0)
            self.assertEqual(panel.image_id, first)
            panel.search.setText("no matching image")
            self.assertFalse(panel.image_id)
            self.assertFalse(panel.canvas.objects)
            self.assertFalse(panel.instances.count())
        finally:
            panel.canvas.cancel_gesture()
            panel.shutdown()
            panel.close()

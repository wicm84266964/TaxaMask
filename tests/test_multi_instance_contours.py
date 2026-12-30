import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image

from AntSleap.core.part_instances import (
    category_of,
    contour_key,
    group_contours,
    identity,
)
from AntSleap.core.project import ProjectManager
from AntSleap.core.sqlite_storage import SQLITE_BACKEND
from AntSleap.core.dataset import TwoStageDataset


class MultiInstanceContourTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.image = self.root / "ant.png"
        Image.new("RGB", (80, 60), "white").save(self.image)

    def tearDown(self):
        self.temp.cleanup()

    def _manager_with_image(self):
        manager = ProjectManager()
        manifest = manager.create_project("multi", self.root, storage_backend=SQLITE_BACKEND)
        manager.add_images([str(self.image)], save=False)
        return manager, manifest

    def test_identity_and_grouping_keep_category_single(self):
        self.assertEqual(contour_key("Object"), "Object")
        self.assertEqual(contour_key("Object", 2, 1), "Object::2.1")
        self.assertEqual(identity("Object::2.2"), ("Object", 2, 2))
        self.assertEqual(category_of("Object::2.2"), "Object")
        self.assertEqual(
            group_contours(["Object", "Object::2.1", "Object::2.2"]),
            {"Object": {1: ["Object"], 2: ["Object::2.1", "Object::2.2"]}},
        )

    def test_instances_and_fragments_are_independently_editable(self):
        manager = ProjectManager()
        manager.project_data["images"] = [str(self.image)]
        manager.project_data["labels"][str(self.image)] = manager._default_label_entry()
        manager.update_label(str(self.image), "Object", [[1, 1], [10, 1], [10, 10]], save=False)
        manager.update_label(str(self.image), "Object::2.1", [[20, 1], [30, 1], [30, 10]], save=False)
        manager.update_label(str(self.image), "Object::2.2", [[31, 1], [35, 1], [35, 6]], save=False)

        instances = manager.get_part_instances(str(self.image), "Object")
        self.assertEqual(set(instances), {1, 2})
        self.assertEqual(set(instances[2]), {1, 2})
        self.assertEqual(manager.next_contour_key(str(self.image), "Object::2.1", fragment=True), "Object::2.3")

        manager.delete_label(str(self.image), "Object::2.1", save=False)
        self.assertIn("Object", manager.get_labels(str(self.image)))
        self.assertIn("Object::2.2", manager.get_labels(str(self.image)))

    def test_sqlite_round_trip_preserves_instances_and_category_rows(self):
        manager, manifest = self._manager_with_image()
        manager.update_label(str(self.image), "Object", [[1, 1], [10, 1], [10, 10]], save=False)
        manager.update_label(str(self.image), "Object::2.1", [[20, 1], [30, 1], [30, 10]], save=False)
        manager.update_label(str(self.image), "Object::2.2", [[31, 1], [35, 1], [35, 6]], save=False)
        manager.save_project()

        with sqlite3.connect(manager.current_database_path) as connection:
            rows = connection.execute(
                "SELECT part_name, polygon_index FROM label_polygons ORDER BY polygon_index"
            ).fetchall()
            self.assertEqual(rows, [("Object", 0), ("Object", 1), ("Object", 2)])
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM taxonomy_parts WHERE part_name LIKE '%::%'").fetchone()[0],
                0,
            )

        reloaded = ProjectManager()
        reloaded.load_project(manifest)
        self.assertEqual(set(reloaded.get_labels(str(self.image))), {"Object", "Object::2.1", "Object::2.2"})
        reloaded.delete_part_instance(str(self.image), "Object", save=True)
        after_delete = ProjectManager()
        after_delete.load_project(manifest)
        self.assertEqual(set(after_delete.get_labels(str(self.image))), {"Object::2.1", "Object::2.2"})

    def test_mask_color_is_per_project_shared_by_instances_and_follows_rename(self):
        from AntSleap.ui.part_appearance import structure_color
        manager, manifest = self._manager_with_image()
        name = manager.project_data["taxonomy"][0]
        key = contour_key(name, 2, 2)
        manager.update_label(str(self.image), key, [[1, 1], [10, 1], [10, 10]])
        labels = manager.get_labels(str(self.image))
        self.assertTrue(manager.set_mask_color(key, "#E01046"))
        reloaded = ProjectManager()
        reloaded.load_project(manifest)
        colors = reloaded.project_data["mask_colors"]
        self.assertEqual(colors, {name: "#e01046"})
        self.assertEqual(structure_color(name, colors), structure_color(key, colors))
        self.assertEqual(reloaded.get_labels(str(self.image)), labels)
        self.assertFalse(reloaded.set_mask_color(name, "#e01046"))
        with self.assertRaises(ValueError):
            reloaded.set_mask_color(name, "#12")
        reloaded.rename_taxonomy_part(name, "New category")
        self.assertEqual(reloaded.project_data["mask_colors"], {"New category": "#e01046"})
        reloaded.set_mask_color("New category", None)
        manager.load_project(manifest)
        self.assertEqual(manager.project_data["mask_colors"], {})
        manager.set_mask_color("New category", "#abcdef")
        manager.remove_taxonomy_part("New category")
        self.assertEqual(manager.project_data["mask_colors"], {})

    def test_mask_color_legacy_json_migration(self):
        from AntSleap.core.project_sqlite_migration import migrate_legacy_2d_json_to_sqlite
        manager = ProjectManager()
        path = manager.create_project("colors", self.root, storage_backend="json")
        name = manager.project_data["taxonomy"][0]
        manager.set_mask_color(name, "#0234ac")
        result = migrate_legacy_2d_json_to_sqlite(path)
        manager.load_project(result.manifest_path)
        self.assertEqual(manager.project_data["mask_colors"], {name: "#0234ac"})
        manager.create_project("other", self.root)
        self.assertEqual(manager.project_data["mask_colors"], {})

    def test_training_inputs_merge_locator_class_but_sample_one_sam_instance(self):
        parts = {
            "Object": [[1, 1], [10, 1], [10, 10]],
            "Object::2.1": [[20, 1], [30, 1], [30, 10]],
            "Object::2.2": [[31, 1], [35, 1], [35, 6]],
        }
        locator = TwoStageDataset(
            [(str(self.image), {"parts": parts, "boxes": {}})],
            ["Object"],
            mode="locator",
            input_size=(64, 64),
        )[0]
        self.assertEqual(tuple(locator[1].shape), (1, 64, 64))
        self.assertEqual(float(locator[3][0]), 1.0)

        sample = TwoStageDataset(
            [(str(self.image), {"parts": parts, "boxes": {}})],
            ["Object"],
            mode="parts",
            input_size=(64, 64),
            crop_size=40,
        )[0]
        self.assertEqual(tuple(sample[2].shape), (1, 256, 256))
        self.assertGreater(float(sample[2].sum()), 0.0)


if __name__ == "__main__":
    unittest.main()

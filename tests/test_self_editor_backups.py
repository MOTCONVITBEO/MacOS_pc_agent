import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import self_editor


class ProjectBackupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.project_root = Path(self.temporary_directory.name)
        (self.project_root / "Readme.txt").write_text("Project README\n", encoding="utf-8")
        (self.project_root / "module.py").write_text("value = 1\n", encoding="utf-8")
        self.project_patches = (
            patch.object(self_editor, "PROJECT_ROOT", self.project_root),
            patch.object(self_editor, "BACKUP_ROOT", self.project_root / ".backups"),
            patch.object(
                self_editor,
                "PENDING_CHANGE_PATH",
                self.project_root / ".backups" / ".pending_restart.json",
            ),
        )
        for project_patch in self.project_patches:
            project_patch.start()
            self.addCleanup(project_patch.stop)

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def test_patch_restore_and_delete_selected_backup(self) -> None:
        first_patch = self_editor.patch_project_code(
            "module.py",
            "value = 2\n",
            "Update module value",
        )
        self.assertTrue(first_patch.startswith("Success:"))
        first_backups = self_editor.list_project_backups()
        self.assertEqual(len(first_backups), 1)
        self.assertEqual(first_backups[0]["filename"], "module.py")
        self.assertEqual(first_backups[0]["reason"], "Update module value")
        readme = (self.project_root / "Readme.txt").read_text(encoding="utf-8")
        self.assertIn(self_editor.README_CHANGELOG_HEADING, readme)
        self.assertNotIn("9. LỊCH SỬ CẬP NHẬT TỰ ĐỘNG", readme)

        second_patch = self_editor.patch_project_code(
            "module.py",
            "value = 3\n",
            "Update module value again",
        )
        self.assertTrue(second_patch.startswith("Success:"))
        backups = self_editor.list_project_backups()
        original_backup = backups[-1]

        restored = self_editor.restore_project_backup(original_backup["backup_name"])
        self.assertTrue(restored.startswith("Success:"), restored)
        self.assertEqual(
            (self.project_root / "module.py").read_text(encoding="utf-8"),
            "value = 1\n",
        )

        backups_after_restore = self_editor.list_project_backups()
        protected = next(item for item in backups_after_restore if item["protected"] == "true")
        blocked_delete = self_editor.delete_project_backup(protected["backup_name"])
        self.assertIn("temporarily protected", blocked_delete)

        deleted = self_editor.delete_project_backup(original_backup["backup_name"])
        self.assertTrue(deleted.startswith("Success:"), deleted)
        remaining_names = {
            item["backup_name"] for item in self_editor.list_project_backups()
        }
        self.assertNotIn(original_backup["backup_name"], remaining_names)

    def test_rejects_invalid_code_without_creating_backup(self) -> None:
        result = self_editor.patch_project_code(
            "module.py",
            "def incomplete(:\n",
            "Test invalid syntax",
        )
        self.assertIn("SyntaxError", result)
        self.assertEqual(self_editor.list_project_backups(), [])
        self.assertEqual(
            (self.project_root / "module.py").read_text(encoding="utf-8"),
            "value = 1\n",
        )

    def test_project_tools_report_invalid_paths_without_raising(self) -> None:
        self.assertIn("Error reading", self_editor.read_project_code("../outside.py"))
        self.assertIn(
            "Error rolling back",
            self_editor.rollback_last_change("../outside.py"),
        )


if __name__ == "__main__":
    unittest.main()

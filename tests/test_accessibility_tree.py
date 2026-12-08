import subprocess
import unittest
from unittest.mock import patch

import pc_tools


class AccessibilityTreeTests(unittest.TestCase):
    @patch("pc_tools.platform.system", return_value="Darwin")
    @patch("pc_tools.get_logical_screen_size", return_value=(1440, 900))
    @patch("pc_tools.subprocess.run")
    def test_reads_tree_from_named_app_without_running_shell(
        self,
        run_mock,
        screen_size_mock,
        _platform_mock,
    ) -> None:
        run_mock.return_value = subprocess.CompletedProcess(
            args=["osascript"],
            returncode=0,
            stdout=(
                "Application: Safari\n"
                "Window: Example\n"
                "- [AXButton] name=Continue position=120, 240 size=80, 30 enabled=true"
            ),
            stderr="",
        )

        result = pc_tools.read_accessibility_tree("Safari")

        self.assertEqual(result["status"], "success")
        self.assertIn("[AXButton] name=Continue", result["tree"])
        self.assertEqual(result["screen_size"], {"width": 1440, "height": 900})
        command = run_mock.call_args.args[0]
        self.assertEqual(command[0], "osascript")
        self.assertEqual(command[-1], "Safari")
        self.assertIn("entire contents of targetWindow", command[2])
        self.assertNotIn("value of uiElement", command[2])
        run_mock.assert_called_once()
        screen_size_mock.assert_called_once_with()

    @patch("pc_tools.platform.system", return_value="Linux")
    @patch("pc_tools.subprocess.run")
    def test_reports_unsupported_platform_without_running_osascript(
        self,
        run_mock,
        _platform_mock,
    ) -> None:
        result = pc_tools.read_accessibility_tree()
        self.assertEqual(result["status"], "error")
        self.assertIn("only on macOS", result["error"])
        run_mock.assert_not_called()

    @patch("pc_tools.platform.system", return_value="Darwin")
    @patch("pc_tools.subprocess.run")
    def test_reports_accessibility_permission_errors(
        self,
        run_mock,
        _platform_mock,
    ) -> None:
        run_mock.return_value = subprocess.CompletedProcess(
            args=["osascript"],
            returncode=1,
            stdout="",
            stderr="Not authorized to send Apple events to System Events.",
        )
        result = pc_tools.read_accessibility_tree()
        self.assertEqual(result["status"], "error")
        self.assertIn("Not authorized", result["error"])


if __name__ == "__main__":
    unittest.main()

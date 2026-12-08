import os
import subprocess
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import pc_tools


class ActiveWindowScreenshotTests(unittest.TestCase):
    def test_selects_frontmost_visible_window_owned_by_another_process(self) -> None:
        quartz = types.ModuleType("Quartz")
        quartz.kCGWindowListOptionOnScreenOnly = 1
        quartz.kCGWindowListExcludeDesktopElements = 2
        quartz.kCGNullWindowID = 0
        quartz.kCGWindowOwnerPID = "owner"
        quartz.kCGWindowLayer = "layer"
        quartz.kCGWindowAlpha = "alpha"
        quartz.kCGWindowBounds = "bounds"
        quartz.kCGWindowNumber = "number"
        quartz.kCGWindowOwnerName = "owner_name"
        quartz.CGWindowListCopyWindowInfo = lambda _options, _window_id: [
            {
                "owner": 42,
                "layer": 3,
                "alpha": 1.0,
                "bounds": {"Width": 800, "Height": 600},
                "number": 10,
                "owner_name": "Window 1",
            },
            {
                "owner": 8,
                "layer": 3,
                "alpha": 1.0,
                "bounds": {"Width": 800, "Height": 600},
                "number": 20,
                "owner_name": "Window 2",
            },
            {
                "owner": 99,
                "layer": 0,
                "alpha": 1.0,
                "bounds": {"Width": 900, "Height": 700},
                "number": 30,
                "owner_name": "This app",
            },
            {
                "owner": 7,
                "layer": 0,
                "alpha": 1.0,
                "bounds": {"Width": 900, "Height": 700},
                "number": 40,
                "owner_name": "Browser",
            },
        ]

        with (
            patch.dict(sys.modules, {"Quartz": quartz}),
            patch("pc_tools.os.getpid", return_value=99),
        ):
            window_id = pc_tools._frontmost_external_window_id()

        self.assertEqual(window_id, 40)

    @patch("pc_tools.platform.system", return_value="Darwin")
    @patch(
        "pc_tools._frontmost_external_window_info",
        return_value=(42, "Browser"),
    )
    @patch("pc_tools.get_logical_screen_size", return_value=(1920, 1080))
    @patch("pc_tools.subprocess.run")
    def test_captures_image_for_resolved_window_id(
        self,
        run_mock,
        _screen_size_mock,
        _window_id_mock,
        _platform_mock,
    ) -> None:
        def capture_to_file(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            Image.new("RGB", (640, 400), color=(30, 60, 90)).save(command[-1])
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

        run_mock.side_effect = capture_to_file

        result = pc_tools.take_active_window_screenshot()

        self.assertEqual(result["status"], "success")
        self.assertEqual(result["image_width"], 640)
        self.assertEqual(result["image_height"], 400)
        self.assertEqual(result["window_id"], 42)
        self.assertEqual(result["window_owner"], "Browser")
        command = run_mock.call_args.args[0]
        self.assertIn("-l42", command)
        self.assertEqual(command[0], "/usr/sbin/screencapture")


if __name__ == "__main__":
    unittest.main()

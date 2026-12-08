import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from main import execute_agent_tool
from mcp_bridge import _is_mcp_tool_enabled
from skill_manager import DEFAULT_SKILLS, SkillManager


class SkillManagerTests(unittest.TestCase):
    def test_auto_seeds_default_skills_without_overwriting_existing(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            skills_dir = Path(tmpdir) / "skills"
            manager = SkillManager(skills_dir)

            for name in DEFAULT_SKILLS:
                self.assertTrue((skills_dir / f"{name}.md").exists())

            custom_path = skills_dir / "macos_applescript.md"
            custom_path.write_text("# Custom\nDescription: Custom override\n", encoding="utf-8")

            manager2 = SkillManager(skills_dir)
            self.assertIn("Custom override", manager2.load_skill("macos_applescript"))

    def test_progressive_disclosure_summary_load_and_create_or_update(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = SkillManager(Path(tmpdir) / "skills")
            summary = manager.list_skills_summary()
            self.assertIn("`macos_applescript`:", summary)
            self.assertIn("`silent_quiz_solver`:", summary)
            self.assertIn("`proactive_briefing`:", summary)

            loaded = manager.load_skill("macos_applescript")
            self.assertIn("osascript", loaded)

            created = manager.create_or_update_skill(
                "excel_formulas",
                "# Excel Formulas\nDescription: Auto-fill formulas.\n\nUse SUM.",
            )
            self.assertTrue(created.startswith("Success:"))
            self.assertIn("Auto-fill formulas.", manager.list_skills_summary())
            self.assertIn("Use SUM.", manager.load_skill("excel_formulas"))

    def test_execute_agent_tool_dispatches_skill_tools(self) -> None:
        result, img = execute_agent_tool(
            func_name="load_skill",
            func_args={"skill_name": "macos_applescript"},
            mcp_bridge=Mock(),
            confirm_cli_enabled=False,
            confirm_cli_fn=None,
            confirm_self_edit_fn=None,
            allow_plan_bypass=True,
            restart_fn=None,
            is_owner=True,
        )
        self.assertIsNone(img)
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["skill_name"], "macos_applescript")
        self.assertIn("osascript", result["content"])


class MCPToolFilterTests(unittest.TestCase):
    def test_mcp_tool_filter_supports_included_and_excluded_lists(self) -> None:
        cfg_excluded = {"excluded_tools": ["browser_install", "browser_pdf_save"]}
        self.assertTrue(_is_mcp_tool_enabled("browser_navigate", cfg_excluded))
        self.assertFalse(_is_mcp_tool_enabled("browser_install", cfg_excluded))

        cfg_included = {"included_tools": ["browser_navigate", "browser_snapshot"]}
        self.assertTrue(_is_mcp_tool_enabled("browser_navigate", cfg_included))
        self.assertFalse(_is_mcp_tool_enabled("browser_take_screenshot", cfg_included))


if __name__ == "__main__":
    unittest.main()

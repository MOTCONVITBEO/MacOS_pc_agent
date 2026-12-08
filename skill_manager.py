"""Dynamic Skills manager using Progressive Disclosure for token efficiency."""

from __future__ import annotations

import re
from pathlib import Path

DEFAULT_SKILLS_DIR = Path(__file__).resolve().parent / "skills"

DEFAULT_SKILLS: dict[str, str] = {
    "macos_applescript": """# macOS AppleScript & CLI Automation
Description: Mau lenh osascript, System Events va Touch ID Admin tren macOS khong chiem chuot.

## 1. Nguyen tac uu tien
- Uu tien `run_shell_command` voi `open -a`, `osascript -e`, `pbcopy`, `shortcuts run` cho tac vu he dieu hanh va ung dung macOS.
- Khi can click nut theo ten ma khong chiem chuot, doc `read_accessibility_tree(app_name)` truoc de lay ten button/menu chinh xac.

## 2. Mau lenh chuan
- **Mo ung dung / file:**
  `open -a "Notes"` hoac `open -a "Safari" "https://example.com"`
- **Click nut theo ten qua System Events (khong chiem chuot):**
  ```applescript
  osascript -e 'tell application "System Events" to tell process "Finder" to click button "New Folder" of window 1'
  ```
- **Dieu khien Safari / Chrome lay URL & tieu de tab hien tai:**
  ```applescript
  osascript -e 'tell application "Google Chrome" to get {URL, title} of active tab of front window'
  osascript -e 'tell application "Safari" to get {URL, name} of current tab of front window'
  ```
- **Tao ghi chu nhanh trong Notes:**
  ```applescript
  osascript -e 'tell application "Notes" to make new note at folder "Notes" with properties {body:"Noi dung ghi chu"}'
  ```
- **Chay lenh can quyen Admin / Touch ID (macOS):**
  ```applescript
  osascript -e 'do shell script "dscacheutil -flushcache" with administrator privileges'
  ```
  (macOS se tu bat hop thoai xac thuc Touch ID / mat khau he thong an toan.)
""",
    "silent_quiz_solver": """# Silent Quiz Solver (Full-Screen Multi-Question)
Description: Quy trinh phan tich anh man hinh cau hoi trac nghiem/dien tu, xac dinh toa do [0..1000] va chon dap an nhanh.

## 1. Quet toan bo anh dau vao
- Anh dau vao la toan bo man hinh. Quet tu tren xuong duoi, liet ke DAY DU tat ca cau hoi nhin thay (Cau 1, Cau 2, Cau 3, ...).
- Tuyet doi khong dung lai sau khi tra loi cau dau tien.

## 2. Xac dinh toa do chuan [0..1000]
- He toa do chuan hoa `(x, y)` nam trong khoang `0..1000` (`(0, 0)` goc tren-trai, `(1000, 1000)` goc duoi-phai).
- Voi cau hoi trac nghiem: click chinh giua radio button / checkbox / o dap an (`mouse_click(x, y)`).
- Voi o nhap / bang tinh (Google Sheets, form):
  1. `mouse_click(x, y, double=True)` hoac `mouse_click(x, y)` vao dung o can dien.
  2. Goi `type_text(text="...", press_enter=True)` de dan van ban co dau Tieng Viet chinh xac.

## 3. Xu ly loi & ket thuc
- Dung ngay anh dau vao cho luot hanh dong dau tien; chi goi `observe_screen` khi can kiem tra ket qua sau thao tac.
- Neu khong co cau hoi nao tren man hinh, khong goi tool va tra loi bat dau bang `NO_QUIZ`.
- Khi tat ca cau da duoc chon/dien, tom tat ngan gon dap an cua tung cau de doc ra loa.
""",
    "proactive_briefing": """# Proactive Morning Briefing
Description: Tong hop tin tuc nong hoi, thoi tiet va thoi quen nguoi dung de tao loi chao dau phien tu nhien.

## 1. Du lieu can thu thap
- **Thoi tiet:** Tra cuu thoi tiet hien tai tai dia diem nguoi dung (mac dinh Hanoi) qua web / Google AI Mode.
- **Tin tuc nong hoi:** Tong hop 3-5 tin dang chu y trong ngay tu nguon uy tin, kem nguon va thoi gian dang neu co.
- **Thoi quen / ngu canh:** Ket hop thoi quen su dung gan day cua chu nhan de goi y 2-3 hanh dong huu ich.

## 2. Dinh dang dau ra than thien cho TTS
- Viet ngan gon, tu nhien, ro rang bang Tieng Viet co dau.
- Han che ky tu markdown phuc tap (`**`, `###`, URL dai) trong phan loi chao de TTS doc muot ma.
""",
}


class SkillManager:
    """Manages Markdown skill files in ./skills/ for progressive-disclosure prompting."""

    def __init__(self, skills_dir: str | Path = DEFAULT_SKILLS_DIR) -> None:
        self.skills_dir = Path(skills_dir)
        self.ensure_default_skills()

    def ensure_default_skills(self) -> None:
        """Create ./skills/ and seed default skill Markdown files if missing."""
        self.skills_dir.mkdir(parents=True, exist_ok=True)
        for skill_name, content in DEFAULT_SKILLS.items():
            target = self.skills_dir / f"{skill_name}.md"
            if not target.exists():
                target.write_text(content.strip() + "\n", encoding="utf-8")

    @staticmethod
    def _sanitize_skill_name(skill_name: str) -> str:
        raw = str(skill_name or "").strip()
        if raw.lower().endswith(".md"):
            raw = raw[:-3]
        cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", raw).strip("_")
        if not cleaned:
            raise ValueError("Ten skill khong hop le (chi dung chu cai, so, '_' hoac '-').")
        return cleaned

    @staticmethod
    def _extract_one_line_description(markdown_text: str) -> str:
        for line in markdown_text.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.lower().startswith("description:"):
                desc = stripped.split(":", 1)[1].strip()
                if desc:
                    return desc[:140]
        for line in markdown_text.splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                return stripped[:140]
        for line in markdown_text.splitlines():
            stripped = line.strip().lstrip("#").strip()
            if stripped:
                return stripped[:140]
        return "Ky nang huong dan tac vu chuyen biet."

    def list_skills(self) -> list[tuple[str, str]]:
        """Return sorted list of (skill_name, 1-line description)."""
        if not self.skills_dir.exists():
            return []
        items: list[tuple[str, str]] = []
        for path in sorted(self.skills_dir.glob("*.md")):
            try:
                content = path.read_text(encoding="utf-8")
            except OSError:
                continue
            items.append((path.stem, self._extract_one_line_description(content)))
        return items

    def list_skills_summary(self) -> str:
        """Return a compact 1-line-per-skill index for SYSTEM_INSTRUCTION."""
        skills = self.list_skills()
        if not skills:
            return "- (Chua co skill nao trong ./skills/)"
        return "\n".join(f"- `{name}`: {desc}" for name, desc in skills)

    def load_skill(self, skill_name: str) -> str:
        """Read full Markdown instructions for the requested skill."""
        try:
            safe_name = self._sanitize_skill_name(skill_name)
        except ValueError as exc:
            return f"Error: {exc}"
        target = self.skills_dir / f"{safe_name}.md"
        if not target.exists():
            available = ", ".join(name for name, _ in self.list_skills()) or "(none)"
            return f"Error: Skill '{safe_name}' khong ton tai. Cac skill hien co: {available}"
        try:
            return target.read_text(encoding="utf-8")
        except OSError as exc:
            return f"Error: Khong doc duoc skill '{safe_name}': {exc}"

    def create_or_update_skill(self, skill_name: str, content: str) -> str:
        """Create or update a Markdown skill file inside ./skills/."""
        try:
            safe_name = self._sanitize_skill_name(skill_name)
        except ValueError as exc:
            return f"Error: {exc}"
        body = str(content or "").strip()
        if not body:
            return "Error: Noi dung skill khong duoc de trong."
        self.skills_dir.mkdir(parents=True, exist_ok=True)
        target = self.skills_dir / f"{safe_name}.md"
        existed = target.exists()
        try:
            target.write_text(body + "\n", encoding="utf-8")
        except OSError as exc:
            return f"Error: Khong luu duoc skill '{safe_name}': {exc}"
        action = "updated" if existed else "created"
        return f"Success: Skill '{safe_name}' {action} at {target}"

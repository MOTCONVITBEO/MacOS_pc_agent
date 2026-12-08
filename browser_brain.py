"""Browser-backed Gemini and Google AI Mode responses using a persistent profile."""

from __future__ import annotations

import asyncio
import base64
import platform
import threading
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlencode

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from playwright.async_api import async_playwright

PROJECT_ROOT = Path(__file__).resolve().parent
PROFILE_DIR = PROJECT_ROOT / "browser_brain_profile"
GEMINI_URL = "https://gemini.google.com/app"
GOOGLE_URL = "https://www.google.com"
RESPONSE_STABLE_SECONDS = 1.5
RESPONSE_TIMEOUT_SECONDS = 180.0
MANUAL_LOGIN_TIMEOUT_SECONDS = 300.0

GEMINI_COMPOSER_SELECTORS = (
    "rich-textarea [contenteditable='true']",
    "div[contenteditable='true'][role='textbox']",
    "div[contenteditable='true']",
)


class BrowserBrain:
    """Keep one visible Chrome session alive and send prompts through its web UI."""

    def __init__(
        self,
        log_callback: Callable[[str], None] | None = None,
        profile_dir: str | Path = PROFILE_DIR,
    ) -> None:
        self._log_callback = log_callback
        self._profile_dir = Path(profile_dir).expanduser().resolve()
        self._loop = asyncio.new_event_loop()
        self._thread_ready = threading.Event()
        self._thread = threading.Thread(
            target=self._run_event_loop,
            name="browser-brain-playwright",
            daemon=True,
        )
        self._thread.start()
        if not self._thread_ready.wait(timeout=5.0):
            raise RuntimeError("Browser Brain event loop failed to start.")

        self._playwright: Any = None
        self._context: Any = None
        self._page: Any = None
        self._closed = False

    def ask_gemini_web(self, prompt: str, image_bytes: bytes | None = None) -> str:
        """Send a prompt and optional screenshot to the signed-in Gemini website."""
        if not prompt.strip():
            raise ValueError("Gemini Web prompt cannot be empty.")
        return self._submit(self._ask_gemini_web(prompt, image_bytes))

    def ask_google_ai_mode(self, prompt: str) -> str:
        """Submit a question to Google Search AI Mode and return its generated text."""
        if not prompt.strip():
            raise ValueError("Google AI Mode prompt cannot be empty.")
        return self._submit(self._ask_google_ai_mode(prompt))

    def close(self) -> None:
        """Close the visible browser context and its dedicated asyncio loop."""
        if self._closed:
            return
        self._closed = True
        if self._thread.is_alive():
            future = asyncio.run_coroutine_threadsafe(self._close_browser(), self._loop)
            try:
                future.result(timeout=15.0)
            finally:
                self._loop.call_soon_threadsafe(self._loop.stop)
                self._thread.join(timeout=5.0)

    def _run_event_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._thread_ready.set()
        self._loop.run_forever()
        pending = asyncio.all_tasks(self._loop)
        for task in pending:
            task.cancel()
        if pending:
            self._loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        self._loop.close()

    def _submit(self, coroutine: Any) -> str:
        if self._closed:
            raise RuntimeError("Browser Brain is closed.")
        future = asyncio.run_coroutine_threadsafe(coroutine, self._loop)
        try:
            return future.result(timeout=RESPONSE_TIMEOUT_SECONDS + MANUAL_LOGIN_TIMEOUT_SECONDS + 30)
        except TimeoutError:
            future.cancel()
            raise TimeoutError("Browser Brain request exceeded its maximum wait time.")

    def _log(self, message: str) -> None:
        if self._log_callback is not None:
            self._log_callback(message)

    async def _ensure_browser(self) -> tuple[Any, Any]:
        if self._context is not None:
            if self._page is None or self._page.is_closed():
                self._page = (
                    self._context.pages[0]
                    if self._context.pages
                    else await self._context.new_page()
                )
            return self._context, self._page

        self._profile_dir.mkdir(parents=True, exist_ok=True)
        self._playwright = await async_playwright().start()

        launch_options: dict[str, Any] = {
            "user_data_dir": str(self._profile_dir),
            "headless": False,
            "ignore_default_args": ["--enable-automation", "--no-sandbox"],
            "args": [
                "--disable-blink-features=AutomationControlled",
                "--no-first-run",
                "--no-default-browser-check",
                "--profile-directory=Default",
            ],
        }

        chrome_mac_path = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

        try:
            if platform.system() == "Darwin" and Path(chrome_mac_path).exists():
                self._context = await self._playwright.chromium.launch_persistent_context(
                    **launch_options,
                    executable_path=chrome_mac_path,
                )
            else:
                self._context = await self._playwright.chromium.launch_persistent_context(
                    **launch_options,
                    channel="chrome",
                )
        except PlaywrightError as chrome_error:
            self._log(
                "Không tìm thấy Chrome hoặc không thể mở Chrome; thử Chromium của Playwright."
            )
            try:
                self._context = await self._playwright.chromium.launch_persistent_context(
                    **launch_options,
                )
            except PlaywrightError as chromium_error:
                await self._playwright.stop()
                self._playwright = None
                raise RuntimeError(
                    "Không thể mở trình duyệt. Hãy cài Chrome hoặc chạy "
                    "`playwright install chromium`. "
                    f"Chrome: {chrome_error}; Chromium: {chromium_error}"
                ) from chromium_error

        self._page = (
            self._context.pages[0]
            if self._context.pages
            else await self._context.new_page()
        )
        return self._context, self._page
    

    async def _ask_gemini_web(self, prompt: str, image_bytes: bytes | None) -> str:
        context, page = await self._ensure_browser()
        if "gemini.google.com" not in page.url:
            await page.goto(GEMINI_URL, wait_until="domcontentloaded")

        composer = None
        if "accounts.google.com" not in page.url:
            composer = await self._wait_for_composer(page, GEMINI_COMPOSER_SELECTORS)
        if composer is None:
            await self._wait_for_manual_login(page, GEMINI_COMPOSER_SELECTORS)
            composer = await self._wait_for_composer(page, GEMINI_COMPOSER_SELECTORS)
        if composer is None:
            raise RuntimeError("Gemini Web composer was not found after login.")

        response_count, previous_text = await self._gemini_response_state(page)
        if image_bytes:
            await composer.click()
            await self._paste_image(context, page, image_bytes)
            await page.wait_for_timeout(500)
            await composer.click()
            await page.keyboard.insert_text(prompt)
        else:
            await composer.fill(prompt)

        await self._send_message(page, composer)
        return await self._wait_for_response(
            page=page,
            mode="gemini",
            baseline_count=response_count,
            baseline_text=previous_text,
        )

    async def _ask_google_ai_mode(self, prompt: str) -> str:
        _, page = await self._ensure_browser()
        search_url = f"{GOOGLE_URL}/search?{urlencode({'udm': '50', 'q': prompt})}"
        await page.goto(search_url, wait_until="domcontentloaded")
        if "accounts.google.com" in page.url:
            await self._wait_for_manual_login(page, ())
            await page.goto(search_url, wait_until="domcontentloaded")

        try:
            await page.wait_for_load_state("domcontentloaded", timeout=15000)
        except PlaywrightTimeoutError:
            pass

        return await self._wait_for_response(
            page=page,
            mode="google-ai-mode",
            baseline_count=0,
            baseline_text="",
        )

    async def _wait_for_composer(
        self,
        page: Any,
        selectors: tuple[str, ...],
        timeout: float = 30.0,
    ) -> Any | None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for selector in selectors:
                locator = page.locator(selector).last
                try:
                    if await locator.count() and await locator.is_visible():
                        return locator
                except PlaywrightError:
                    continue
            await page.wait_for_timeout(250)
        return None

    async def _wait_for_manual_login(
        self,
        page: Any,
        composer_selectors: tuple[str, ...],
    ) -> None:
        self._log(
            "Hãy đăng nhập Google thủ công trong cửa sổ trình duyệt vừa mở. "
            "Browser Brain sẽ tiếp tục khi trang sẵn sàng."
        )
        deadline = time.monotonic() + MANUAL_LOGIN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            if "accounts.google.com" not in page.url:
                if not composer_selectors:
                    return
                if await self._wait_for_composer(page, composer_selectors, timeout=1.0):
                    return
            await page.wait_for_timeout(1000)
        raise TimeoutError("Timed out waiting for manual Google sign-in.")

    async def _paste_image(self, context: Any, page: Any, image_bytes: bytes) -> None:
        try:
            await context.grant_permissions(
                ["clipboard-read", "clipboard-write"],
                origin="https://gemini.google.com",
            )
            await page.evaluate(
                """async ({ encoded, mimeType }) => {
                    const binary = atob(encoded);
                    const bytes = Uint8Array.from(binary, char => char.charCodeAt(0));
                    const blob = new Blob([bytes], { type: mimeType });
                    await navigator.clipboard.write([
                        new ClipboardItem({ [mimeType]: blob })
                    ]);
                }""",
                {
                    "encoded": base64.b64encode(image_bytes).decode("ascii"),
                    "mimeType": "image/jpeg",
                },
            )
        except PlaywrightError as exc:
            raise RuntimeError(f"Could not copy screenshot to browser clipboard: {exc}") from exc

        paste_shortcut = "Meta+V" if platform.system() == "Darwin" else "Control+V"
        await page.keyboard.press(paste_shortcut)

    async def _send_message(self, page: Any, composer: Any) -> None:
        for selector in (
            "button[data-test-id='send-button']",
            "button[aria-label*='Send']",
            "button[aria-label*='send']",
        ):
            button = page.locator(selector).last
            try:
                if await button.count() and await button.is_visible() and await button.is_enabled():
                    await button.click()
                    return
            except PlaywrightError:
                continue
        await composer.press("Enter")

    async def _gemini_response_state(self, page: Any) -> tuple[int, str]:
        for selector in (
            "model-response",
            "[data-message-author-role='assistant']",
            "message-content",
            "div.markdown",
        ):
            locator = page.locator(selector)
            count = await locator.count()
            if count:
                try:
                    text = (await locator.last.inner_text(timeout=1500)).strip()
                except PlaywrightTimeoutError:
                    text = ""
                if text:
                    return count, text
        return 0, ""

    async def _google_ai_response_state(self, page: Any) -> tuple[int, str]:
        for selector in (
            "div[data-async-type='response']",
            "div[aria-label*='AI Overview']",
            "div[aria-label*='AI Mode']",
            "div[data-content-feature*='ai']",
        ):
            locator = page.locator(selector)
            count = await locator.count()
            if count:
                try:
                    text = (await locator.last.inner_text(timeout=1500)).strip()
                except PlaywrightTimeoutError:
                    text = ""
                if text:
                    return count, text
        return 0, ""

    async def _is_generating(self, page: Any) -> bool:
        return await page.evaluate(
            """() => {
                const labels = Array.from(document.querySelectorAll('button'))
                    .map(button => `${button.getAttribute('aria-label') || ''} ${button.innerText || ''}`)
                    .join(' ')
                    .toLowerCase();
                return labels.includes('stop generating')
                    || labels.includes('stop response')
                    || labels.includes('stop answering')
                    || labels.includes('đang tạo');
            }"""
        )

    async def _wait_for_response(
        self,
        page: Any,
        mode: str,
        baseline_count: int,
        baseline_text: str,
    ) -> str:
        deadline = time.monotonic() + RESPONSE_TIMEOUT_SECONDS
        last_text = ""
        stable_since: float | None = None
        saw_new_response = mode != "gemini"

        while time.monotonic() < deadline:
            if mode == "gemini":
                count, text = await self._gemini_response_state(page)
                if count > baseline_count or text != baseline_text:
                    saw_new_response = True
            else:
                count, text = await self._google_ai_response_state(page)
                saw_new_response = saw_new_response or bool(text)

            if text and saw_new_response:
                now = time.monotonic()
                if text != last_text:
                    last_text = text
                    stable_since = now
                elif stable_since is not None and not await self._is_generating(page):
                    if now - stable_since >= RESPONSE_STABLE_SECONDS:
                        return text
            await page.wait_for_timeout(250)

        raise TimeoutError(f"Timed out waiting for a stable {mode} response.")

    async def _close_browser(self) -> None:
        context = self._context
        playwright = self._playwright
        self._context = None
        self._page = None
        self._playwright = None
        try:
            if context is not None:
                await context.close()
        finally:
            if playwright is not None:
                await playwright.stop()

"""
NexMesh Browser Engine — Playwright-based browser automation.
Controls Chrome/Chromium programmatically for web tasks.

Features:
  - Persistent sessions (stay logged in across restarts)
  - Smart element detection (multiple selectors per action)
  - Screenshot-based visual feedback
  - Page content extraction for AI analysis
  - Cookie/storage persistence
"""

import asyncio
import json
import logging
import time
import re
from pathlib import Path
from typing import Optional

logger = logging.getLogger("nexmesh.browser")

# Where to store browser data (cookies, sessions, downloads)
BROWSER_DATA_DIR = Path.home() / ".nexmesh" / "browser_data"
DOWNLOADS_DIR = Path.home() / "Downloads" / "nexmesh"
SCREENSHOTS_DIR = Path.home() / ".nexmesh" / "screenshots"


class BrowserEngine:
    """
    Core browser controller using Playwright.
    Manages a persistent Chromium instance with saved sessions.
    """

    def __init__(self, config: dict = None):
        self.config = config or {}
        self.playwright = None
        self.browser = None
        self.context = None
        self.page = None
        self._ready = False
        self.headless = self.config.get("browser_headless", False)

        # Ensure dirs
        BROWSER_DATA_DIR.mkdir(parents=True, exist_ok=True)
        DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
        SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)

    async def start(self):
        """Launch browser with persistent context (stays logged in)."""
        if self._ready:
            return

        try:
            from playwright.async_api import async_playwright
        except ImportError:
            raise RuntimeError(
                "Playwright not installed. Run:\n"
                "  pip install playwright\n"
                "  playwright install chromium"
            )

        self.playwright = await async_playwright().start()

        # Use persistent context — cookies and sessions survive restarts
        self.context = await self.playwright.chromium.launch_persistent_context(
            user_data_dir=str(BROWSER_DATA_DIR),
            headless=self.headless,
            viewport={"width": 1280, "height": 900},
            accept_downloads=True,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-first-run",
                "--no-default-browser-check",
            ],
        )

        # Get or create a page
        if self.context.pages:
            self.page = self.context.pages[0]
        else:
            self.page = await self.context.new_page()

        self._ready = True
        logger.info("Browser engine started (persistent context)")

    async def stop(self):
        """Close browser gracefully."""
        if self.context:
            await self.context.close()
        if self.playwright:
            await self.playwright.stop()
        self._ready = False
        logger.info("Browser engine stopped")

    async def ensure_ready(self):
        """Make sure browser is running."""
        if not self._ready:
            await self.start()

    # ── Navigation ───────────────────────────────────────────

    async def goto(self, url: str, wait_for: str = "domcontentloaded") -> str:
        """Navigate to URL. Returns page title."""
        await self.ensure_ready()
        if not url.startswith("http"):
            url = f"https://{url}"
        try:
            await self.page.goto(url, wait_until=wait_for, timeout=30000)
            await self.page.wait_for_timeout(1000)  # Extra settle time
            title = await self.page.title()
            logger.info(f"Navigated to: {url} — {title}")
            return title
        except Exception as e:
            logger.error(f"Navigation failed: {e}")
            return f"Error: {e}"

    async def new_tab(self, url: str = None) -> str:
        """Open a new tab, optionally navigating to URL."""
        await self.ensure_ready()
        self.page = await self.context.new_page()
        if url:
            return await self.goto(url)
        return "New tab opened"

    async def close_tab(self):
        """Close current tab."""
        if self.page:
            await self.page.close()
            pages = self.context.pages
            self.page = pages[-1] if pages else await self.context.new_page()

    async def go_back(self):
        await self.ensure_ready()
        await self.page.go_back()
        return await self.page.title()

    async def refresh(self):
        await self.ensure_ready()
        await self.page.reload()
        return await self.page.title()

    # ── Interaction ──────────────────────────────────────────

    async def click(self, selector: str, timeout: int = 5000) -> bool:
        """Click an element. Tries multiple selector strategies."""
        await self.ensure_ready()
        try:
            await self.page.click(selector, timeout=timeout)
            await self.page.wait_for_timeout(500)
            return True
        except Exception:
            # Try as text
            try:
                await self.page.get_by_text(selector, exact=False).first.click(timeout=timeout)
                return True
            except Exception:
                # Try as role
                try:
                    await self.page.get_by_role("button", name=selector).first.click(timeout=timeout)
                    return True
                except Exception:
                    logger.warning(f"Could not click: {selector}")
                    return False

    async def type_text(self, selector: str, text: str, clear: bool = True) -> bool:
        """Type text into an input field."""
        await self.ensure_ready()
        try:
            el = self.page.locator(selector).first
            if clear:
                await el.clear()
            await el.type(text, delay=30)  # Human-like typing speed
            return True
        except Exception:
            # Try placeholder text
            try:
                el = self.page.get_by_placeholder(selector).first
                if clear:
                    await el.clear()
                await el.type(text, delay=30)
                return True
            except Exception:
                # Try role
                try:
                    el = self.page.get_by_role("textbox", name=selector).first
                    if clear:
                        await el.clear()
                    await el.type(text, delay=30)
                    return True
                except Exception:
                    logger.warning(f"Could not type into: {selector}")
                    return False

    async def fill(self, selector: str, text: str) -> bool:
        """Fill a field instantly (faster than type_text)."""
        await self.ensure_ready()
        try:
            await self.page.fill(selector, text, timeout=5000)
            return True
        except Exception:
            try:
                await self.page.get_by_placeholder(selector).first.fill(text)
                return True
            except Exception:
                return False

    async def press_key(self, key: str):
        """Press a keyboard key (Enter, Tab, Escape, etc.)."""
        await self.ensure_ready()
        await self.page.keyboard.press(key)

    async def select_option(self, selector: str, value: str) -> bool:
        """Select an option from a dropdown."""
        try:
            await self.page.select_option(selector, value, timeout=5000)
            return True
        except Exception:
            return False

    async def upload_file(self, selector: str, file_path: str) -> bool:
        """Upload a file to a file input."""
        try:
            await self.page.set_input_files(selector, file_path, timeout=5000)
            return True
        except Exception:
            try:
                # Try clicking and using file chooser
                async with self.page.expect_file_chooser() as fc_info:
                    await self.click(selector)
                fc = await fc_info.value
                await fc.set_files(file_path)
                return True
            except Exception:
                return False

    # ── Content Extraction ───────────────────────────────────

    async def get_text(self, selector: str = "body") -> str:
        """Get text content of an element."""
        await self.ensure_ready()
        try:
            return await self.page.locator(selector).first.inner_text(timeout=5000)
        except Exception:
            return ""

    async def get_page_text(self, max_length: int = 3000) -> str:
        """Get readable text from the current page."""
        await self.ensure_ready()
        text = await self.page.evaluate("""() => {
            // Remove scripts, styles, nav, footer
            const remove = document.querySelectorAll('script, style, nav, footer, header, aside, .ad, .cookie');
            remove.forEach(el => el.remove());
            return document.body.innerText;
        }""")
        text = re.sub(r'\n{3,}', '\n\n', text).strip()
        return text[:max_length]

    async def get_page_html(self) -> str:
        """Get current page HTML."""
        return await self.page.content()

    async def get_url(self) -> str:
        """Get current URL."""
        return self.page.url

    async def get_title(self) -> str:
        """Get current page title."""
        return await self.page.title()

    async def get_links(self, max_links: int = 20) -> list:
        """Get all links on page."""
        links = await self.page.evaluate(f"""() => {{
            return Array.from(document.querySelectorAll('a[href]'))
                .slice(0, {max_links})
                .map(a => ({{text: a.innerText.trim().substring(0, 80), href: a.href}}))
                .filter(l => l.text && l.href.startsWith('http'));
        }}""")
        return links

    # ── Screenshots ──────────────────────────────────────────

    async def screenshot(self, name: str = None, full_page: bool = False) -> str:
        """Take a screenshot. Returns file path."""
        await self.ensure_ready()
        ts = int(time.time())
        filename = f"{name or 'page'}_{ts}.png"
        path = SCREENSHOTS_DIR / filename
        await self.page.screenshot(path=str(path), full_page=full_page)
        logger.info(f"Screenshot saved: {path}")
        return str(path)

    # ── Wait Helpers ─────────────────────────────────────────

    async def wait_for(self, selector: str, timeout: int = 10000):
        """Wait for an element to appear."""
        await self.page.wait_for_selector(selector, timeout=timeout)

    async def wait_for_navigation(self, timeout: int = 10000):
        """Wait for page navigation to complete."""
        await self.page.wait_for_load_state("domcontentloaded", timeout=timeout)

    async def wait_seconds(self, seconds: float):
        """Wait for a specified number of seconds."""
        await self.page.wait_for_timeout(int(seconds * 1000))

    # ── Advanced ─────────────────────────────────────────────

    async def evaluate_js(self, script: str):
        """Execute arbitrary JavaScript on the page."""
        return await self.page.evaluate(script)

    async def is_element_visible(self, selector: str) -> bool:
        """Check if an element is visible."""
        try:
            return await self.page.locator(selector).first.is_visible()
        except Exception:
            return False

    async def scroll_down(self, pixels: int = 500):
        """Scroll the page down."""
        await self.page.evaluate(f"window.scrollBy(0, {pixels})")

    async def scroll_to_bottom(self):
        """Scroll to the bottom of the page."""
        await self.page.evaluate("window.scrollTo(0, document.body.scrollHeight)")

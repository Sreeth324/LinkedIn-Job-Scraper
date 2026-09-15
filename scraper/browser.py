"""
scraper/browser.py
Manages a persistent Playwright browser context with full stealth patching.
Session cookies are saved to disk so LinkedIn login survives across runs.
Uses page.fill() for reliable form input (no click-then-type fragility).
"""

import asyncio
import logging
import os
import re
from datetime import datetime
from playwright.async_api import async_playwright, BrowserContext, Page

import config
from scraper.stealth import random_viewport, page_load_delay, short_delay, check_for_checkpoint

# playwright-stealth v2 API
try:
    from playwright_stealth import stealth_async as _stealth_async
    _HAS_STEALTH = True
except ImportError:
    _HAS_STEALTH = False

logger = logging.getLogger(__name__)

# JS fingerprint patch applied to every page
_STEALTH_INIT_SCRIPT = """
() => {
    Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
    Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
    Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });
    window.chrome = { runtime: {}, loadTimes: function(){}, csi: function(){}, app: {} };
    const origQuery = window.navigator.permissions.query;
    window.navigator.permissions.query = (p) =>
        p.name === 'notifications'
            ? Promise.resolve({ state: Notification.permission })
            : origQuery(p);
}
"""

_USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:125.0) Gecko/20100101 Firefox/125.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
]


class LinkedInBrowser:
    """Manages a persistent Playwright Chromium session."""

    def __init__(self):
        self._playwright = None
        self._context: BrowserContext | None = None
        self.page: Page | None = None
        self._is_logged_in = False

    # ─────────────────────────────────────────────────────────────────────────
    # Browser lifecycle
    # ─────────────────────────────────────────────────────────────────────────

    async def start(self) -> None:
        """Launch browser with persistent context and stealth settings."""
        import random
        self._playwright = await async_playwright().start()

        vp = random_viewport()
        ua = random.choice(_USER_AGENTS)

        self._context = await self._playwright.chromium.launch_persistent_context(
            user_data_dir=config.SESSION_DIR,
            headless=False,
            viewport=vp,
            user_agent=ua,
            locale="en-US",
            timezone_id="America/New_York",
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-infobars",
                "--disable-extensions",
            ],
        )

        await self._context.add_init_script(_STEALTH_INIT_SCRIPT)

        pages = self._context.pages
        self.page = pages[0] if pages else await self._context.new_page()

        if _HAS_STEALTH:
            await _stealth_async(self.page)

        logger.info("Browser started. Viewport: %s, UA: %.50s", vp, ua)

    async def close(self) -> None:
        """Close browser and persist session cookies."""
        if self._context:
            await self._context.close()
        if self._playwright:
            await self._playwright.stop()
        logger.info("Browser closed. Session saved.")

    # ─────────────────────────────────────────────────────────────────────────
    # Debug
    # ─────────────────────────────────────────────────────────────────────────

    async def _screenshot(self, label: str) -> str:
        """Save a debug screenshot. Returns filepath or empty string."""
        try:
            path = os.path.join(
                config.EXPORTS_DIR,
                f"debug_{label}_{datetime.now().strftime('%H%M%S')}.png",
            )
            await self.page.screenshot(path=path, full_page=True)
            logger.info("Debug screenshot: %s", path)
            return path
        except Exception as e:
            logger.warning("Screenshot failed: %s", e)
            return ""

    # ─────────────────────────────────────────────────────────────────────────
    # Session check
    # ─────────────────────────────────────────────────────────────────────────

    async def is_session_valid(self) -> bool:
        """Return True if existing LinkedIn session is still alive and authenticated."""
        try:
            await self.page.goto(
                "https://www.linkedin.com/feed/",
                wait_until="domcontentloaded",
                timeout=20000,
            )
            await page_load_delay()
            current_url = self.page.url.lower()

            # If redirected to login, checkpoint, or authwall -> NOT authenticated
            if any(bad in current_url for bad in ["/login", "/authwall", "/checkpoint", "uas/login"]):
                logger.info("Session invalid (redirected to login/authwall): %s", self.page.url)
                return False

            # Check context cookies for li_at session cookie
            cookies = await self._context.cookies("https://www.linkedin.com")
            has_li_at = any(c.get("name") == "li_at" and c.get("value") for c in cookies)
            if not has_li_at:
                logger.info("Session invalid: 'li_at' cookie not found")
                return False

            checkpoint = await check_for_checkpoint(self.page)
            if checkpoint:
                logger.warning("Session invalid (checkpoint): %s", checkpoint)
                return False

            # Check for global navigation element or feed in path
            nav_el = await self.page.query_selector(
                "nav.global-nav, #global-nav, .feed-shared-update-v2, [data-view-name='feed-full-update']"
            )
            if nav_el:
                logger.info("Session valid: %s", self.page.url)
                return True

            # If path contains /feed or /mynetwork
            import urllib.parse
            parsed = urllib.parse.urlparse(self.page.url)
            if any(path in parsed.path for path in ["/feed", "/mynetwork", "/dashboard"]):
                logger.info("Session valid by path: %s", self.page.url)
                return True

            logger.info("Session invalid: url=%s", self.page.url)
            return False
        except Exception as e:
            logger.error("Session check error: %s", e)
            return False

    # ─────────────────────────────────────────────────────────────────────────
    # Login
    # ─────────────────────────────────────────────────────────────────────────

    async def login(self, email: str, password: str) -> tuple[bool, str]:
        """
        Log into LinkedIn using page.fill() for maximum reliability.
        Returns (success, human_readable_reason).
        """
        logger.info("Login attempt for: %s", email)
        try:
            # ── 1. Navigate to login page ─────────────────────────────────────
            await self.page.goto(
                "https://www.linkedin.com/login",
                wait_until="domcontentloaded",
                timeout=30000,
            )
            # Wait for JS to fully render the form
            try:
                await self.page.wait_for_load_state("networkidle", timeout=12000)
            except Exception:
                pass
            await asyncio.sleep(3)

            current_url = self.page.url
            page_title = await self.page.title()
            logger.info("Login page loaded: %s | %s", current_url, page_title)

            # Already logged in? (redirected to feed/homepage with nav)
            if any(kw in current_url for kw in ["feed", "mynetwork", "dashboard"]):
                self._is_logged_in = True
                return True, "Already logged in"

            # LinkedIn redirected to homepage — the homepage ALSO has a sign-in form
            # (confirmed by debug screenshot). Treat it as a valid login page.
            if current_url.rstrip("/") in ["https://www.linkedin.com", "https://linkedin.com"]:
                logger.info("Redirected to homepage — will use homepage sign-in form")

            # ── 2. Dismiss cookie/consent banners ─────────────────────────────
            for btn_text in ["Accept cookies", "Accept", "Allow", "Agree"]:
                try:
                    btn = self.page.get_by_role("button", name=btn_text, exact=False)
                    if await btn.count() > 0:
                        await btn.first.click(timeout=3000)
                        logger.info("Cookie banner dismissed: '%s'", btn_text)
                        await asyncio.sleep(2)
                        break
                except Exception:
                    pass

            # Re-navigate if cookie dismissal redirected us
            if "login" not in self.page.url and not any(kw in self.page.url for kw in ["feed", "mynetwork"]):
                await self.page.goto(
                    "https://www.linkedin.com/login",
                    wait_until="domcontentloaded",
                    timeout=20000,
                )
                try:
                    await self.page.wait_for_load_state("networkidle", timeout=10000)
                except Exception:
                    pass
                await asyncio.sleep(2)

            # ── 3. Find email field ───────────────────────────────────────────
            # LinkedIn now renders duplicate hidden input trees in the DOM, so we must
            # target :visible elements specifically to avoid matching hidden inputs.
            EMAIL_SELECTORS = [
                "input[type='email']:visible",
                "#username:visible",
                "input[name='session_key']:visible",
                "input[autocomplete='username']:visible",
                "input[placeholder*='Email']:visible",
                "input[placeholder*='phone']:visible",
                ".sign-in-form input[type='text']:visible",
                "input[name='email']:visible",
                ".login__form input:first-of-type:visible",
            ]
            email_loc = None
            for sel in EMAIL_SELECTORS:
                try:
                    loc = self.page.locator(sel).first
                    if await loc.is_visible(timeout=3000):
                        email_loc = loc
                        logger.info("Email field found: %s", sel)
                        break
                except Exception:
                    continue

            # Fallback: find any visible input intended for email/user via JS
            if not email_loc:
                try:
                    el_handle = await self.page.evaluate_handle('''() => {
                        const inputs = Array.from(document.querySelectorAll('input'));
                        return inputs.find(i => (i.type === 'email' || i.type === 'text' || i.name.includes('user') || i.id.includes('user')) && i.offsetParent !== null);
                    }''')
                    if el_handle and await el_handle.as_element():
                        email_loc = el_handle.as_element()
                        logger.info("Email field found via JS element scan")
                except Exception:
                    pass

            if not email_loc:
                ss = await self._screenshot("no_email_field")
                current_url = self.page.url
                return False, (
                    f"LinkedIn login form not found.\n"
                    f"URL: {current_url}\n"
                    f"Title: {page_title}\n\n"
                    f"What to do RIGHT NOW:\n"
                    f"  1. Look at the Chrome browser window that opened on your screen\n"
                    f"  2. If it shows a cookie/CAPTCHA/security page — complete it\n"
                    f"  3. Navigate to https://www.linkedin.com/login in that window\n"
                    f"  4. Log in manually with your email and password\n"
                    f"  5. Once you see your LinkedIn feed, come back here\n"
                    f"  6. Click Start Scraping — your session is now saved!\n"
                    + (f"\nDebug screenshot: {ss}" if ss else "")
                )

            # ── 4. Find password field ────────────────────────────────────────
            PASS_SELECTORS = [
                "input[type='password']:visible",
                "#password:visible",
                "input[name='session_password']:visible",
                "input[autocomplete='current-password']:visible",
            ]
            pass_loc = None
            for sel in PASS_SELECTORS:
                try:
                    loc = self.page.locator(sel).first
                    if await loc.is_visible(timeout=3000):
                        pass_loc = loc
                        logger.info("Password field found: %s", sel)
                        break
                except Exception:
                    continue

            if not pass_loc:
                try:
                    el_handle = await self.page.evaluate_handle('''() => {
                        const inputs = Array.from(document.querySelectorAll('input'));
                        return inputs.find(i => i.type === 'password' && i.offsetParent !== null);
                    }''')
                    if el_handle and await el_handle.as_element():
                        pass_loc = el_handle.as_element()
                        logger.info("Password field found via JS element scan")
                except Exception:
                    pass

            if not pass_loc:
                return False, "Password field not found on the login page."

            # ── 5. Fill credentials ───────────────────────────────────────────
            await email_loc.fill("")
            await asyncio.sleep(0.4)
            await email_loc.fill(email)
            await asyncio.sleep(0.7)
            await pass_loc.fill("")
            await asyncio.sleep(0.4)
            await pass_loc.fill(password)
            await asyncio.sleep(1.0)
            logger.info("Credentials filled successfully")

            # ── 6. Submit ─────────────────────────────────────────────────────
            # CRITICAL: We must match ONLY the exact "Sign in" button and NOT
            # "Sign in with Microsoft" or "Sign in with Apple".
            submitted = False

            # Method A: Try exact regex match on visible buttons
            try:
                exact_btn = self.page.locator("button:visible").filter(
                    has_text=re.compile(r"^\s*Sign in\s*$", re.IGNORECASE)
                ).first
                if await exact_btn.is_visible(timeout=2000):
                    await exact_btn.click()
                    submitted = True
                    logger.info("Clicked exact 'Sign in' button")
            except Exception as e:
                logger.debug("Exact button locator error: %s", e)

            # Method B: JS evaluation finding exact text match
            if not submitted:
                try:
                    clicked = await self.page.evaluate('''() => {
                        const btns = Array.from(document.querySelectorAll('button'));
                        const btn = btns.find(b => b.innerText.trim().toLowerCase() === 'sign in' && b.offsetParent !== null);
                        if (btn) { btn.click(); return true; }
                        return false;
                    }''')
                    if clicked:
                        submitted = True
                        logger.info("Clicked exact 'Sign in' button via JS")
                except Exception as e:
                    logger.debug("JS submit error: %s", e)

            # Method C: Press Enter on password input field (natively submits login form)
            if not submitted:
                await pass_loc.press("Enter")
                logger.info("Submitted login form via Enter key")

            # ── 7. Wait for navigation ────────────────────────────────────────
            try:
                await self.page.wait_for_load_state("domcontentloaded", timeout=20000)
            except Exception:
                pass
            await asyncio.sleep(4)

            current_url = self.page.url
            page_title = await self.page.title()
            logger.info("After submit: %s | %s", current_url, page_title)

            # ── 8. Check result ───────────────────────────────────────────────

            # Wrong credentials
            err_el = await self.page.query_selector(
                "#error-for-password, #error-for-username, "
                ".form__label--error, [data-test-id='alert-message'], [role='alert']"
            )
            if err_el:
                err_text = (await err_el.inner_text()).strip()
                return False, (
                    f"❌ Wrong email or password.\n"
                    f"LinkedIn says: \"{err_text}\"\n\n"
                    f"Fix: Click 'Change' in the sidebar and re-enter the correct credentials."
                )

            # 2FA / verification
            if any(kw in current_url.lower() for kw in ["checkpoint", "challenge", "verification", "pin", "otp"]):
                return False, (
                    f"🔐 LinkedIn requires 2-Factor Authentication.\n\n"
                    f"What to do:\n"
                    f"  1. Check the browser window — enter the verification code\n"
                    f"  2. Once you're on your LinkedIn feed, click Start Scraping again\n"
                    f"  (Session will be saved — no need to verify again)"
                )

            # CAPTCHA
            checkpoint = await check_for_checkpoint(self.page)
            if checkpoint:
                ss = await self._screenshot("captcha")
                return False, (
                    f"🚧 LinkedIn security check detected.\n{checkpoint}\n\n"
                    f"Fix: Complete the CAPTCHA in the browser window, then try again."
                    + (f"\nScreenshot: {ss}" if ss else "")
                )

            # Success
            if any(kw in current_url for kw in ["feed", "mynetwork", "jobs", "dashboard"]):
                self._is_logged_in = True
                return True, "✅ Login successful"

            # Unknown
            ss = await self._screenshot("unknown")
            return False, (
                f"⚠️ Unexpected page after login.\n"
                f"URL: {current_url}\nTitle: {page_title}\n\n"
                f"Fix: Check the browser window for prompts, then try again."
                + (f"\nScreenshot: {ss}" if ss else "")
            )

        except Exception as e:
            logger.error("Login exception: %s", e)
            ss = await self._screenshot("exception")
            return False, (
                f"🔴 Browser error: {type(e).__name__}: {e}\n\n"
                f"Fix: Try Start Scraping again. If it keeps failing, "
                f"log in manually in the open browser window."
                + (f"\nScreenshot: {ss}" if ss else "")
            )

    # ─────────────────────────────────────────────────────────────────────────

    async def ensure_logged_in(self, email: str, password: str) -> tuple[bool, str]:
        """Check session; log in only if needed."""
        if await self.is_session_valid():
            self._is_logged_in = True
            return True, "Session still valid — skipping login"
        return await self.login(email, password)

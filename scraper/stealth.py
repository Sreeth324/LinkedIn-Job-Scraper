"""
scraper/stealth.py
Stealth and anti-ban utilities:
- Gaussian-distributed random delays (optimized for performance and safety)
- Realistic scroll behaviour
- Fast checkpoint detection without slow full-DOM string transfers
"""

import asyncio
import random
import logging
from playwright.async_api import Page

logger = logging.getLogger(__name__)


def _gaussian_delay(low: float, high: float) -> float:
    """Return a Gaussian-distributed delay clamped between low and high."""
    mean = (low + high) / 2
    sigma = (high - low) / 6
    value = random.gauss(mean, sigma)
    return max(low, min(high, value))


async def short_delay() -> None:
    """Short pause between UI actions (0.8–1.8s)."""
    await asyncio.sleep(_gaussian_delay(0.8, 1.8))


async def page_load_delay() -> None:
    """Pause after page navigation (1.5–3.0s)."""
    await asyncio.sleep(_gaussian_delay(1.5, 3.0))


async def micro_delay() -> None:
    """Tiny pause (0.1–0.3s)."""
    await asyncio.sleep(_gaussian_delay(0.1, 0.3))


async def human_scroll(page: Page, total_distance: int = 2000) -> None:
    """Smooth, natural scroll down to trigger LinkedIn infinite scroll."""
    try:
        await page.evaluate(f"""
            () => {{
                window.scrollBy({{
                    top: {total_distance},
                    left: 0,
                    behavior: 'smooth'
                }});
            }}
        """)
        await asyncio.sleep(_gaussian_delay(0.8, 1.6))
    except Exception as e:
        logger.debug("Scroll error: %s", e)


def random_viewport() -> dict:
    """Return a randomised viewport size mimicking common desktop resolutions."""
    presets = [
        (1366, 768), (1440, 900), (1536, 864), (1600, 900), (1920, 1080),
    ]
    w, h = random.choice(presets)
    return {"width": w, "height": h}


async def check_for_checkpoint(page: Page) -> str | None:
    """
    Fast detection of LinkedIn checkpoints, CAPTCHAs, or authwalls.
    Uses URL inspection and in-browser DOM checks without heavy page.content() serialization.
    """
    try:
        url = page.url.lower()
        checkpoint_patterns = [
            "checkpoint", "authwall", "login-submit",
            "security-verification", "captcha", "challenge",
        ]
        for pattern in checkpoint_patterns:
            if pattern in url:
                return f"Checkpoint detected: {page.url}"

        # Fast in-browser selector check
        is_blocked = await page.evaluate("""
            () => {
                const bodyText = document.body ? document.body.innerText.substring(0, 1000).toLowerCase() : '';
                if (bodyText.includes("unusual activity") || bodyText.includes("security check") || bodyText.includes("verify you're a human")) {
                    return true;
                }
                return !!document.querySelector("iframe[src*='captcha'], #checkpoint-challenge, .challenge-page");
            }
        """)
        if is_blocked:
            return "Security checkpoint / challenge detected on page"

        return None
    except Exception:
        return None

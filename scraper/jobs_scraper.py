"""
scraper/jobs_scraper.py
High-speed LinkedIn Jobs search scraper.
Uses in-browser batch JavaScript evaluation for quick extraction.
"""

import asyncio
import hashlib
import logging
import urllib.parse
from datetime import datetime
from typing import Callable, Optional

from playwright.async_api import Page

import config
from scraper.stealth import human_scroll, short_delay, page_load_delay, check_for_checkpoint, micro_delay

logger = logging.getLogger(__name__)


def _build_jobs_search_url(
    keyword: str,
    date_filter: str,
    location_type: str = "global",
    location_name: str = "",
) -> str:
    """Build a LinkedIn Jobs search URL with keyword, location, and date filter."""
    encoded_kw = urllib.parse.quote(keyword)
    date_param = config.JOBS_DATE_FILTER_MAP.get(date_filter, "r604800")
    base_url = f"https://www.linkedin.com/jobs/search/?keywords={encoded_kw}&f_TPR={date_param}&sortBy=DD"

    if location_type == "india":
        if location_name and location_name.strip():
            loc = f"{location_name.strip()}, India"
        else:
            loc = "India"
        base_url += f"&location={urllib.parse.quote(loc)}"

    return base_url


_JOBS_BATCH_JS = """
() => {
    const cards = Array.from(document.querySelectorAll(
        ".job-card-list__entity-lockup, .base-card, li.jobs-search-results__list-item, div.job-card-container"
    ));
    const results = [];

    cards.forEach(card => {
        try {
            const titleEl = card.querySelector(".job-card-list__title, .job-card-container__link, h3.base-search-card__title, a.job-card-list__title--link");
            const jobTitle = titleEl ? titleEl.innerText.trim() : "";
            if (!jobTitle) return;

            const companyEl = card.querySelector(".job-card-container__company-name, h4.base-search-card__subtitle, a.hidden-nested-link, .job-card-container__primary-description");
            const company = companyEl ? companyEl.innerText.trim() : "";

            const locationEl = card.querySelector(".job-card-container__metadata-item, .job-search-card__location, li.job-card-container__metadata-item");
            const location = locationEl ? locationEl.innerText.trim() : "";

            let rawPostUrl = "";
            const linkEl = card.querySelector("a.job-card-list__title, a.base-card__full-link, a.job-card-container__link, a[href*='/jobs/view/']");
            if (linkEl && linkEl.getAttribute("href")) {
                let h = linkEl.getAttribute("href");
                rawPostUrl = h.startsWith("http") ? h : "https://www.linkedin.com" + h;
                rawPostUrl = rawPostUrl.split("?")[0];
            }

            const timeEl = card.querySelector("time, .job-search-card__listdate");
            const timestampText = timeEl ? (timeEl.getAttribute("datetime") || timeEl.innerText).trim() : "";

            results.push({
                job_title: jobTitle,
                company: company,
                location: location,
                raw_post_url: rawPostUrl,
                timestamp_text: timestampText
            });
        } catch(e) {}
    });

    return results;
}
"""


async def scrape_jobs(
    page: Page,
    keyword: str,
    date_filter: str,
    target_count: int,
    existing_ids: set[str],
    location_type: str = "global",
    location_name: str = "",
    progress_callback=None,
) -> list[dict]:
    """
    Scrape LinkedIn Jobs search results quickly.
    """
    url = _build_jobs_search_url(
        keyword=keyword,
        date_filter=date_filter,
        location_type=location_type,
        location_name=location_name,
    )
    logger.info("Jobs scrape URL: %s", url)

    await page.goto(url, wait_until="domcontentloaded", timeout=25000)
    await page_load_delay()

    checkpoint = await check_for_checkpoint(page)
    if checkpoint:
        logger.error("Checkpoint on jobs page: %s", checkpoint)
        if progress_callback:
            await progress_callback(f"⚠️ LinkedIn checkpoint: {checkpoint}", 0)
        return []

    posts = []
    seen_ids = set(existing_ids)
    scroll_attempts = 0
    max_scroll_attempts = 8

    while len(posts) < target_count and scroll_attempts < max_scroll_attempts:
        raw_cards = await page.evaluate(_JOBS_BATCH_JS)
        new_in_pass = 0

        for raw in raw_cards:
            if len(posts) >= target_count:
                break

            job_title = raw["job_title"]
            company = raw["company"]
            loc = raw["location"]
            raw_post_url = raw["raw_post_url"]

            job_hash = hashlib.md5((job_title + company + loc).encode()).hexdigest()[:16]
            post_id = raw_post_url if raw_post_url else f"job_{job_hash}"

            if post_id in seen_ids:
                continue

            seen_ids.add(post_id)
            new_in_pass += 1

            post_url = raw_post_url if raw_post_url else (
                f"https://www.linkedin.com/jobs/search/?keywords={urllib.parse.quote(job_title or keyword)}"
            )

            posts.append({
                "post_id": post_id,
                "source": "jobs",
                "author_name": company or "Company",
                "author_headline": "Job Listing",
                "author_url": "",
                "author_avatar": "",
                "post_text": f"{job_title} at {company} — {loc}",
                "post_url": post_url,
                "timestamp_text": raw["timestamp_text"],
                "reactions": "",
                "comments": "",
                "job_title": job_title,
                "company": company,
                "location": loc,
                "emails": "",
                "phones": "",
                "hashtags": "",
                "skills": "",
                "experience_level": "",
                "salary_range": "",
                "ai_score": 60,  # Job listings are definitively hiring posts
                "scraped_at": datetime.utcnow().isoformat(),
            })

            if progress_callback:
                await progress_callback(
                    f"💼 [{len(posts)}/{target_count}] {job_title[:30]} at {company[:20]}",
                    len(posts),
                )

        if len(posts) >= target_count or (new_in_pass == 0 and scroll_attempts >= 3):
            break

        await human_scroll(page, total_distance=1600)
        scroll_attempts += 1

    logger.info("Jobs scraper finished. Collected: %d", len(posts))
    return posts

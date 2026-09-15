"""
scraper/__init__.py
Main scraper orchestrator: scrapes LinkedIn user posts from feed/content search
based on job role keyword, location, and date filters, enforces anti-ban cool-down,
handles deduplication, and emits real-time progress events.

AI enhancements:
- Query optimization: GPT-6 Astra generates optimized search queries
- AI extraction: batch post enrichment with hiring confidence filtering
"""

import asyncio
import logging
import math
import time
from typing import AsyncGenerator

import config
from scraper.browser import LinkedInBrowser
from scraper.feed_scraper import scrape_feed
from scraper.jobs_scraper import scrape_jobs
from data.db import get_all_post_ids, insert_posts, log_run, get_stats

logger = logging.getLogger(__name__)

# Track last run time for cool-down enforcement
_last_run_time: float = 0.0


async def run_scraper(
    email: str,
    password: str,
    keyword: str,
    date_filter: str,
    hiring_terms: list[str],
    batch_size: int,
    progress_queue: asyncio.Queue,
    location_type: str = "global",
    location_name: str = "",
) -> dict:
    """
    Full scraping session: login â†’ AI query optimization â†’ scrape user posts â†’ save â†’ return summary.

    Emits progress messages to progress_queue as dicts:
        {"message": str, "count": int, "done": bool, "error": str | None}
    """
    global _last_run_time

    async def progress(msg: str, count: int = 0):
        await progress_queue.put({"message": msg, "count": count, "done": False, "error": None})

    # â”€â”€ Cool-down enforcement â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    elapsed = time.time() - _last_run_time
    if _last_run_time > 0 and elapsed < config.MIN_SESSION_COOLDOWN_SECS:
        wait_secs = int(config.MIN_SESSION_COOLDOWN_SECS - elapsed)
        await progress(f"â³ Cool-down active. Please wait {wait_secs}s before next run.")
        await progress_queue.put({
            "message": f"Cool-down {wait_secs}s remaining.",
            "count": 0,
            "done": True,
            "error": f"COOLDOWN:{wait_secs}",
        })
        return {"error": f"cooldown:{wait_secs}"}

    loc_desc = "Global (Worldwide)"
    if location_type == "india":
        loc_desc = f"India â€” {location_name}" if location_name.strip() else "India (All)"

    await progress(f"ðŸš€ Searching LinkedIn for user posts regarding '{keyword or 'Hiring'}'")
    await progress(f"ðŸ“ Location: {loc_desc} | Date: {date_filter} | Target: {batch_size} posts")

    # â”€â”€ AI Query Optimization â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    optimized_queries = [keyword]
    if config.AI_ENABLED and keyword:
        try:
            from ai.query_optimizer import optimize_search_queries
            await progress("ðŸ§  AI optimizing search queries...")
            optimized_queries = optimize_search_queries(
                keyword=keyword,
                location_type=location_type,
                location_name=location_name,
                hiring_terms=hiring_terms,
            )
            await progress(f"âœ¨ AI generated {len(optimized_queries)} optimized queries: {', '.join(repr(q) for q in optimized_queries)}")
        except Exception as e:
            logger.warning("Query optimization failed: %s â€” using original keyword", e)

    # â”€â”€ Load existing IDs for deduplication â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    existing_ids = get_all_post_ids()
    await progress(f"ðŸ—„ï¸ Loaded {len(existing_ids)} existing post IDs from database")

    browser = LinkedInBrowser()
    all_posts = []

    try:
        await progress("ðŸŒ Launching browser...")
        await browser.start()

        await progress("ðŸ” Checking session / logging in...")
        logged_in, login_reason = await browser.ensure_logged_in(email, password)
        if not logged_in:
            for line in login_reason.strip().splitlines():
                if line.strip():
                    await progress(f"  {line.strip()}")
            await progress_queue.put({
                "message": login_reason,
                "count": 0, "done": True, "error": "LOGIN_FAILED",
            })
            return {"error": "LOGIN_FAILED"}

        await progress(f"âœ… {login_reason}")

        # â”€â”€ Feed User Posts Scraping â€” try each optimized query â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
        for i, query in enumerate(optimized_queries):
            if len(all_posts) >= batch_size:
                break

            remaining_target = batch_size - len(all_posts)
            query_label = f"query {i+1}/{len(optimized_queries)}" if len(optimized_queries) > 1 else "query"
            await progress(f"ðŸ“° Scraping LinkedIn posts ({query_label}): '{query}'...")

            feed_posts = await scrape_feed(
                page=browser.page,
                keyword=query,
                date_filter=date_filter,
                hiring_terms=hiring_terms,
                target_count=remaining_target,
                existing_ids=existing_ids | {p["post_id"] for p in all_posts},
                location_type=location_type,
                location_name=location_name,
                progress_callback=progress,
            )
            all_posts.extend(feed_posts)
            await progress(f"âœ… Query {i+1} yielded {len(feed_posts)} posts. Total: {len(all_posts)}", len(all_posts))

        # If feed posts reached less than target, supplement with job listings
        if len(all_posts) < batch_size:
            remaining = batch_size - len(all_posts)
            await progress(f"ðŸ’¼ Searching job listings for '{keyword}' to reach target count...")
            job_posts = await scrape_jobs(
                page=browser.page,
                keyword=keyword,
                date_filter=date_filter,
                target_count=remaining,
                existing_ids=existing_ids | {p["post_id"] for p in all_posts},
                location_type=location_type,
                location_name=location_name,
                progress_callback=progress,
            )
            all_posts.extend(job_posts)
            await progress(f"âœ… Total collected: {len(all_posts)} posts and listings", len(all_posts))

    except Exception as e:
        logger.exception("Scraper error: %s", e)
        await progress_queue.put({
            "message": f"âŒ Scraper error: {e}",
            "count": len(all_posts), "done": True, "error": str(e),
        })
        return {"error": str(e)}
    finally:
        await browser.close()

    # â”€â”€ Save to DB â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    new_count = insert_posts(all_posts, keyword=keyword, date_filter=date_filter)
    stats = get_stats()
    _last_run_time = time.time()

    log_run(keyword, date_filter, new_count, stats["total"])

    await progress_queue.put({
        "message": f"ðŸŽ‰ Done! {new_count} new posts saved. Total in DB: {stats['total']}",
        "count": new_count,
        "done": True,
        "error": None,
        "stats": stats,
    })

    return {"new": new_count, "total": stats["total"], "stats": stats}



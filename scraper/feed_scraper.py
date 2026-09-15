"""
scraper/feed_scraper.py
High-speed LinkedIn Content & Feed Search scraper for user posts.
Uses in-browser JavaScript batch extraction for ultra-fast performance.
Post data is then enriched by GPT-6 Astra for accurate extraction and
relevance filtering (removes junk posts before saving to DB).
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


def _build_feed_search_url(
    keyword: str,
    date_filter: str,
    hiring_terms: list[str] = None,
    location_type: str = "global",
    location_name: str = "",
) -> str:
    """Build a clean LinkedIn content search URL for user posts matching job keyword and location."""
    query_terms = []

    clean_kw = keyword.strip() if keyword else ""
    if clean_kw:
        query_terms.append(f'"{clean_kw}"' if " " in clean_kw else clean_kw)

    if hiring_terms:
        clean_terms = []
        for t in hiring_terms[:3]:
            t_clean = t.replace("'", "").replace('"', "").strip()
            if t_clean:
                clean_terms.append(f'"{t_clean}"' if " " in t_clean else t_clean)
        if clean_terms:
            query_terms.append(f'({" OR ".join(clean_terms)})')
    else:
        query_terms.append('("hiring" OR "job opening")')

    if location_type == "india":
        if location_name and location_name.strip():
            city_state = location_name.strip().replace('"', "")
            query_terms.append(f'"{city_state}"')
        else:
            query_terms.append('("India" OR "Bengaluru" OR "Bangalore" OR "Mumbai" OR "Delhi" OR "Hyderabad" OR "Pune")')

    full_query = " ".join(query_terms)
    encoded_query = urllib.parse.quote(full_query)

    date_param = config.CONTENT_DATE_FILTER_MAP.get(date_filter, "%22past-24h%22")
    return (
        f"https://www.linkedin.com/search/results/content/"
        f"?keywords={encoded_query}&datePosted={date_param}&sortBy=%22date_posted%22"
    )


# â”€â”€ Fast In-Browser Batch Extraction JS â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
_BATCH_EXTRACT_JS = """
() => {
    // Expand 'see more' buttons quickly
    document.querySelectorAll(
        "button.feed-shared-inline-show-more-text__see-more-less-toggle, " +
        "button[aria-label*='see more'], button.inline-show-more-text__button"
    ).forEach(btn => {
        try { btn.click(); } catch(e) {}
    });

    const cardSelectors = [
        ".feed-shared-update-v2",
        "[data-urn*='activity']",
        "[data-urn*='share']",
        "[data-view-name='feed-full-update']",
        ".occludable-update",
        "li.reusable-search__result-container",
        "div.search-results-container div.artdeco-card"
    ];

    const cards = Array.from(document.querySelectorAll(cardSelectors.join(",")));
    const results = [];

    cards.forEach(card => {
        try {
            // Text
            const textEl = card.querySelector(
                ".feed-shared-update-v2__description, .update-components-text, " +
                ".feed-shared-inline-show-more-text, [data-view-name='feed-full-update'] span.break-words, " +
                ".feed-shared-text, .feed-shared-text-view, .update-components-text span[dir='ltr'], " +
                "div.feed-shared-update-v2__commentary, span.break-words"
            );
            const postText = textEl ? textEl.innerText.trim() : "";
            if (!postText || postText.length < 10) return;

            // Author Name
            const authorEl = card.querySelector(
                ".update-components-actor__name, .feed-shared-actor__name, " +
                "span.update-components-actor__title span[dir='ltr'], " +
                ".update-components-actor__title span[aria-hidden='true'], " +
                "a.update-components-actor__meta-link span[aria-hidden='true'], " +
                ".update-components-actor__single-line-truncate"
            );
            const authorName = authorEl ? authorEl.innerText.trim().split('\\n')[0] : "LinkedIn User";

            // Author Headline
            const headlineEl = card.querySelector(
                ".update-components-actor__description, .feed-shared-actor__description, " +
                ".update-components-actor__headline, .update-components-actor__sub-description"
            );
            const authorHeadline = headlineEl ? headlineEl.innerText.trim() : "";

            // Author URL
            const authorLinkEl = card.querySelector(
                "a.update-components-actor__meta-link, a.feed-shared-actor__container-link, " +
                "a.update-components-actor__image, a[data-field='actor_image']"
            );
            let authorUrl = authorLinkEl ? (authorLinkEl.getAttribute("href") || "") : "";
            if (authorUrl && !authorUrl.startsWith("http")) {
                authorUrl = "https://www.linkedin.com" + authorUrl;
            }
            authorUrl = authorUrl.split("?")[0];

            // Author Avatar
            const avatarEl = card.querySelector(
                "img.update-components-actor__avatar-image, img.feed-shared-actor__avatar-image, " +
                ".update-components-actor__avatar img"
            );
            const avatarUrl = avatarEl ? (avatarEl.getAttribute("src") || "") : "";

            // Timestamp
            const timeEl = card.querySelector(
                "time, .update-components-actor__sub-description, " +
                ".feed-shared-actor__sub-description, span.feed-shared-actor__sub-description"
            );
            const timestampText = timeEl ? timeEl.innerText.trim().split('â€¢')[0].trim() : "";

            // Reactions
            const reactEl = card.querySelector(
                ".social-details-social-counts__reactions-count, " +
                "[data-test-id='social-actions__reaction-count'], " +
                ".social-details-social-counts__item--reactions"
            );
            const reactions = reactEl ? reactEl.innerText.trim() : "0";

            // Comments
            const commentEl = card.querySelector(
                ".social-details-social-counts__comments, " +
                "[data-test-id='social-actions__comments'], " +
                ".social-details-social-counts__item--comments"
            );
            const comments = commentEl ? commentEl.innerText.trim() : "0";

            // Post URL
            let rawPostUrl = "";
            const urnEl = card.querySelector(
                "a[href*='/posts/'], a[href*='/feed/update/'], a.feed-shared-update-v2__permalink"
            );
            if (urnEl && urnEl.getAttribute("href")) {
                let h = urnEl.getAttribute("href");
                rawPostUrl = h.startsWith("http") ? h : "https://www.linkedin.com" + h;
                rawPostUrl = rawPostUrl.split("?")[0];
            }

            if (!rawPostUrl) {
                const urnAttr = card.getAttribute("data-urn") || card.getAttribute("data-chameleon-result-urn") || "";
                if (urnAttr.includes("activity") || urnAttr.includes("share") || urnAttr.includes("ugcPost")) {
                    const parts = urnAttr.split(":");
                    const urnId = parts[parts.length - 1];
                    rawPostUrl = `https://www.linkedin.com/feed/update/urn:li:activity:${urnId}/`;
                }
            }

            results.push({
                post_text: postText,
                author_name: authorName,
                author_headline: authorHeadline,
                author_url: authorUrl,
                author_avatar: avatarUrl,
                timestamp_text: timestampText,
                reactions: reactions,
                comments: comments,
                raw_post_url: rawPostUrl
            });
        } catch(e) {}
    });

    return results;
}
"""


async def scrape_feed(
    page: Page,
    keyword: str,
    date_filter: str,
    hiring_terms: list[str],
    target_count: int,
    existing_ids: set[str],
    location_type: str = "global",
    location_name: str = "",
    progress_callback=None,
) -> list[dict]:
    """
    Scrape LinkedIn Content search results for posts posted by users with high speed.
    Uses AI batch extraction for accurate, enriched data with junk filtering.
    """
    from scraper.ai_extractor import extract_batch

    url = _build_feed_search_url(
        keyword=keyword,
        date_filter=date_filter,
        hiring_terms=hiring_terms,
        location_type=location_type,
        location_name=location_name,
    )
    logger.info("Feed search scrape URL: %s", url)

    await page.goto(url, wait_until="domcontentloaded", timeout=30000)
    await page_load_delay()

    checkpoint = await check_for_checkpoint(page)
    if checkpoint:
        logger.error("Checkpoint on feed page: %s", checkpoint)
        if progress_callback:
            await progress_callback(f"âš ï¸ LinkedIn checkpoint detected: {checkpoint}", 0)
        return []

    posts = []
    seen_ids = set(existing_ids)
    scroll_attempts = 0
    max_scroll_attempts = 15
    consecutive_empty_scrolls = 0

    # Buffer raw cards between AI batch calls
    raw_buffer: list[dict] = []
    seen_texts: set[str] = set()

    async def _flush_ai_batch(raw_cards: list[dict]) -> list[dict]:
        """Run AI extraction on a batch of raw cards and return enriched post dicts."""
        texts = [r["post_text"] for r in raw_cards]
        ai_results = await extract_batch(texts)

        enriched = []
        for raw, ai in zip(raw_cards, ai_results):
            # Filter low-confidence posts
            if ai["hiring_confidence"] < config.AI_HIRING_CONFIDENCE_THRESHOLD:
                logger.debug("Skipped low-confidence post (%.2f): %sâ€¦", ai["hiring_confidence"], raw["post_text"][:40])
                continue

            post_text = raw["post_text"]
            author_name = raw["author_name"]
            raw_post_url = raw["raw_post_url"]

            text_hash = hashlib.md5((author_name + post_text[:80]).encode()).hexdigest()[:16]
            post_id = raw_post_url if raw_post_url else f"feed_{text_hash}"

            if post_id in seen_ids:
                continue
            seen_ids.add(post_id)

            post_url = raw_post_url if raw_post_url else (
                raw["author_url"] if raw["author_url"]
                else f"https://www.linkedin.com/search/results/content/?keywords={urllib.parse.quote(keyword or 'hiring')}"
            )

            enriched.append({
                "post_id": post_id,
                "source": "feed",
                "author_name": author_name,
                "author_headline": raw["author_headline"],
                "author_url": raw["author_url"],
                "author_avatar": raw["author_avatar"],
                "post_text": post_text,
                "post_url": post_url,
                "timestamp_text": raw["timestamp_text"],
                "reactions": raw["reactions"],
                "comments": raw["comments"],
                # AI-enriched fields
                "job_title": ai.get("job_title") or "",
                "company": ai.get("company") or "",
                "location": ai.get("location") or "",
                "emails": ", ".join(ai.get("emails") or []),
                "phones": ", ".join(ai.get("phones") or []),
                "hashtags": "",  # kept for backward compat
                "skills": ", ".join(ai.get("skills") or []),
                "experience_level": ai.get("experience_level") or "",
                "salary_range": ai.get("salary_range") or "",
                "ai_score": ai.get("ai_score", 0),
                "scraped_at": datetime.utcnow().isoformat(),
            })
        return enriched

    while len(posts) < target_count and scroll_attempts < max_scroll_attempts:
        raw_cards = await page.evaluate(_BATCH_EXTRACT_JS)
        new_in_this_pass = 0

        # Deduplicate by text before buffering
        for raw in raw_cards:
            text_key = raw["post_text"][:80]
            if text_key in seen_texts:
                continue
            seen_texts.add(text_key)
            raw_buffer.append(raw)

        # Process in AI batches when buffer is full or we have enough
        batch_size = config.AI_EXTRACT_BATCH_SIZE
        while len(raw_buffer) >= batch_size or (len(raw_buffer) > 0 and len(posts) + len(raw_buffer) >= target_count):
            batch = raw_buffer[:batch_size]
            raw_buffer = raw_buffer[batch_size:]

            if progress_callback:
                await progress_callback(
                    f"ðŸ¤– AI analyzing batch of {len(batch)} posts...", len(posts)
                )

            enriched = await _flush_ai_batch(batch)
            for p in enriched:
                if len(posts) >= target_count:
                    break
                posts.append(p)
                new_in_this_pass += 1
                if progress_callback:
                    await progress_callback(
                        f"âœ… [{len(posts)}/{target_count}] {p['author_name'][:20]}: {p['post_text'][:40]}...",
                        len(posts),
                    )

        if len(posts) >= target_count:
            break

        if new_in_this_pass == 0:
            consecutive_empty_scrolls += 1
            if consecutive_empty_scrolls >= 4:
                logger.info("No more new cards loaded after multiple scrolls.")
                break
        else:
            consecutive_empty_scrolls = 0

        # Scroll to load next batch
        await human_scroll(page, total_distance=1800)
        scroll_attempts += 1

        checkpoint = await check_for_checkpoint(page)
        if checkpoint:
            logger.warning("Checkpoint during scroll: %s", checkpoint)
            break

    # Flush any remaining buffer
    if raw_buffer and len(posts) < target_count:
        if progress_callback:
            await progress_callback(f"ðŸ¤– AI analyzing final batch of {len(raw_buffer)} posts...", len(posts))
        enriched = await _flush_ai_batch(raw_buffer)
        for p in enriched:
            if len(posts) >= target_count:
                break
            posts.append(p)

    logger.info("Feed scraper finished. Collected %d user posts in %d scrolls", len(posts), scroll_attempts)
    return posts

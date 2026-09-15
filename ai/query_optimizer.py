"""
ai/query_optimizer.py
Uses GPT-6 Astra to generate optimized LinkedIn search queries
based on the user's keyword and context.

Benefit: Fewer scroll iterations needed → faster scraping.
"""

import logging
from typing import Optional

import config

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = """You are a LinkedIn search query optimization expert.
Given a job keyword and optional location, generate 2-3 optimized search queries
that will surface the most relevant hiring posts on LinkedIn.

Rules:
- Each query should be a string that can be used in LinkedIn's content search
- Mix broad and specific terms for maximum coverage
- Include relevant hiring trigger phrases naturally
- Keep each query under 120 characters
- Return ONLY a JSON array of strings, no explanation

Example output: ["Senior Python Engineer hiring apply now", "Python backend developer job opening remote", "Python tech lead opportunity join team"]"""


def optimize_search_queries(
    keyword: str,
    location_type: str = "global",
    location_name: str = "",
    hiring_terms: list[str] | None = None,
) -> list[str]:
    """
    Generate optimized LinkedIn search queries using GPT-6 Astra.
    Returns a list of 2-3 query strings. Falls back to simple keyword if AI fails.
    """
    if not config.AI_ENABLED:
        return [keyword] if keyword else ["hiring job opening"]

    try:
        from openai import OpenAI
        client = OpenAI(
            api_key=config.EXPERIENTIAL_API_KEY,
            base_url=config.EXPERIENTIAL_BASE_URL,
        )

        context_parts = [f"Keyword: {keyword or 'hiring'}"]
        if location_type == "india":
            context_parts.append(f"Location: India{' - ' + location_name if location_name else ''}")
        if hiring_terms:
            context_parts.append(f"Hiring signals: {', '.join(hiring_terms[:4])}")

        user_prompt = "\n".join(context_parts)

        response = client.chat.completions.create(
            model=config.AI_CHAT_MODEL,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.4,
            max_tokens=300,
        )

        import json, re
        raw = (response.choices[0].message.content or "").strip()
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)

        queries = json.loads(raw)
        if isinstance(queries, list) and queries:
            logger.info("AI generated %d optimized queries for '%s'", len(queries), keyword)
            return [str(q).strip() for q in queries if q][:3]

    except Exception as e:
        logger.warning("Query optimizer failed: %s — using fallback", e)

    # Fallback: original keyword
    return [keyword] if keyword else ["hiring job opening"]

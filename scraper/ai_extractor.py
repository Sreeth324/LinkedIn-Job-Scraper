"""
scraper/ai_extractor.py
AI-powered batch extraction of structured data from LinkedIn post text,
using GPT-6 Astra via Experiential Labs (OpenAI-compatible API).

Replaces regex-based extraction with LLM intelligence:
- Accurate job title, company, location extraction
- Hiring confidence score (filters junk posts)
- Skills, experience level, salary range detection
- Falls back gracefully to regex if AI is unavailable.
"""

import json
import logging
import re
from typing import Optional

import config
from scraper.extractor import extract_all as _regex_extract_all

logger = logging.getLogger(__name__)

# ── OpenAI client (lazy init) ─────────────────────────────────────────────────
_client = None


def _get_client():
    global _client
    if _client is None:
        from openai import OpenAI
        _client = OpenAI(
            api_key=config.EXPERIENTIAL_API_KEY,
            base_url=config.EXPERIENTIAL_BASE_URL,
        )
    return _client


# ── Prompt ────────────────────────────────────────────────────────────────────
_SYSTEM_PROMPT = """You are a LinkedIn post data extractor. Given a batch of LinkedIn post texts,
extract structured hiring/job information from each.

Return a JSON array where each element corresponds to one post (in the same order as input).
Each element must have these exact fields:
{
  "job_title": "string or null",
  "company": "string or null",
  "location": "string or null (e.g. 'Bangalore', 'Remote', 'Hybrid - New York')",
  "skills": ["list", "of", "skills"],
  "experience_level": "null | 'internship' | 'junior' | 'mid' | 'senior' | 'lead' | 'director'",
  "salary_range": "string or null (e.g. '$80k-100k', '₹15-20 LPA')",
  "emails": ["extracted@email.com"],
  "phones": ["phone numbers"],
  "is_hiring_post": true/false,
  "hiring_confidence": 0.0-1.0,
  "ai_score": 0-100
}

Rules:
- hiring_confidence: 1.0 = definitely a real job posting, 0.0 = not hiring related at all
- ai_score: overall quality/actionability score (100 = has contact info + clear role + company + location)
- If a field is genuinely absent, use null or [] (never guess)
- Be concise with strings, max 80 chars each
- Do NOT include any explanation — only the JSON array"""


def _build_user_prompt(post_texts: list[str]) -> str:
    lines = []
    for i, text in enumerate(post_texts):
        cleaned = text.replace("\n", " ").strip()[:500]
        lines.append(f"[{i}] {cleaned}")
    return "Extract from these posts:\n\n" + "\n\n".join(lines)


def _safe_parse_json(text: str) -> list[dict] | None:
    """Try to parse JSON from model response, stripping markdown fences."""
    text = text.strip()
    # Strip ```json ... ``` fences
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
        if isinstance(data, list):
            return data
    except Exception:
        pass
    # Try to find the JSON array inside the response
    match = re.search(r"\[.*\]", text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group())
        except Exception:
            pass
    return None


def _fallback_extract(post_text: str) -> dict:
    """Regex-based fallback extraction when AI is unavailable."""
    r = _regex_extract_all(post_text)
    return {
        "job_title": r.get("job_title"),
        "company": r.get("company"),
        "location": r.get("location"),
        "skills": [],
        "experience_level": None,
        "salary_range": None,
        "emails": r.get("emails", []),
        "phones": r.get("phones", []),
        "is_hiring_post": True,
        "hiring_confidence": 0.6,  # regex can't judge confidence
        "ai_score": 50,
    }


async def extract_batch(post_texts: list[str]) -> list[dict]:
    """
    Extract structured data from a batch of post texts using GPT-6 Astra.
    Returns one dict per post text (same order).
    Falls back to regex if AI is disabled or fails.
    """
    if not config.AI_ENABLED or not post_texts:
        logger.info("AI disabled — using regex extractor for %d posts", len(post_texts))
        return [_fallback_extract(t) for t in post_texts]

    try:
        client = _get_client()
        user_prompt = _build_user_prompt(post_texts)

        response = client.chat.completions.create(
            model=config.AI_EXTRACT_MODEL,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.1,
            max_tokens=4000,
        )

        raw = response.choices[0].message.content or ""
        results = _safe_parse_json(raw)

        if results and len(results) == len(post_texts):
            logger.info("AI extracted %d posts successfully", len(post_texts))
            # Normalize each result
            normalized = []
            for r in results:
                normalized.append({
                    "job_title": (r.get("job_title") or "")[:80] or None,
                    "company": (r.get("company") or "")[:60] or None,
                    "location": (r.get("location") or "")[:60] or None,
                    "skills": r.get("skills") or [],
                    "experience_level": r.get("experience_level"),
                    "salary_range": (r.get("salary_range") or "")[:60] or None,
                    "emails": r.get("emails") or [],
                    "phones": r.get("phones") or [],
                    "is_hiring_post": bool(r.get("is_hiring_post", True)),
                    "hiring_confidence": float(r.get("hiring_confidence", 0.6)),
                    "ai_score": int(r.get("ai_score", 50)),
                })
            return normalized
        else:
            logger.warning(
                "AI returned %d results for %d posts — falling back to regex",
                len(results) if results else 0,
                len(post_texts),
            )

    except Exception as e:
        logger.error("AI extraction failed: %s — falling back to regex", e)

    # Fallback
    return [_fallback_extract(t) for t in post_texts]

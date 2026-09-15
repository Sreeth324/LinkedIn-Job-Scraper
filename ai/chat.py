"""
ai/chat.py
AI Chat Assistant for the LinkedIn Scraper dashboard.
Answers natural language questions about scraped data using GPT-6 Astra.
"""

import logging
from datetime import datetime

import config

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = """You are an intelligent assistant embedded in a LinkedIn Job Scraper dashboard.
You have access to a summary of recently scraped LinkedIn posts and can answer questions about them.

You can:
- Identify which companies are hiring for specific roles
- Summarize hiring trends from the data
- Suggest better search keywords for future scrapes
- Answer questions about specific roles, locations, or skills in the data
- Help the user understand what the data means

Be concise, insightful, and actionable. Format responses with bullet points when listing items.
If the data doesn't contain enough info to answer, say so honestly and suggest a better scrape query."""


def _build_context(posts: list[dict], stats: dict) -> str:
    """Build a compact context string from recent posts for the AI."""
    lines = [
        f"DATABASE SUMMARY: {stats.get('total', 0)} total posts scraped.",
        f"- Feed posts: {stats.get('feed', 0)}",
        f"- Job listings: {stats.get('jobs', 0)}",
        f"- Last scrape: {stats.get('last_run_at', 'unknown')}",
        "",
        f"RECENT POSTS ({len(posts)} shown):",
    ]

    for p in posts[:40]:  # cap context size
        parts = []
        if p.get("job_title"):
            parts.append(f"Role: {p['job_title']}")
        if p.get("company"):
            parts.append(f"Company: {p['company']}")
        if p.get("location"):
            parts.append(f"Loc: {p['location']}")
        if p.get("skills"):
            skills = p["skills"] if isinstance(p["skills"], list) else str(p["skills"]).split(",")
            parts.append(f"Skills: {', '.join(str(s) for s in skills[:4])}")
        if p.get("experience_level"):
            parts.append(f"Level: {p['experience_level']}")
        if p.get("emails"):
            parts.append(f"Email: {p['emails'][:1]}")
        if p.get("author_name"):
            parts.append(f"By: {p['author_name'][:30]}")
        snippet = p.get("post_text", "")[:80].replace("\n", " ")
        if snippet:
            parts.append(f'"{snippet}..."')

        lines.append("• " + " | ".join(parts))

    return "\n".join(lines)


def chat(user_message: str, posts: list[dict], stats: dict) -> str:
    """
    Send a message to the AI assistant with current DB context.
    Returns the assistant's response as a string.
    """
    if not config.AI_ENABLED:
        return (
            "⚠️ AI assistant is not configured. Add your EXPERIENTIAL_API_KEY to the .env file to enable it."
        )

    try:
        from openai import OpenAI
        client = OpenAI(
            api_key=config.EXPERIENTIAL_API_KEY,
            base_url=config.EXPERIENTIAL_BASE_URL,
        )

        context = _build_context(posts, stats)

        response = client.chat.completions.create(
            model=config.AI_CHAT_MODEL,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": f"DATA CONTEXT:\n{context}\n\nUSER QUESTION: {user_message}"},
            ],
            temperature=0.6,
            max_tokens=600,
        )

        answer = (response.choices[0].message.content or "").strip()
        logger.info("AI chat response generated (%d chars)", len(answer))
        return answer

    except Exception as e:
        logger.error("AI chat error: %s", e)
        return f"❌ AI assistant error: {e}"

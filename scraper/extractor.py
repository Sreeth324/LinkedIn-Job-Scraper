"""
scraper/extractor.py
Helpers for extracting structured data from LinkedIn post text:
- Contact info (email, phone)
- Hashtags
- Job title / role (heuristic regex)
- Company name (heuristic)
- Location (heuristic)
"""

import re
from typing import Optional


# ── Email ─────────────────────────────────────────────────────────────────────
_EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")

def extract_emails(text: str) -> list[str]:
    return list(set(_EMAIL_RE.findall(text)))


# ── Phone ─────────────────────────────────────────────────────────────────────
_PHONE_RE = re.compile(
    r"(?:(?:\+|00)\d{1,3}[\s\-]?)?(?:\(?\d{2,4}\)?[\s\-]?)?\d{3,4}[\s\-]?\d{3,4}(?:[\s\-]?\d{2,4})?"
)

def extract_phones(text: str) -> list[str]:
    raw = _PHONE_RE.findall(text)
    # Filter out very short noise matches
    return [p.strip() for p in raw if len(re.sub(r"\D", "", p)) >= 7]


# ── Hashtags ──────────────────────────────────────────────────────────────────
_HASHTAG_RE = re.compile(r"#\w+")

def extract_hashtags(text: str) -> list[str]:
    return _HASHTAG_RE.findall(text)


# ── Job title ─────────────────────────────────────────────────────────────────
_ROLE_KEYWORDS = [
    "engineer", "developer", "manager", "director", "analyst",
    "designer", "architect", "consultant", "lead", "specialist",
    "coordinator", "executive", "officer", "head of", "vp of",
    "product", "data scientist", "devops", "qa", "scrum master",
    "recruiter", "hr", "sales", "marketing", "operations",
]

_ROLE_PATTERN = re.compile(
    r"(?:hiring|looking for|seeking|role(?:s)?|position(?:s)?|opening(?:s)?)[:\s]+([^\n\.]{5,80})",
    re.IGNORECASE,
)

def extract_job_title(text: str) -> Optional[str]:
    """Attempt to extract the primary job title / role from post text."""
    match = _ROLE_PATTERN.search(text)
    if match:
        candidate = match.group(1).strip().rstrip(",;:")
        return candidate[:80]
    # Fallback: look for a line containing a known role keyword
    for line in text.splitlines():
        low = line.lower()
        for kw in _ROLE_KEYWORDS:
            if kw in low and len(line.strip()) < 100:
                return line.strip()[:80]
    return None


# ── Location ──────────────────────────────────────────────────────────────────
_LOCATION_RE = re.compile(
    r"(?:location|based in|remote|hybrid|onsite|office)[\s:\-]+([^\n\.]{3,60})",
    re.IGNORECASE,
)

def extract_location(text: str) -> Optional[str]:
    match = _LOCATION_RE.search(text)
    if match:
        return match.group(1).strip()[:60]
    return None


# ── Company ───────────────────────────────────────────────────────────────────
_COMPANY_RE = re.compile(
    r"(?:at|@|with|company|company:)\s+([A-Z][A-Za-z0-9\s&,\.]{1,50})",
)

def extract_company(text: str) -> Optional[str]:
    match = _COMPANY_RE.search(text)
    if match:
        return match.group(1).strip()[:50]
    return None


# ── Master extractor ──────────────────────────────────────────────────────────
def extract_all(post_text: str) -> dict:
    """Run all extractors on post text and return a dict of findings."""
    return {
        "emails": extract_emails(post_text),
        "phones": extract_phones(post_text),
        "hashtags": extract_hashtags(post_text),
        "job_title": extract_job_title(post_text),
        "location": extract_location(post_text),
        "company": extract_company(post_text),
    }

"""
data/db.py
SQLite database layer for LinkedIn posts.
Handles storage, deduplication (post_id as primary key), and retrieval.
Includes AI-enriched columns: ai_score, skills, experience_level, salary_range.
"""

import sqlite3
import json
import logging
from datetime import datetime
from typing import Optional

import config

logger = logging.getLogger(__name__)

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS posts (
    post_id TEXT PRIMARY KEY,
    source TEXT,
    author_name TEXT,
    author_headline TEXT,
    author_url TEXT,
    author_avatar TEXT,
    post_text TEXT,
    post_url TEXT,
    timestamp_text TEXT,
    reactions TEXT,
    comments TEXT,
    job_title TEXT,
    company TEXT,
    location TEXT,
    emails TEXT,
    phones TEXT,
    hashtags TEXT,
    scraped_at TEXT,
    keyword TEXT,
    date_filter TEXT,
    ai_score INTEGER DEFAULT 0,
    skills TEXT DEFAULT '',
    experience_level TEXT DEFAULT '',
    salary_range TEXT DEFAULT ''
);
"""

CREATE_RUNS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS scrape_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_at TEXT,
    keyword TEXT,
    date_filter TEXT,
    new_posts INTEGER,
    total_posts INTEGER
);
"""

# Columns added in AI update — auto-migrated if not present
_AI_COLUMNS = [
    ("ai_score", "INTEGER DEFAULT 0"),
    ("skills", "TEXT DEFAULT ''"),
    ("experience_level", "TEXT DEFAULT ''"),
    ("salary_range", "TEXT DEFAULT ''"),
]


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _migrate_db(conn: sqlite3.Connection) -> None:
    """Add new AI columns to existing databases without data loss."""
    existing = {row[1] for row in conn.execute("PRAGMA table_info(posts)").fetchall()}
    for col_name, col_def in _AI_COLUMNS:
        if col_name not in existing:
            conn.execute(f"ALTER TABLE posts ADD COLUMN {col_name} {col_def}")
            logger.info("DB migration: added column '%s'", col_name)
    conn.commit()


def init_db() -> None:
    """Create tables if they don't exist and migrate schema."""
    with get_connection() as conn:
        conn.execute(CREATE_TABLE_SQL)
        conn.execute(CREATE_RUNS_TABLE_SQL)
        _migrate_db(conn)
        conn.commit()
    logger.info("Database initialised at %s", config.DB_PATH)


def get_all_post_ids() -> set[str]:
    """Return the set of all post_ids already in the database."""
    with get_connection() as conn:
        rows = conn.execute("SELECT post_id FROM posts").fetchall()
    return {row["post_id"] for row in rows}


def insert_posts(posts: list[dict], keyword: str = "", date_filter: str = "") -> int:
    """
    Insert posts into the database, skipping duplicates.
    Returns count of newly inserted posts.
    """
    inserted = 0
    with get_connection() as conn:
        for post in posts:
            try:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO posts (
                        post_id, source, author_name, author_headline, author_url,
                        author_avatar, post_text, post_url, timestamp_text,
                        reactions, comments, job_title, company, location,
                        emails, phones, hashtags, scraped_at, keyword, date_filter,
                        ai_score, skills, experience_level, salary_range
                    ) VALUES (
                        :post_id, :source, :author_name, :author_headline, :author_url,
                        :author_avatar, :post_text, :post_url, :timestamp_text,
                        :reactions, :comments, :job_title, :company, :location,
                        :emails, :phones, :hashtags, :scraped_at, :keyword, :date_filter,
                        :ai_score, :skills, :experience_level, :salary_range
                    )
                    """,
                    {
                        **post,
                        "keyword": keyword,
                        "date_filter": date_filter,
                        "ai_score": post.get("ai_score", 0),
                        "skills": post.get("skills", ""),
                        "experience_level": post.get("experience_level", ""),
                        "salary_range": post.get("salary_range", ""),
                    },
                )
                if conn.execute("SELECT changes()").fetchone()[0] > 0:
                    inserted += 1
            except Exception as e:
                logger.warning("Insert error for %s: %s", post.get("post_id"), e)
        conn.commit()
    logger.info("Inserted %d new posts (skipped %d duplicates)", inserted, len(posts) - inserted)
    return inserted


def log_run(keyword: str, date_filter: str, new_posts: int, total_posts: int) -> None:
    """Record a scraping run in the runs table."""
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO scrape_runs (run_at, keyword, date_filter, new_posts, total_posts) VALUES (?,?,?,?,?)",
            (datetime.utcnow().isoformat(), keyword, date_filter, new_posts, total_posts),
        )
        conn.commit()


def get_posts(
    keyword: str = "",
    source: str = "",
    limit: int = 500,
    offset: int = 0,
    search: str = "",
) -> list[dict]:
    """Fetch posts with optional filters."""
    query = "SELECT * FROM posts WHERE 1=1"
    params = []
    if keyword:
        query += " AND keyword LIKE ?"
        params.append(f"%{keyword}%")
    if source:
        query += " AND source = ?"
        params.append(source)
    if search:
        query += " AND (post_text LIKE ? OR author_name LIKE ? OR job_title LIKE ? OR company LIKE ?)"
        params.extend([f"%{search}%"] * 4)
    query += " ORDER BY ai_score DESC, scraped_at DESC LIMIT ? OFFSET ?"
    params.extend([limit, offset])

    with get_connection() as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(row) for row in rows]


def get_recent_posts_for_chat(limit: int = 50) -> list[dict]:
    """Return recent posts with AI fields for the chat assistant context."""
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT author_name, job_title, company, location, skills,
                      experience_level, salary_range, emails, post_text, ai_score
               FROM posts
               ORDER BY ai_score DESC, scraped_at DESC
               LIMIT ?""",
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]


def get_stats() -> dict:
    """Return summary statistics."""
    with get_connection() as conn:
        total = conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0]
        feed_count = conn.execute("SELECT COUNT(*) FROM posts WHERE source='feed'").fetchone()[0]
        jobs_count = conn.execute("SELECT COUNT(*) FROM posts WHERE source='jobs'").fetchone()[0]
        profile_count = conn.execute("SELECT COUNT(*) FROM posts WHERE source='profile'").fetchone()[0]
        ai_enriched = conn.execute("SELECT COUNT(*) FROM posts WHERE ai_score > 0").fetchone()[0]
        last_run = conn.execute(
            "SELECT run_at, new_posts FROM scrape_runs ORDER BY id DESC LIMIT 1"
        ).fetchone()
    return {
        "total": total,
        "feed": feed_count,
        "jobs": jobs_count,
        "profiles": profile_count,
        "ai_enriched": ai_enriched,
        "last_run_at": last_run["run_at"] if last_run else None,
        "last_run_new": last_run["new_posts"] if last_run else 0,
    }


def delete_all_posts() -> int:
    """Clear all posts from the database."""
    with get_connection() as conn:
        count = conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0]
        conn.execute("DELETE FROM posts")
        conn.commit()
    return count

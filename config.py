import os
from dotenv import load_dotenv

load_dotenv()

# ── Paths ─────────────────────────────────────────────────────────────────────
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
SESSION_DIR = os.path.join(DATA_DIR, "session")
EXPORTS_DIR = os.path.join(DATA_DIR, "exports")
AUTH_DIR = os.path.join(BASE_DIR, "auth")
DB_PATH = os.path.join(DATA_DIR, "posts.db")
CRED_PATH = os.path.join(AUTH_DIR, "credentials.enc")
KEY_PATH = os.path.join(AUTH_DIR, "secret.key")

# Create directories if they don't exist
for d in [DATA_DIR, SESSION_DIR, EXPORTS_DIR, AUTH_DIR]:
    os.makedirs(d, exist_ok=True)

# ── Flask ─────────────────────────────────────────────────────────────────────
SECRET_KEY = os.environ.get("FLASK_SECRET", "linkedin-scraper-secret-2024")
DEBUG = True
HOST = "127.0.0.1"
PORT = 5000

# ── AI (Experiential Labs — OpenAI-compatible gateway) ───────────────────────
EXPERIENTIAL_API_KEY = os.environ.get("EXPERIENTIAL_API_KEY", "")
EXPERIENTIAL_BASE_URL = "https://api.experientiallabs.ai/v1"

# Models: gpt-6-astra for chat/analysis, fast model for batch extraction
AI_CHAT_MODEL = "gpt-6-astra"       # flagship for assistant & query optimization
AI_EXTRACT_MODEL = "gpt-6-astra"    # same model for extraction accuracy

AI_ENABLED = bool(EXPERIENTIAL_API_KEY)  # graceful fallback if key missing
AI_EXTRACT_BATCH_SIZE = 15               # posts per single AI extraction call
AI_HIRING_CONFIDENCE_THRESHOLD = 0.35   # drop posts below this relevance score

# ── Scraper ───────────────────────────────────────────────────────────────────
# Default hiring search terms (used to filter posts)
DEFAULT_HIRING_TERMS = [
    "we are hiring",
    "we're hiring",
    "now hiring",
    "job opening",
    "open role",
    "open position",
    "join our team",
    "looking for",
    "apply now",
    "exciting opportunity",
    "career opportunity",
    "talent acquisition",
]

# Date filter mapping to LinkedIn URL param values
# Jobs search uses f_TPR
JOBS_DATE_FILTER_MAP = {
    "24h": "r86400",
    "week": "r604800",
    "month": "r2592000",
}

# Content / Posts search uses datePosted
CONTENT_DATE_FILTER_MAP = {
    "24h": "%22past-24h%22",
    "week": "%22past-week%22",
    "month": "%22past-month%22",
}

DATE_FILTER_MAP = JOBS_DATE_FILTER_MAP  # backward compatibility

# Scraping ratio: Feed posts vs Jobs listings
FEED_RATIO = 0.70
JOBS_RATIO = 0.30

# Anti-ban defaults
DEFAULT_BATCH_SIZE = 60          # posts per run
MIN_SESSION_COOLDOWN_SECS = 300  # 5 minutes between runs
DELAY_MIN = 2.0                  # seconds
DELAY_MAX = 8.0                  # seconds
PAGE_LOAD_DELAY_MIN = 3.0
PAGE_LOAD_DELAY_MAX = 12.0

# ── Google Sheets (optional) ──────────────────────────────────────────────────
GSHEETS_CREDS_PATH = os.path.join(BASE_DIR, "google_credentials.json")
GSHEETS_SPREADSHEET_NAME = "LinkedIn Scraper Results"

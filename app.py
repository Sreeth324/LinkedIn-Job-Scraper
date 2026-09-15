"""
app.py
Flask web server for the LinkedIn Scraper Dashboard.
Routes:
  GET  /                     → Dashboard UI
  POST /api/save-credentials → Save encrypted credentials
  GET  /api/credentials      → Check if credentials exist
  DELETE /api/credentials    → Delete credentials
  POST /api/scrape           → Start scraping session
  GET  /api/progress         → SSE stream of scraping progress
  GET  /api/posts            → Fetch posts (paginated, filterable)
  GET  /api/stats            → Database statistics
  GET  /api/export/csv       → Download CSV
  GET  /api/export/excel     → Download Excel
  POST /api/export/sheets    → Push to Google Sheets
  DELETE /api/posts          → Clear all posts
  POST /api/ai/chat          → AI assistant chat
  GET  /api/ai/status        → AI availability status
"""

import asyncio
import json
import io
import logging
import os
import threading
import time
import csv
from datetime import datetime

from flask import Flask, Response, jsonify, request, send_file, render_template, stream_with_context

import config
from auth.credentials import save_credentials, load_credentials, credentials_exist, delete_credentials
from data.db import init_db, get_posts, get_stats, delete_all_posts, get_recent_posts_for_chat
from scraper import run_scraper

# ── Logging setup ─────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# ── Flask app ─────────────────────────────────────────────────────────────────
app = Flask(__name__, template_folder="templates", static_folder="static")
app.secret_key = config.SECRET_KEY

# ── Global scrape state ───────────────────────────────────────────────────────
_scrape_queue: asyncio.Queue | None = None
_scrape_thread: threading.Thread | None = None
_scrape_running = False


# ─────────────────────────────────────────────────────────────────────────────
# Helper: run async scraper in a background thread
# ─────────────────────────────────────────────────────────────────────────────
def _run_async_scraper(
    email, password, keyword, date_filter, hiring_terms, batch_size, queue,
    location_type="global", location_name="",
):
    """Run the async scraper in a dedicated event loop on a background thread."""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(
            run_scraper(
                email, password, keyword, date_filter, hiring_terms, batch_size, queue,
                location_type=location_type, location_name=location_name,
            )
        )
    except Exception as e:
        loop.run_until_complete(
            queue.put({"message": f"❌ Fatal error: {e}", "count": 0, "done": True, "error": str(e)})
        )
    finally:
        loop.close()


# ─────────────────────────────────────────────────────────────────────────────
# Routes
# ─────────────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/credentials", methods=["GET"])
def api_credentials_status():
    creds = load_credentials()
    if creds:
        return jsonify({"exists": True, "email": creds["email"]})
    return jsonify({"exists": False})


@app.route("/api/credentials", methods=["POST"])
def api_save_credentials():
    data = request.get_json()
    email = data.get("email", "").strip()
    password = data.get("password", "")
    if not email or not password:
        return jsonify({"error": "Email and password required"}), 400
    save_credentials(email, password)
    return jsonify({"success": True, "email": email})


@app.route("/api/credentials", methods=["DELETE"])
def api_delete_credentials():
    delete_credentials()
    return jsonify({"success": True})


@app.route("/api/scrape", methods=["POST"])
def api_scrape():
    global _scrape_queue, _scrape_thread, _scrape_running

    if _scrape_running:
        return jsonify({"error": "A scraping session is already running."}), 409

    data = request.get_json() or {}
    keyword = data.get("keyword", "").strip()
    date_filter = data.get("date_filter", "week")
    location_type = data.get("location_type", "global")
    location_name = data.get("location_name", "").strip()
    hiring_terms = data.get("hiring_terms", config.DEFAULT_HIRING_TERMS)
    batch_size = int(data.get("batch_size", config.DEFAULT_BATCH_SIZE))
    batch_size = max(5, min(200, batch_size))  # clamp

    # Load credentials
    creds = load_credentials()
    if not creds:
        return jsonify({"error": "No credentials saved. Please enter your LinkedIn login first."}), 401

    # Create async queue (thread-safe via a sync wrapper)
    class SyncQueue:
        """Bridge between async queue and sync SSE stream."""
        def __init__(self):
            self._items = []
            self._lock = threading.Lock()

        def put_sync(self, item):
            with self._lock:
                self._items.append(item)

        def get_all(self):
            with self._lock:
                items = list(self._items)
                self._items.clear()
            return items

    sync_q = SyncQueue()

    class AsyncQueueWrapper(asyncio.Queue):
        def __init__(self, sync_q):
            super().__init__()
            self._sync_q = sync_q

        async def put(self, item):
            self._sync_q.put_sync(item)

    async_queue = AsyncQueueWrapper(sync_q)

    _scrape_running = True
    app.config["_sync_q"] = sync_q

    def run_in_thread():
        global _scrape_running
        try:
            _run_async_scraper(
                creds["email"], creds["password"],
                keyword, date_filter, hiring_terms,
                batch_size, async_queue,
                location_type=location_type,
                location_name=location_name,
            )
        finally:
            _scrape_running = False

    _scrape_thread = threading.Thread(target=run_in_thread, daemon=True)
    _scrape_thread.start()

    return jsonify({"started": True})


@app.route("/api/progress")
def api_progress():
    """SSE endpoint — streams scraping progress events to the frontend."""
    def event_stream():
        sync_q = app.config.get("_sync_q")
        sent_done = False
        timeout = 600  # 10 min max
        start = time.time()

        while not sent_done and (time.time() - start) < timeout:
            if sync_q:
                items = sync_q.get_all()
                for item in items:
                    data = json.dumps(item)
                    yield f"data: {data}\n\n"
                    if item.get("done"):
                        sent_done = True
                        break
            time.sleep(0.5)

        if not sent_done:
            yield f"data: {json.dumps({'message': 'Stream timeout', 'done': True, 'error': 'TIMEOUT'})}\n\n"

    return Response(
        stream_with_context(event_stream()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.route("/api/posts", methods=["GET"])
def api_posts():
    keyword = request.args.get("keyword", "")
    source = request.args.get("source", "")
    search = request.args.get("search", "")
    limit = int(request.args.get("limit", 100))
    offset = int(request.args.get("offset", 0))
    posts = get_posts(keyword=keyword, source=source, limit=limit, offset=offset, search=search)
    return jsonify({"posts": posts, "count": len(posts)})


@app.route("/api/stats", methods=["GET"])
def api_stats():
    return jsonify(get_stats())


@app.route("/api/posts", methods=["DELETE"])
def api_delete_posts():
    count = delete_all_posts()
    return jsonify({"deleted": count})


# ── Exports ───────────────────────────────────────────────────────────────────

@app.route("/api/export/csv")
def api_export_csv():
    posts = get_posts(limit=10000)
    if not posts:
        return jsonify({"error": "No posts to export"}), 404

    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=posts[0].keys())
    writer.writeheader()
    writer.writerows(posts)
    output.seek(0)

    filename = f"linkedin_posts_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@app.route("/api/export/excel")
def api_export_excel():
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment
        from openpyxl.utils import get_column_letter
    except ImportError:
        return jsonify({"error": "openpyxl not installed"}), 500

    posts = get_posts(limit=10000)
    if not posts:
        return jsonify({"error": "No posts to export"}), 404

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "LinkedIn Posts"

    headers = list(posts[0].keys())
    header_fill = PatternFill(start_color="1A1A2E", end_color="1A1A2E", fill_type="solid")
    header_font = Font(color="E94560", bold=True)

    for col, header in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=header.replace("_", " ").title())
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")
        ws.column_dimensions[get_column_letter(col)].width = max(15, len(header) + 5)

    for row, post in enumerate(posts, 2):
        for col, key in enumerate(headers, 1):
            ws.cell(row=row, column=col, value=str(post.get(key, "") or ""))

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)

    filename = f"linkedin_posts_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    return send_file(
        output,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=filename,
    )


@app.route("/api/export/sheets", methods=["POST"])
def api_export_sheets():
    """Push data to Google Sheets (requires google_credentials.json in project root)."""
    try:
        import gspread
        from google.oauth2.service_account import Credentials
    except ImportError:
        return jsonify({"error": "gspread not installed"}), 500

    if not os.path.exists(config.GSHEETS_CREDS_PATH):
        return jsonify({
            "error": "Google credentials file not found. Place google_credentials.json in the project root."
        }), 400

    posts = get_posts(limit=10000)
    if not posts:
        return jsonify({"error": "No posts to export"}), 404

    try:
        scopes = ["https://spreadsheets.google.com/feeds", "https://www.googleapis.com/auth/drive"]
        creds = Credentials.from_service_account_file(config.GSHEETS_CREDS_PATH, scopes=scopes)
        gc = gspread.authorize(creds)

        try:
            sh = gc.open(config.GSHEETS_SPREADSHEET_NAME)
            ws = sh.sheet1
            ws.clear()
        except gspread.SpreadsheetNotFound:
            sh = gc.create(config.GSHEETS_SPREADSHEET_NAME)
            ws = sh.sheet1

        headers = list(posts[0].keys())
        rows = [headers] + [[str(p.get(h, "") or "") for h in headers] for p in posts]
        ws.update(rows)

        return jsonify({"success": True, "url": sh.url, "rows": len(posts)})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── AI Endpoints ──────────────────────────────────────────────────────────────

@app.route("/api/ai/status", methods=["GET"])
def api_ai_status():
    """Return AI availability and model info."""
    return jsonify({
        "enabled": config.AI_ENABLED,
        "model": config.AI_CHAT_MODEL if config.AI_ENABLED else None,
        "extract_model": config.AI_EXTRACT_MODEL if config.AI_ENABLED else None,
    })


@app.route("/api/ai/chat", methods=["POST"])
def api_ai_chat():
    """AI chat assistant — answers questions about scraped data."""
    data = request.get_json() or {}
    user_message = data.get("message", "").strip()
    if not user_message:
        return jsonify({"error": "message is required"}), 400

    try:
        from ai.chat import chat
        posts = get_recent_posts_for_chat(limit=50)
        stats = get_stats()
        answer = chat(user_message, posts, stats)
        return jsonify({"reply": answer, "ai_enabled": config.AI_ENABLED})
    except Exception as e:
        logger.error("AI chat endpoint error: %s", e)
        return jsonify({"error": str(e)}), 500


# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    init_db()
    logger.info("LinkedIn Scraper Dashboard starting at http://%s:%s", config.HOST, config.PORT)
    app.run(host=config.HOST, port=config.PORT, debug=config.DEBUG, threaded=True)

/* ═══════════════════════════════════════════════════════════════════════════
   LinkedIn Scraper Dashboard — Frontend Application Logic
   ═══════════════════════════════════════════════════════════════════════════ */

// ── State ────────────────────────────────────────────────────────────────────
const state = {
    posts: [],
    offset: 0,
    limit: 50,
    isLoading: false,
    isScraping: false,
    searchTimeout: null,
    hiringTerms: [
        "we are hiring", "we're hiring", "now hiring", "job opening",
        "open role", "open position", "join our team", "looking for",
        "apply now", "exciting opportunity", "career opportunity",
        "talent acquisition"
    ],
};

// ── DOM Refs ──────────────────────────────────────────────────────────────────
const $ = id => document.getElementById(id);
const els = {
    credForm:        $("cred-form"),
    credSaved:       $("cred-saved"),
    credStatus:      $("cred-status"),
    credEmail:       $("cred-email-display"),
    liEmail:         $("li-email"),
    liPassword:      $("li-password"),
    saveCreds:       $("btn-save-creds"),
    changeCreds:     $("btn-change-creds"),
    keyword:         $("filter-keyword"),
    batchSize:       $("batch-size"),
    batchDisplay:    $("batch-display"),
    dateFilter:      $("date-filter"),
    locationFilter:  $("location-filter"),
    indiaOptions:    $("india-options-container"),
    locationName:    $("filter-location-name"),
    cityChips:       $("city-chips"),
    hiringList:      $("hiring-terms-list"),
    newTermInput:    $("new-term-input"),
    addTerm:         $("btn-add-term"),
    btnScrape:       $("btn-scrape"),
    runningBadge:    $("running-badge"),
    progressArea:    $("progress-area"),
    progressStatus:  $("progress-status"),
    progressCount:   $("progress-count"),
    progressBar:     $("progress-bar"),
    progressLog:     $("progress-log"),
    cardsGrid:       $("cards-grid"),
    emptyState:      $("empty-state"),
    cardsCount:      $("cards-count"),
    loadMore:        $("btn-load-more"),
    searchPosts:     $("search-posts"),
    sourceFilter:    $("source-filter"),
    exportCsv:       $("btn-export-csv"),
    exportExcel:     $("btn-export-excel"),
    exportSheets:    $("btn-export-sheets"),
    clearDb:         $("btn-clear-db"),
    modalOverlay:    $("modal-overlay"),
    postModal:       $("post-modal"),
    modalClose:      $("modal-close"),
    modalBody:       $("modal-body"),
    statTotal:       $("stat-total"),
    statNew:         $("stat-new"),
    statFeed:        $("stat-feed"),
    statJobs:        $("stat-jobs"),
    statLast:        $("stat-last"),
    toastContainer:  $("toast-container"),
};

// ── Toast ─────────────────────────────────────────────────────────────────────
function showToast(msg, type = "info", duration = 3500) {
    const t = document.createElement("div");
    t.className = `toast toast-${type}`;
    t.textContent = msg;
    els.toastContainer.appendChild(t);
    setTimeout(() => {
        t.style.opacity = "0";
        t.style.transform = "translateX(20px)";
        t.style.transition = "all 0.3s";
        setTimeout(() => t.remove(), 300);
    }, duration);
}

// ── Credentials ───────────────────────────────────────────────────────────────
async function loadCredStatus() {
    const res = await fetch("/api/credentials");
    const data = await res.json();
    if (data.exists) {
        els.credForm.classList.add("hidden");
        els.credSaved.classList.remove("hidden");
        els.credEmail.textContent = data.email;
        els.credStatus.textContent = "✅ Credentials saved locally";
    } else {
        els.credForm.classList.remove("hidden");
        els.credSaved.classList.add("hidden");
        els.credStatus.textContent = "Enter your LinkedIn credentials";
    }
}

els.saveCreds.addEventListener("click", async () => {
    const email = els.liEmail.value.trim();
    const pass = els.liPassword.value;
    if (!email || !pass) { showToast("Enter both email and password", "error"); return; }
    els.saveCreds.disabled = true;
    els.saveCreds.textContent = "Saving…";
    try {
        const res = await fetch("/api/credentials", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ email, password: pass }),
        });
        const data = await res.json();
        if (data.success) {
            showToast("Credentials saved securely 🔐", "success");
            await loadCredStatus();
            els.liPassword.value = "";
        } else {
            showToast(data.error || "Save failed", "error");
        }
    } finally {
        els.saveCreds.disabled = false;
        els.saveCreds.textContent = "Save Securely";
    }
});

els.changeCreds.addEventListener("click", () => {
    els.credSaved.classList.add("hidden");
    els.credForm.classList.remove("hidden");
    els.liEmail.focus();
});

// ── Date Filter Radio ─────────────────────────────────────────────────────────
if (els.dateFilter) {
    els.dateFilter.querySelectorAll(".radio-btn").forEach(btn => {
        btn.addEventListener("click", () => {
            els.dateFilter.querySelectorAll(".radio-btn").forEach(b => b.classList.remove("active"));
            btn.classList.add("active");
            btn.querySelector("input").checked = true;
        });
    });
}
function getDateFilter() {
    const active = els.dateFilter ? els.dateFilter.querySelector(".radio-btn.active") : null;
    return active ? active.dataset.value : "week";
}

// ── Location Filter Radio ─────────────────────────────────────────────────────
if (els.locationFilter) {
    els.locationFilter.querySelectorAll(".radio-btn").forEach(btn => {
        btn.addEventListener("click", () => {
            els.locationFilter.querySelectorAll(".radio-btn").forEach(b => b.classList.remove("active"));
            btn.classList.add("active");
            btn.querySelector("input").checked = true;

            const val = btn.dataset.value;
            if (val === "india") {
                if (els.indiaOptions) els.indiaOptions.classList.remove("hidden");
                if (els.locationName) els.locationName.focus();
            } else {
                if (els.indiaOptions) els.indiaOptions.classList.add("hidden");
            }
        });
    });
}

function getLocationFilter() {
    const active = els.locationFilter ? els.locationFilter.querySelector(".radio-btn.active") : null;
    const type = active ? active.dataset.value : "global";
    const name = (els.locationName ? els.locationName.value : "").trim();
    return { type, name };
}

// Quick city chips
if (els.cityChips) {
    els.cityChips.querySelectorAll(".city-chip").forEach(chip => {
        chip.addEventListener("click", () => {
            const city = chip.dataset.city;
            if (els.locationName.value.trim() === city) {
                els.locationName.value = "";
                chip.classList.remove("active");
            } else {
                els.locationName.value = city;
                els.cityChips.querySelectorAll(".city-chip").forEach(c => c.classList.remove("active"));
                chip.classList.add("active");
            }
        });
    });
}

// ── Batch Slider ──────────────────────────────────────────────────────────────
if (els.batchSize) {
    els.batchSize.addEventListener("input", () => {
        if (els.batchDisplay) els.batchDisplay.textContent = els.batchSize.value;
    });
}

// ── Hiring Terms ──────────────────────────────────────────────────────────────
function renderHiringTerms() {
    if (!els.hiringList) return;
    els.hiringList.innerHTML = "";
    state.hiringTerms.forEach(term => {
        const tag = document.createElement("span");
        tag.className = "tag";
        tag.innerHTML = `${escHtml(term)}<span class="tag-remove" data-term="${escHtml(term)}">✕</span>`;
        els.hiringList.appendChild(tag);
    });
    els.hiringList.querySelectorAll(".tag-remove").forEach(btn => {
        btn.addEventListener("click", e => {
            e.stopPropagation();
            state.hiringTerms = state.hiringTerms.filter(t => t !== btn.dataset.term);
            renderHiringTerms();
        });
    });
}

if (els.addTerm) {
    els.addTerm.addEventListener("click", () => {
        const val = els.newTermInput.value.trim().toLowerCase();
        if (!val || state.hiringTerms.includes(val)) { els.newTermInput.focus(); return; }
        state.hiringTerms.push(val);
        renderHiringTerms();
        els.newTermInput.value = "";
    });
}
if (els.newTermInput) {
    els.newTermInput.addEventListener("keydown", e => {
        if (e.key === "Enter") els.addTerm.click();
    });
}

// ── Stats ─────────────────────────────────────────────────────────────────────
async function refreshStats(newCount = null) {
    const res = await fetch("/api/stats");
    const s = await res.json();
    if (els.statTotal) els.statTotal.textContent = s.total ?? "0";
    if (els.statFeed)  els.statFeed.textContent  = s.feed ?? "0";
    if (els.statJobs)  els.statJobs.textContent  = s.jobs ?? "0";
    if (newCount !== null) {
        if (els.statNew) els.statNew.textContent = newCount;
    } else {
        if (els.statNew) els.statNew.textContent = s.last_run_new ?? "0";
    }
    if (s.last_run_at && els.statLast) {
        const d = new Date(s.last_run_at + "Z");
        els.statLast.textContent = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    }
}

// ── Posts / Cards ─────────────────────────────────────────────────────────────
function escHtml(str) {
    return String(str ?? "").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
}

function initials(name) {
    return (name || "?").split(" ").slice(0, 2).map(w => w[0] || "").join("").toUpperCase();
}

function renderCard(post) {
    const card = document.createElement("div");
    card.className = "post-card";
    card.dataset.id = post.post_id;

    let validPostUrl = post.post_url;
    if (!validPostUrl || !validPostUrl.startsWith("http")) {
        const queryTerm = post.job_title || post.company || (els.keyword ? els.keyword.value.trim() : "") || "hiring";
        if (post.source === "jobs") {
            validPostUrl = `https://www.linkedin.com/jobs/search/?keywords=${encodeURIComponent(queryTerm)}`;
        } else {
            validPostUrl = `https://www.linkedin.com/search/results/content/?keywords=${encodeURIComponent(queryTerm)}`;
        }
    }

    const sourceClass = post.source === "jobs" ? "badge-jobs" : "badge-feed";
    const sourceLabel = post.source === "jobs" ? "💼 Jobs" : "📰 User Post";

    const avatarContent = post.author_avatar
        ? `<img src="${escHtml(post.author_avatar)}" alt="${escHtml(post.author_name)}" onerror="this.parentElement.textContent='${initials(post.author_name)}'" />`
        : initials(post.author_name);

    const hashtags = (post.hashtags || "").split(",").filter(Boolean).slice(0, 5)
        .map(h => `<span class="card-tag">${escHtml(h.trim())}</span>`).join("");

    const metaItems = [
        post.company ? `<span class="card-meta-item">🏢 ${escHtml(post.company)}</span>` : "",
        post.location ? `<span class="card-meta-item">📍 ${escHtml(post.location)}</span>` : "",
        post.timestamp_text ? `<span class="card-meta-item">🕒 ${escHtml(post.timestamp_text)}</span>` : "",
    ].filter(Boolean).join("");

    const jobTitle = post.job_title
        ? `<div style="font-size:0.75rem;color:var(--gold);font-weight:600;margin-bottom:4px">🎯 ${escHtml(post.job_title)}</div>` : "";

    card.innerHTML = `
        <div class="card-source-badge ${sourceClass}">${sourceLabel}</div>
        <div class="card-author">
            <div class="card-avatar">${avatarContent}</div>
            <div class="card-author-info">
                <div class="card-author-name">${escHtml(post.author_name)}</div>
                <div class="card-author-headline">${escHtml(post.author_headline || "")}</div>
            </div>
        </div>
        ${jobTitle}
        ${metaItems ? `<div class="card-meta">${metaItems}</div>` : ""}
        <div class="card-text">${escHtml(post.post_text)}</div>
        ${hashtags ? `<div class="card-tags">${hashtags}</div>` : ""}
        <div class="card-footer">
            <div class="card-reactions">
                ${post.reactions ? `<span>👍 ${escHtml(post.reactions)}</span>` : ""}
                ${post.comments  ? `<span>💬 ${escHtml(post.comments)}</span>` : ""}
            </div>
            <div class="card-actions">
                <a href="${escHtml(validPostUrl)}" target="_blank" rel="noopener"
                   class="card-link-btn" onclick="event.stopPropagation()">
                    View ↗
                </a>
            </div>
        </div>
    `;

    card.addEventListener("click", () => openModal({ ...post, post_url: validPostUrl }));
    return card;
}

function renderCards(posts, append = false) {
    if (!append) {
        els.cardsGrid.innerHTML = "";
        state.posts = [];
    }

    if (posts.length === 0 && !append) {
        els.cardsGrid.appendChild(els.emptyState);
        els.emptyState.classList.remove("hidden");
        els.cardsCount.textContent = "0 results";
        return;
    }

    els.emptyState.classList.add("hidden");
    posts.forEach((p, i) => {
        const card = renderCard(p);
        card.style.animationDelay = `${Math.min(i, 20) * 30}ms`;
        els.cardsGrid.appendChild(card);
    });
    state.posts = append ? [...state.posts, ...posts] : posts;
    els.cardsCount.textContent = `${state.posts.length} result${state.posts.length !== 1 ? "s" : ""}`;
}

async function fetchAndRenderPosts(append = false) {
    if (state.isLoading) return;
    state.isLoading = true;
    if (els.loadMore) els.loadMore.disabled = true;

    const keyword = els.keyword ? els.keyword.value.trim() : "";
    const search  = els.searchPosts ? els.searchPosts.value.trim() : "";
    const source  = els.sourceFilter ? els.sourceFilter.value : "";
    const offset  = append ? state.offset : 0;

    const params = new URLSearchParams({ keyword, search, source, limit: state.limit, offset });
    const res = await fetch(`/api/posts?${params}`);
    const data = await res.json();

    renderCards(data.posts, append);
    state.offset = offset + data.posts.length;
    if (els.loadMore) els.loadMore.disabled = data.posts.length < state.limit;
    state.isLoading = false;
}

if (els.loadMore) {
    els.loadMore.addEventListener("click", () => {
        fetchAndRenderPosts(true);
    });
}

if (els.searchPosts) {
    els.searchPosts.addEventListener("input", () => {
        clearTimeout(state.searchTimeout);
        state.searchTimeout = setTimeout(() => {
            state.offset = 0;
            fetchAndRenderPosts(false);
        }, 350);
    });
}

if (els.sourceFilter) {
    els.sourceFilter.addEventListener("change", () => {
        state.offset = 0;
        fetchAndRenderPosts(false);
    });
}

// ── Modal ─────────────────────────────────────────────────────────────────────
function openModal(post) {
    const avatarContent = post.author_avatar
        ? `<img src="${escHtml(post.author_avatar)}" alt="${escHtml(post.author_name)}" onerror="this.parentElement.textContent='${initials(post.author_name)}'" />`
        : initials(post.author_name);

    const details = [
        ["Source",     post.source === "jobs" ? "Job Board" : "User Feed Post"],
        ["Job Title",  post.job_title],
        ["Company",    post.company],
        ["Location",   post.location],
        ["Posted",     post.timestamp_text],
        ["Reactions",  post.reactions],
        ["Comments",   post.comments],
        ["Emails",     post.emails],
        ["Phones",     post.phones],
        ["Scraped",    post.scraped_at ? new Date(post.scraped_at + "Z").toLocaleString() : ""],
    ].filter(([, v]) => v).map(([label, value]) => `
        <div class="modal-detail-item">
            <span class="modal-detail-label">${escHtml(label)}</span>
            <span class="modal-detail-value">${escHtml(String(value))}</span>
        </div>
    `).join("");

    const hashtags = (post.hashtags || "").split(",").filter(Boolean)
        .map(h => `<span class="card-tag">${escHtml(h.trim())}</span>`).join("");

    els.modalBody.innerHTML = `
        <div class="modal-author">
            <div class="modal-avatar">${avatarContent}</div>
            <div>
                <div class="modal-author-name">${escHtml(post.author_name)}</div>
                <div class="modal-author-headline">${escHtml(post.author_headline || "")}</div>
            </div>
        </div>
        <div class="modal-text">${escHtml(post.post_text)}</div>
        ${details ? `<div class="modal-details-grid">${details}</div>` : ""}
        ${hashtags ? `<div class="card-tags" style="margin-bottom:16px">${hashtags}</div>` : ""}
        <div class="modal-actions">
            ${post.author_url ? `<a href="${escHtml(post.author_url)}" target="_blank" rel="noopener" class="btn btn-ghost btn-sm">👤 View Profile</a>` : ""}
            <a href="${escHtml(post.post_url)}" target="_blank" rel="noopener" class="btn btn-primary btn-sm">🔗 View on LinkedIn</a>
        </div>
    `;
    els.modalOverlay.classList.remove("hidden");
    document.body.style.overflow = "hidden";
}

if (els.modalClose) els.modalClose.addEventListener("click", closeModal);
if (els.modalOverlay) els.modalOverlay.addEventListener("click", e => { if (e.target === els.modalOverlay) closeModal(); });
document.addEventListener("keydown", e => { if (e.key === "Escape") closeModal(); });
function closeModal() {
    if (els.modalOverlay) els.modalOverlay.classList.add("hidden");
    document.body.style.overflow = "";
}

// ── Scraping ──────────────────────────────────────────────────────────────────
let eventSource = null;

if (els.btnScrape) els.btnScrape.addEventListener("click", startScrape);

async function startScrape() {
    if (state.isScraping) { showToast("Already scraping. Please wait.", "info"); return; }

    const keyword = els.keyword ? els.keyword.value.trim() : "";
    const dateFilter = getDateFilter();
    const loc = getLocationFilter();
    const batchSize = parseInt(els.batchSize ? els.batchSize.value : "40");

    // UI: show progress
    els.progressArea.classList.remove("hidden");
    els.progressLog.innerHTML = "";
    els.progressBar.style.width = "5%";
    els.progressStatus.textContent = "Starting…";
    els.progressCount.textContent = "0 posts";
    els.runningBadge.classList.remove("hidden");
    els.btnScrape.disabled = true;
    els.btnScrape.classList.add("loading");
    state.isScraping = true;

    // Start scrape
    const res = await fetch("/api/scrape", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
            keyword,
            date_filter: dateFilter,
            location_type: loc.type,
            location_name: loc.name,
            hiring_terms: state.hiringTerms,
            batch_size: batchSize,
        }),
    });

    const data = await res.json();
    if (!res.ok || data.error) {
        showToast(data.error || "Failed to start scraping", "error");
        resetScrapeUI();
        return;
    }

    // Connect SSE
    if (eventSource) eventSource.close();
    eventSource = new EventSource("/api/progress");

    let totalCollected = 0;

    eventSource.onmessage = e => {
        const msg = JSON.parse(e.data);
        addLogLine(msg.message);

        if (msg.count > totalCollected) {
            totalCollected = msg.count;
            els.progressCount.textContent = `${totalCollected} posts`;
            const pct = Math.min(95, 5 + (totalCollected / batchSize) * 90);
            els.progressBar.style.width = `${pct}%`;
        }
        els.progressStatus.textContent = msg.message.substring(0, 60);

        if (msg.done) {
            eventSource.close();
            eventSource = null;
            els.progressBar.style.width = "100%";

            if (msg.error) {
                if (msg.error.startsWith("COOLDOWN:")) {
                    const secs = msg.error.split(":")[1];
                    addLogLine(`⏳ Cool-down active: ${secs}s remaining before next run`);
                    showToast(`⏳ Cool-down: wait ${secs}s`, "info", 6000);
                } else if (msg.error === "LOGIN_FAILED") {
                    els.progressArea.style.borderColor = "var(--accent)";
                    els.progressStatus.style.color = "var(--accent)";
                    showToast("❌ Login failed — see details in the progress log above", "error", 8000);
                } else {
                    addLogLine(`❌ Error: ${msg.error}`);
                    showToast(`Error: ${msg.error}`, "error", 6000);
                }
            } else {
                els.progressArea.style.borderColor = "";
                els.progressStatus.style.color = "";
                showToast(msg.message, "success", 5000);
                const newCount = msg.stats ? msg.stats.last_run_new : totalCollected;
                refreshStats(newCount);
                state.offset = 0;
                fetchAndRenderPosts(false);
            }
            resetScrapeUI();
        }
    };

    eventSource.onerror = () => {
        if (eventSource) { eventSource.close(); eventSource = null; }
        showToast("Connection to server lost", "error");
        resetScrapeUI();
    };
}

function addLogLine(message) {
    const line = document.createElement("div");
    line.className = "log-line";
    line.textContent = message;
    els.progressLog.appendChild(line);
    els.progressLog.scrollTop = els.progressLog.scrollHeight;
    while (els.progressLog.children.length > 30) {
        els.progressLog.removeChild(els.progressLog.firstChild);
    }
}

function resetScrapeUI() {
    state.isScraping = false;
    els.btnScrape.disabled = false;
    els.btnScrape.classList.remove("loading");
    els.runningBadge.classList.add("hidden");
    const delay = els.progressArea.style.borderColor ? 15000 : 5000;
    setTimeout(() => {
        if (!state.isScraping) {
            els.progressArea.classList.add("hidden");
            els.progressArea.style.borderColor = "";
            els.progressStatus.style.color = "";
        }
    }, delay);
}

// ── Exports ───────────────────────────────────────────────────────────────────
if (els.exportCsv) {
    els.exportCsv.addEventListener("click", () => {
        window.location.href = "/api/export/csv";
    });
}

if (els.exportExcel) {
    els.exportExcel.addEventListener("click", () => {
        window.location.href = "/api/export/excel";
    });
}

if (els.exportSheets) {
    els.exportSheets.addEventListener("click", async () => {
        els.exportSheets.disabled = true;
        els.exportSheets.textContent = "Pushing…";
        try {
            const res = await fetch("/api/export/sheets", { method: "POST" });
            const data = await res.json();
            if (data.success) {
                showToast(`📊 Pushed ${data.rows} rows to Google Sheets!`, "success");
                if (data.url) window.open(data.url, "_blank");
            } else {
                showToast(data.error || "Google Sheets export failed", "error", 6000);
            }
        } finally {
            els.exportSheets.disabled = false;
            els.exportSheets.textContent = "📊 Sheets";
        }
    });
}

// ── Clear DB ──────────────────────────────────────────────────────────────────
if (els.clearDb) {
    els.clearDb.addEventListener("click", async () => {
        if (!confirm("⚠️ This will delete ALL scraped posts from the database. Are you sure?")) return;
        const res = await fetch("/api/posts", { method: "DELETE" });
        const data = await res.json();
        showToast(`🗑 Cleared ${data.deleted} posts from database`, "info");
        renderCards([]);
        refreshStats(0);
    });
}

// ── Init ──────────────────────────────────────────────────────────────────────
async function init() {
    await loadCredStatus();
    renderHiringTerms();
    await refreshStats();
    await fetchAndRenderPosts(false);
    await initAI();
}

init();

// ── AI Chat Widget ────────────────────────────────────────────────────────────
let aiEnabled = false;

async function initAI() {
    try {
        const res = await fetch("/api/ai/status");
        const data = await res.json();
        aiEnabled = data.enabled;
        const dot = document.getElementById("ai-status-dot");
        const badge = document.getElementById("ai-model-badge");
        if (dot) dot.style.background = aiEnabled ? "#22c55e" : "#ef4444";
        if (badge && data.model) badge.textContent = data.model;
    } catch (e) {
        console.warn("AI status check failed:", e);
    }
}

const aiChatToggle = document.getElementById("ai-chat-toggle");
const aiChatPanel  = document.getElementById("ai-chat-panel");
const aiChatClose  = document.getElementById("ai-chat-close");
const aiChatInput  = document.getElementById("ai-chat-input");
const aiChatSend   = document.getElementById("ai-chat-send");
const aiChatMessages = document.getElementById("ai-chat-messages");

if (aiChatToggle) {
    aiChatToggle.addEventListener("click", () => {
        aiChatPanel.classList.toggle("hidden");
        if (!aiChatPanel.classList.contains("hidden")) {
            aiChatInput.focus();
        }
    });
}
if (aiChatClose) {
    aiChatClose.addEventListener("click", () => aiChatPanel.classList.add("hidden"));
}

function appendChatMessage(text, role = "user") {
    const div = document.createElement("div");
    div.className = `ai-chat-msg ${role === "user" ? "user-msg" : "ai-msg"}`;
    div.innerHTML = role === "ai" ? text.replace(/\n/g, "<br>") : escHtml(text);
    aiChatMessages.appendChild(div);
    aiChatMessages.scrollTop = aiChatMessages.scrollHeight;
}

function appendChatThinking() {
    const div = document.createElement("div");
    div.className = "ai-chat-msg ai-msg ai-thinking";
    div.id = "ai-thinking-indicator";
    div.innerHTML = '<span class="thinking-dots"><span>.</span><span>.</span><span>.</span></span>';
    aiChatMessages.appendChild(div);
    aiChatMessages.scrollTop = aiChatMessages.scrollHeight;
    return div;
}

async function sendAIMessage() {
    const msg = aiChatInput ? aiChatInput.value.trim() : "";
    if (!msg) return;
    aiChatInput.value = "";
    appendChatMessage(msg, "user");
    const thinking = appendChatThinking();
    if (aiChatSend) aiChatSend.disabled = true;

    try {
        const res = await fetch("/api/ai/chat", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ message: msg }),
        });
        const data = await res.json();
        thinking.remove();
        if (data.reply) {
            appendChatMessage(data.reply, "ai");
        } else {
            appendChatMessage("❌ " + (data.error || "AI error"), "ai");
        }
    } catch (e) {
        thinking.remove();
        appendChatMessage("❌ Network error: " + e.message, "ai");
    } finally {
        if (aiChatSend) aiChatSend.disabled = false;
        aiChatInput.focus();
    }
}

if (aiChatSend) aiChatSend.addEventListener("click", sendAIMessage);
if (aiChatInput) {
    aiChatInput.addEventListener("keydown", e => {
        if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendAIMessage(); }
    });
}

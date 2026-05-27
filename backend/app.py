from flask import Flask, request, render_template, Response
from flask_cors import CORS
import os, json, re, threading, time, concurrent.futures
from datetime import datetime, timezone, timedelta
from dotenv import load_dotenv, set_key
import requests
try:
    import redis as redis_lib
    REDIS_AVAILABLE = True
except ImportError:
    REDIS_AVAILABLE = False

load_dotenv()

app = Flask(
    __name__,
    template_folder="../frontend/templates",
    static_folder="../frontend/static"
)
CORS(app)

def utf8_json(data, status=200):
    """Return a UTF-8 encoded JSON response — handles em dashes and special chars."""
    return Response(
        json.dumps(data, ensure_ascii=False),
        status=status,
        mimetype='application/json; charset=utf-8'
    )

# Keep jsonify for simple cases, use utf8_json where account names appear
from flask import jsonify

# ── Proxy path fix ────────────────────────────────────────────────────────────
# When deployed behind the PS Portal proxy at /proxy/5000/,
# Flask needs to know the URL prefix to serve static files correctly.
# Set PROXY_PREFIX env var to "/proxy/5000" when running on lab, leave empty locally.
proxy_prefix = os.getenv("PROXY_PREFIX", "")
if proxy_prefix:
    from werkzeug.middleware.dispatcher import DispatcherMiddleware
    from werkzeug.wrappers import Response
    app.config["APPLICATION_ROOT"] = proxy_prefix
    app.config["PREFERRED_URL_SCHEME"] = "https"
    # Patch static URL generation
    app.jinja_env.globals["static_prefix"] = proxy_prefix
else:
    app.jinja_env.globals["static_prefix"] = ""

# ── Config ────────────────────────────────────────────────────────────────────
GLEAN_BASE_URL   = os.getenv("GLEAN_BASE_URL", "https://redis-be.glean.com")
GLEAN_SEARCH_URL = f"{GLEAN_BASE_URL}/rest/api/v1/search"
GLEAN_CHAT_URL   = f"{GLEAN_BASE_URL}/rest/api/v1/chat"
ENV_PATH         = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env")

# ── Redis Cache ───────────────────────────────────────────────────────────────
REDIS_URL       = os.getenv("REDIS_URL", "")
CACHE_TTL       = int(os.getenv("REDIS_CACHE_TTL", 86400))  # 24 hours default
_redis_client   = None

def get_redis():
    global _redis_client
    if not REDIS_AVAILABLE or not REDIS_URL:
        return None
    if _redis_client is None:
        try:
            _redis_client = redis_lib.from_url(
                REDIS_URL,
                decode_responses=True,
                socket_connect_timeout=3,
                socket_timeout=3,
            )
            _redis_client.ping()
            print("[TicketLens] ✅ Redis cache connected")
        except Exception as e:
            print(f"[TicketLens] ⚠️  Redis unavailable: {e} — running without cache")
            _redis_client = None
    return _redis_client

def cache_key(account: str, cadence: str = "", date_from: str = "", date_to: str = "") -> str:
    """Cache key is per account only — all TAMs share the same cached report."""
    safe = account.lower().strip().replace(" ", "_").replace("/", "_")
    return f"ticketlens:report:{safe}"

def cache_get(key: str):
    r = get_redis()
    if not r: return None
    try:
        raw = r.get(key)
        if raw:
            data = json.loads(raw)
            cached_at = data.get("_cached_at", 0)
            age_secs  = int(time.time()) - cached_at
            age_mins  = round(age_secs / 60)
            print(f"[TicketLens] Cache HIT: {key} (age: {age_mins}m)")
            return data, age_secs
        return None
    except Exception as e:
        print(f"[TicketLens] Cache GET error: {e}")
        return None

def cache_set(key: str, data: dict):
    r = get_redis()
    if not r: return
    try:
        data["_cached_at"] = int(time.time())
        r.setex(key, CACHE_TTL, json.dumps(data))
        print(f"[TicketLens] Cache SET: {key} (TTL: {CACHE_TTL//3600}h)")
    except Exception as e:
        print(f"[TicketLens] Cache SET error: {e}")

def cache_delete(key: str):
    """Delete a specific cache key."""
    r = get_redis()
    if not r: return 0
    try:
        deleted = r.delete(key)
        print(f"[TicketLens] Cache DEL: {key} (deleted: {deleted})")
        return deleted
    except Exception as e:
        print(f"[TicketLens] Cache DEL error: {e}")
        return 0

# ── Token management ──────────────────────────────────────────────────────────
_token_lock = threading.Lock()

def _load_token_state():
    load_dotenv(override=True)
    return {
        "access_token":   os.getenv("GLEAN_API_TOKEN",      ""),
        "refresh_token":  os.getenv("GLEAN_REFRESH_TOKEN",  ""),
        "client_id":      os.getenv("GLEAN_CLIENT_ID",      ""),
        "token_endpoint": os.getenv("GLEAN_TOKEN_ENDPOINT", ""),
    }

def _save_tokens(access_token, refresh_token):
    if os.path.exists(ENV_PATH):
        set_key(ENV_PATH, "GLEAN_API_TOKEN",    access_token)
        if refresh_token:
            set_key(ENV_PATH, "GLEAN_REFRESH_TOKEN", refresh_token)
    os.environ["GLEAN_API_TOKEN"] = access_token
    if refresh_token:
        os.environ["GLEAN_REFRESH_TOKEN"] = refresh_token
    print(f"[TicketLens] Token refreshed at {datetime.now().strftime('%H:%M:%S')}")

def refresh_access_token() -> bool:
    with _token_lock:
        state = _load_token_state()
        if not all([state["refresh_token"], state["client_id"], state["token_endpoint"]]):
            print("[TicketLens] ⚠️  Cannot auto-refresh. Run: python get_token.py")
            return False
        try:
            resp = requests.post(state["token_endpoint"], data={
                "grant_type":    "refresh_token",
                "refresh_token": state["refresh_token"],
                "client_id":     state["client_id"],
            }, timeout=15)
            resp.raise_for_status()
            tok = resp.json()
            _save_tokens(tok["access_token"], tok.get("refresh_token", state["refresh_token"]))
            return True
        except Exception as e:
            print(f"[TicketLens] ❌ Token refresh failed: {e}")
            return False

def _background_refresh_loop():
    INTERVAL = 50 * 60
    print(f"[TicketLens] Auto-refresh every {INTERVAL//60} min.")
    while True:
        time.sleep(INTERVAL)
        print("[TicketLens] Auto-refreshing...")
        refresh_access_token()

threading.Thread(target=_background_refresh_loop, daemon=True).start()

# ── Glean API helpers ─────────────────────────────────────────────────────────
def glean_headers():
    return {
        "Authorization": f"Bearer {os.getenv('GLEAN_API_TOKEN', '')}",
        "Content-Type":  "application/json",
    }

def check_token():
    if not os.getenv("GLEAN_API_TOKEN"):
        return {"success": False, "error": "No Glean token. Run `python get_token.py`.", "token_expired": True}
    return None

class TokenExpiredError(Exception):
    pass

def _glean_post(url, payload, timeout=30):
    """POST to Glean with auto-retry on 401."""
    resp = requests.post(url, headers=glean_headers(), json=payload, timeout=timeout)
    if resp.status_code == 401:
        print("[TicketLens] 401 — refreshing token...")
        if refresh_access_token():
            resp = requests.post(url, headers=glean_headers(), json=payload, timeout=timeout)
        if resp.status_code == 401:
            raise TokenExpiredError("Token expired. Run `python get_token.py`.")
    resp.raise_for_status()
    return resp.json()

# ── Search helpers ────────────────────────────────────────────────────────────
def _is_ticket(r):
    doc = r.get("document", {})
    meta = doc.get("metadata", {})
    return (doc.get("datasource", "") == "zendesk" and
            meta.get("objectType", "").lower() == "ticket")

def _ticket_key(r):
    doc_id = r.get("document", {}).get("metadata", {}).get("documentId", "")
    m = re.search(r"ZENDESK_Ticket_(\d+)", doc_id)
    return m.group(1) if m else doc_id

def glean_search_single(query: str, page_size: int = 100) -> list:
    """Single query — returns only Zendesk tickets."""
    data = _glean_post(GLEAN_SEARCH_URL, {"query": query, "pageSize": page_size})
    return [r for r in data.get("results", []) if _is_ticket(r)]

# Status hint map — which query keywords imply a status
STATUS_HINTS = {
    "solved":  "solved",
    "closed":  "closed",
    "pending": "pending",
    "open":    "open",
}

def glean_fetch_all_tickets(account: str) -> list:
    """
    Multi-query fan-out to maximise ticket coverage.
    Tags each result with a status hint based on the query that found it.
    """
    queries = [
        (f'"{account}"',          None),
        (f'"{account}" pending',   "pending"),
        (f'"{account}" open',      "open"),
        (f'"{account}" solved',    "solved"),
        (f'"{account}" closed',    "closed"),
        (f'"{account}" urgent',    None),
        (f'"{account}" high',      None),
        (f'"{account}" error',     None),
        (f'"{account}" issue',     None),
        (f'"{account}" normal',    None),
        (f'"{account}" support',   None),
        (f'"{account}" redis',     None),
    ]

    seen, results = set(), []

    def fetch_one(q_tuple):
        q, status_hint = q_tuple
        try:
            hits = glean_search_single(q)
            # Tag each result with status hint from query
            if status_hint:
                for r in hits:
                    r["_status_hint"] = status_hint
            return hits
        except Exception as e:
            print(f"[TicketLens] Query failed '{q}': {e}")
            return []

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
        futures = [executor.submit(fetch_one, q) for q in queries]
        for future in concurrent.futures.as_completed(futures):
            for r in future.result():
                key = _ticket_key(r)
                if key and key not in seen:
                    seen.add(key)
                    results.append(r)

    print(f"[TicketLens] Fan-out for '{account}': {len(results)} unique tickets from {len(queries)} queries")
    return results

def glean_chat(prompt: str) -> str:
    """Send prompt to Glean Chat, return text response."""
    data = _glean_post(GLEAN_CHAT_URL, {
        "messages": [{"author": "USER", "fragments": [{"text": prompt}]}],
        "stream": False, "saveChat": False,
    }, timeout=60)
    for msg in reversed(data.get("messages", [])):
        if msg.get("author") in ("GLEAN_AI", "ASSISTANT", "assistant"):
            text = "".join(f.get("text","") for f in msg.get("fragments",[]) if f.get("text"))
            if text: return text
    return data.get("answer","") or ""

# ── Ticket parsing ────────────────────────────────────────────────────────────
def _extract_status_from_url(url: str) -> str:
    """Try to extract ticket status from Zendesk URL params."""
    m = re.search(r'status[=:]([a-z]+)', url, re.IGNORECASE)
    return m.group(1).lower() if m else ""

def _extract_from_snippet(snippet: str, field: str) -> str:
    patterns = {
        "status":   [r'(?:status|Status)[\s:]+(\w+)', r'\b(open|solved|closed|pending|hold|new)\b'],
        "priority": [r'(?:priority|Priority)[\s:]+(\w+)', r'\b(urgent|high|normal|low)\b'],
    }
    for pat in patterns.get(field, []):
        m = re.search(pat, snippet, re.IGNORECASE)
        if m: return m.group(1).lower()
    return ""

def parse_ticket(result: dict) -> dict:
    doc     = result.get("document", {})
    meta    = doc.get("metadata", {})
    title   = doc.get("title", "")
    snippet = " ".join(s.get("text","") for s in result.get("snippets",[]) if s.get("text"))
    url     = doc.get("url", "")

    # Ticket ID from documentId
    doc_id    = meta.get("documentId", "")
    m         = re.search(r"ZENDESK_Ticket_(\d+)", doc_id)
    ticket_id = m.group(1) if m else re.search(r"/tickets?/(\d+)", url, re.IGNORECASE) and \
                re.search(r"/tickets?/(\d+)", url).group(1) or doc_id

    # Account
    account = meta.get("container", "")

    # Status extraction strategy (in priority order):
    # 1. Query hint — most reliable (e.g. found via "solved" query)
    # 2. Ticket-specific status in snippet — pattern: "#TICKET_ID ,STATUS"
    # 3. Generic snippet extraction
    # 4. Default "open"
    status_hint = result.get("_status_hint", "")

    # Find THIS ticket's status in snippet
    # Glean snippet format: "#163052 ,PENDING ,Requester Name"
    ticket_status_in_snippet = ""
    if ticket_id:
        # Match "#TICKET_ID ,STATUS" pattern
        m = re.search(
            rf'#?{re.escape(str(ticket_id))}\s*,\s*([A-Za-z]+)',
            snippet, re.IGNORECASE
        )
        if m:
            candidate = m.group(1).lower()
            valid = ["new","open","pending","hold","solved","closed"]
            if candidate in valid:
                ticket_status_in_snippet = candidate
        # Also check if "solved" appears near the ticket title in snippet
        if not ticket_status_in_snippet:
            title_words = title.lower().split()[:4]
            for word in title_words:
                if len(word) > 3:
                    pat = rf'{re.escape(word)}.*?(solved|closed|pending|open)' 
                    m2  = re.search(pat, snippet, re.IGNORECASE)
                    if m2:
                        ticket_status_in_snippet = m2.group(1).lower()
                        break

    status = (status_hint or
              ticket_status_in_snippet or
              _extract_status_from_url(url) or
              "open")

    valid_statuses = ["new","open","pending","hold","solved","closed"]
    if status not in valid_statuses: status = "open"

    # Priority — check snippet for urgency keywords
    priority = _extract_from_snippet(snippet, "priority") or "normal"
    valid_priorities = ["urgent","high","normal","low"]
    if priority not in valid_priorities: priority = "normal"

    # Dates
    created  = meta.get("createTime", "")[:10]
    updated  = meta.get("updateTime", "")[:10]
    resolved = updated if status in ["solved","closed"] else ""
    for d in [created, resolved]:
        if d and not re.match(r'\d{4}-\d{2}-\d{2}', d): d = ""

    # Time to resolve
    time_taken = ""
    if resolved and created:
        try:
            hrs = (datetime.fromisoformat(resolved) - datetime.fromisoformat(created)).total_seconds() / 3600
            time_taken = f"{round(hrs)}h" if hrs < 48 else f"{round(hrs/24)}d"
        except Exception: pass

    author    = meta.get("author", doc.get("author", {})) or {}
    assigned  = meta.get("assignedTo", {}) or {}

    return {
        "id":          ticket_id,
        "subject":     title,
        "snippet":     snippet,
        "url":         url,
        "status":      status,
        "priority":    priority,
        "created_at":  created,
        "resolved_at": resolved,
        "time_taken":  time_taken,
        "requester":   author.get("name", ""),
        "assignee":    assigned.get("name", ""),
        "account":     account,
    }

# ── Analytics ─────────────────────────────────────────────────────────────────
def compute_volume_aging(tickets):
    now = datetime.now(timezone.utc)
    sc, pc, ages = {}, {}, []
    for t in tickets:
        s = t.get("status","open"); sc[s] = sc.get(s,0) + 1
        p = t.get("priority","normal"); pc[p] = pc.get(p,0) + 1
        if t.get("created_at"):
            try:
                dt = datetime.fromisoformat(t["created_at"])
                if dt.tzinfo is None: dt = dt.replace(tzinfo=timezone.utc)
                ages.append((now - dt).days)
            except Exception: pass
    open_c   = sum(v for k,v in sc.items() if k in ["new","open","pending","hold"])
    closed_c = sum(v for k,v in sc.items() if k in ["solved","closed"])
    return {
        "total": len(tickets), "open": open_c, "closed": closed_c,
        "avg_age_days": round(sum(ages)/len(ages),1) if ages else 0,
        "oldest_days":  max(ages) if ages else 0,
        "by_status":   {"Open": open_c, "Solved": closed_c},
        "by_priority": {
            "Urgent": pc.get("urgent",0), "High":   pc.get("high",0),
            "Normal": pc.get("normal",0), "Low":    pc.get("low",0),
        }
    }

def compute_resolution_progress(tickets):
    total    = len(tickets)
    resolved = sum(1 for t in tickets if t.get("status") in ["solved","closed"])
    pending  = sum(1 for t in tickets if t.get("status") in ["pending","hold"])
    return {
        "total": total, "resolved": resolved,
        "in_progress": pending, "open": total - resolved - pending,
        "resolution_pct": round((resolved/total)*100) if total else 0
    }

# ── AI via Glean Chat ─────────────────────────────────────────────────────────
def ai_theme_clustering(tickets):
    if not tickets: return []
    subjects = [f"- [{t.get('id','?')}] {t.get('subject','(no subject)')}" for t in tickets[:60]]
    prompt = f"""Analyze these {len(subjects)} Zendesk support ticket subjects and group them into 3-6 themes.

{chr(10).join(subjects)}

Respond with ONLY a JSON array. No text before or after. No markdown fences. Example format:
[{{"theme":"Connection Issues","count":8,"ticket_ids":["1","2"],"description":"Tickets about connection problems"}},{{"theme":"Performance","count":5,"ticket_ids":["3"],"description":"Latency and slowness issues"}}]"""

    raw = glean_chat(prompt)
    print(f"[TicketLens] Theme clustering raw response (first 300): {raw[:300]}")
    try:
        # Strip markdown fences if present
        cleaned = re.sub(r'```json|```', '', raw).strip()
        # Find first [ to last ] to extract JSON array
        start = cleaned.find('[')
        end   = cleaned.rfind(']')
        if start != -1 and end != -1:
            return json.loads(cleaned[start:end+1])
    except Exception as e:
        print(f"[TicketLens] Theme clustering parse error: {e} | raw: {raw[:200]}")
    return []

def ai_resolution_summary(tickets, period_label):
    resolved = [t for t in tickets if t.get("status") in ["solved","closed"]]
    if not resolved: return "No tickets were resolved during this reporting period."
    items = [f"- [{t.get('id','?')}] {t.get('subject','')} — {t.get('status','')}" for t in resolved[:40]]
    prompt = f"""You are a TAM writing a professional customer-facing resolution summary.
Period: {period_label}. Resolved ({len(resolved)} tickets):
{chr(10).join(items)}
Write 3-5 professional sentences. No ticket IDs. Use second person ("Your team..."). Customer-appropriate."""
    return glean_chat(prompt)

def ai_enrich_ticket(ticket):
    subject = ticket.get('subject','')
    snippet = ticket.get('snippet','')[:800]
    status  = ticket.get('status','')
    priority= ticket.get('priority','')

    prompt = f"""You are a Redis support analyst. Analyze this Zendesk ticket and return structured data.

Ticket Subject: {subject}
Ticket Description: {snippet}
Status: {status} | Priority: {priority}

Rules:
- issue_category: Pick ONE specific technical category from this list based on the ticket content:
  "Redis Connection", "Performance / Latency", "Memory / OOM", "Cluster / Replication",
  "Redis Modules", "SSL / TLS", "Authentication", "Data Persistence / AOF / RDB",
  "Redis Enterprise", "Redis Cloud", "Upgrade / Migration", "Monitoring / Alerts",
  "Configuration", "Client Library", "API / SDK", "Billing / License", "Other"
- severity: SEV-1 (critical, production down), SEV-2 (major impact), SEV-3 (minor), SEV-4 (question)
- resolution_category: If solved/closed, describe what fixed it in <10 words. If open/pending, leave empty.
- summary: Write 2 clear sentences: first sentence = what the problem is, second = current status or resolution. No jargon. No ticket IDs.
- cs_led: Yes if a CSE/TAM is actively managing this, No otherwise
- call_engagement: Yes if a call/meeting was involved

Return ONLY a raw JSON object, no markdown, no explanation:
{{"severity":"SEV-1|SEV-2|SEV-3|SEV-4",
"environment":"Production|Staging|Development|Unknown",
"issue_category":"exact category from the list above",
"resolution_category":"short fix description or empty string",
"cs_led":"Yes|No",
"call_engagement":"Yes|No",
"summary":"Two clear sentences about this ticket."}}"""

    raw = glean_chat(prompt)
    try:
        raw = re.sub(r'```json|```','',raw).strip()
        m   = re.search(r'\{.*\}', raw, re.DOTALL)
        if m:
            result = json.loads(m.group())
            # Validate issue_category is not empty or generic
            cat = result.get("issue_category","")
            if not cat or cat.lower() in ["unknown","n/a","other","general","technical"]:
                # Derive from subject as fallback
                subj_lower = subject.lower()
                if any(w in subj_lower for w in ["connect","connection","timeout"]): result["issue_category"] = "Redis Connection"
                elif any(w in subj_lower for w in ["memory","oom","out of memory"]): result["issue_category"] = "Memory / OOM"
                elif any(w in subj_lower for w in ["slow","latency","performance","cpu"]): result["issue_category"] = "Performance / Latency"
                elif any(w in subj_lower for w in ["cluster","replica","shard","node"]): result["issue_category"] = "Cluster / Replication"
                elif any(w in subj_lower for w in ["upgrade","migration","version"]): result["issue_category"] = "Upgrade / Migration"
                elif any(w in subj_lower for w in ["ssl","tls","cert"]): result["issue_category"] = "SSL / TLS"
                elif any(w in subj_lower for w in ["cloud","flex","active-active"]): result["issue_category"] = "Redis Cloud"
                elif any(w in subj_lower for w in ["enterprise","rec",""]): result["issue_category"] = "Redis Enterprise"
                else: result["issue_category"] = "Other"
            return result
    except Exception: pass
    return {}

# ── Date helpers ──────────────────────────────────────────────────────────────
def period_query(cadence, date_from="", date_to=""):
    if cadence == "custom" and date_from and date_to:
        return f"{date_from} → {date_to}"
    elif cadence == "monthly":
        return "Last 30 days"
    return "Last 7 days"

def filter_by_period(tickets, cadence, date_from="", date_to=""):
    """Filter parsed tickets by date after fetching."""
    if cadence == "custom" and date_from and date_to:
        try:
            start = datetime.fromisoformat(date_from)
            end   = datetime.fromisoformat(date_to)
            return [t for t in tickets if t.get("created_at") and
                    start <= datetime.fromisoformat(t["created_at"]) <= end]
        except Exception: pass
    elif cadence in ("weekly", "monthly"):
        days  = 7 if cadence == "weekly" else 30
        since = datetime.now(timezone.utc) - timedelta(days=days)
        filtered = []
        for t in tickets:
            if not t.get("created_at"):
                filtered.append(t)  # keep if no date
                continue
            try:
                dt = datetime.fromisoformat(t["created_at"])
                if dt.tzinfo is None: dt = dt.replace(tzinfo=timezone.utc)
                if dt >= since: filtered.append(t)
            except Exception:
                filtered.append(t)
        return filtered
    return tickets

# ── Routes ────────────────────────────────────────────────────────────────────
@app.route("/")
def index():
    return render_template("index.html")

@app.route("/api/accounts", methods=["GET"])
def get_accounts():
    err = check_token()
    if err: return jsonify(err), 401
    try:
        results = glean_search_single("support ticket redis", page_size=200)
        seen, orgs = set(), []
        for r in results:
            account = r.get("document",{}).get("metadata",{}).get("container","").strip()
            if account and account not in seen and len(account) > 1:
                seen.add(account)
                clean = account.replace("\u2014", "-").replace("\u2013", "-")
                orgs.append({"id": clean, "name": clean})
        orgs.sort(key=lambda x: x["name"])
        return utf8_json({"success": True, "organizations": orgs})
    except TokenExpiredError as e:
        return jsonify({"success": False, "error": str(e), "token_expired": True}), 401
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/search-accounts", methods=["GET"])
def search_accounts():
    err = check_token()
    if err: return jsonify(err), 401
    q = request.args.get("q","").strip()
    if not q or len(q) < 2:
        return utf8_json({"success": True, "accounts": []})
    try:
        results = glean_search_single(f'"{q}"', page_size=50)
        if not results:
            results = glean_search_single(q, page_size=50)
        seen, accounts = set(), []
        for r in results:
            account = r.get("document",{}).get("metadata",{}).get("container","").strip()
            if account and account not in seen and len(account) > 1 and q.lower() in account.lower():
                seen.add(account)
                clean = account.replace("\u2014", "-").replace("\u2013", "-")
                accounts.append({"id": clean, "name": clean})
        accounts.sort(key=lambda x: (not x["name"].lower().startswith(q.lower()), x["name"]))
        return utf8_json({"success": True, "accounts": accounts[:15]})
    except TokenExpiredError as e:
        return jsonify({"success": False, "error": str(e), "token_expired": True}), 401
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/generate-report", methods=["POST"])
def generate_report():
    err = check_token()
    if err: return jsonify(err), 401
    body          = request.get_json()
    account       = body.get("account_name","").strip() or body.get("account_tag","").strip()
    cadence       = body.get("cadence","weekly")
    reporter_name = body.get("reporter_name","TAM").strip()
    date_from     = body.get("date_from","")
    date_to       = body.get("date_to","")
    if not account:
        return jsonify({"success": False, "error": "Provide an account name."}), 400
    period_label = period_query(cadence, date_from, date_to)
    try:
        # ── Check cache first ─────────────────────────────────────────────────
        ck     = cache_key(account, cadence, date_from, date_to)
        cached = cache_get(ck)
        if cached:
            report_data, age_secs = cached
            report_data["meta"]["cached"]     = True
            report_data["meta"]["cache_age"]  = age_secs
            report_data["meta"]["reporter"]   = reporter_name
            return jsonify({"success": True, "report": report_data, "from_cache": True, "cache_age_secs": age_secs})

        # ── Fresh fetch ───────────────────────────────────────────────────────
        raw_results = glean_fetch_all_tickets(account)
        if not raw_results:
            return jsonify({"success": True, "empty": True,
                            "message": "No tickets found for this account."})
        all_tickets = [parse_ticket(r) for r in raw_results]
        tickets     = filter_by_period(all_tickets, cadence, date_from, date_to)
        if not tickets:
            tickets = all_tickets

        volume   = compute_volume_aging(tickets)
        progress = compute_resolution_progress(tickets)
        themes   = ai_theme_clustering(tickets)
        summary  = ai_resolution_summary(tickets, period_label)

        report = {
            "meta": {
                "account":      account, "cadence": cadence,
                "period":       period_label,
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "reporter":     reporter_name,
                "ticket_count": len(tickets),
                "cached":       False,
                "cache_age":    0,
            },
            "volume_aging":        volume,
            "resolution_progress": progress,
            "top_themes":          themes,
            "resolution_summary":  summary,
        }

        # ── Store in cache ────────────────────────────────────────────────────
        cache_set(ck, report)

        return jsonify({"success": True, "report": report, "from_cache": False})
    except TokenExpiredError as e:
        return jsonify({"success": False, "error": str(e), "token_expired": True}), 401
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

def ai_bulk_enrich(tickets: list) -> dict:
    """
    Single Glean Chat call to enrich ALL tickets at once.
    Much faster than one call per ticket. Returns dict keyed by ticket ID.
    """
    if not tickets: return {}
    lines = []
    for t in tickets:
        lines.append(f"ID:{t['id']} | Subject:{t['subject']} | Status:{t['status']} | Info:{t['snippet'][:120]}")

    prompt = f"""You are a Redis support analyst. Analyze these {len(tickets)} Zendesk tickets.

{chr(10).join(lines)}

Return ONLY a raw JSON array (no markdown, no explanation). One object per ticket:
[{{"id":"ticket_id","severity":"SEV-1|SEV-2|SEV-3|SEV-4","environment":"Production|Staging|Development|Unknown","issue_category":"Redis Connection|Performance / Latency|Memory / OOM|Cluster / Replication|Redis Modules|SSL / TLS|Authentication|Data Persistence|Redis Enterprise|Redis Cloud|Upgrade / Migration|Monitoring / Alerts|Configuration|Client Library|Billing / License|Other","resolution_category":"what fixed it in <8 words or empty string","cs_led":"Yes|No","call_engagement":"Yes|No","summary":"One sentence what the problem is. One sentence current status or resolution."}}]"""

    raw = glean_chat(prompt)
    print(f"[TicketLens] Bulk enrich raw (first 400): {raw[:400]}")
    try:
        cleaned = re.sub(r'```json|```', '', raw).strip()
        start = cleaned.find('[')
        end   = cleaned.rfind(']')
        if start != -1 and end != -1:
            items = json.loads(cleaned[start:end+1])
            return {str(item.get("id","")): item for item in items if item.get("id")}
    except Exception as e:
        print(f"[TicketLens] Bulk enrich parse error: {e} | raw: {raw[:300]}")
    return {}

@app.route("/api/ticket-details", methods=["POST"])
def ticket_details():
    err = check_token()
    if err: return jsonify(err), 401
    body      = request.get_json()
    account   = body.get("account_name","").strip() or body.get("account_tag","").strip()
    cadence   = body.get("cadence","weekly")
    date_from = body.get("date_from","")
    date_to   = body.get("date_to","")
    try:
        raw_results = glean_fetch_all_tickets(account)
        all_tickets = [parse_ticket(r) for r in raw_results]
        tickets     = filter_by_period(all_tickets, cadence, date_from, date_to)
        if not tickets: tickets = all_tickets

        # Cap at 50, bulk enrich in ONE Glean Chat call instead of 50 individual calls
        tickets_to_enrich = tickets[:50]
        ai_map = ai_bulk_enrich(tickets_to_enrich)

        enriched = []
        for t in tickets_to_enrich:
            ai      = ai_map.get(str(t["id"]), {})
            summary = ai.get("summary", "")
            if not summary or len(summary) < 15:
                summary = t["snippet"][:250] if t["snippet"] else t["subject"]
            enriched.append({
                "_enriched":           True,
                "id":                  t["id"],
                "subject":             t["subject"],
                "created_at":          t["created_at"],
                "status":              t["status"],
                "priority":            t["priority"],
                "severity":            ai.get("severity",            "SEV-3"),
                "environment":         ai.get("environment",         "Production"),
                "issue_category":      ai.get("issue_category",      ""),
                "resolution_category": ai.get("resolution_category", ""),
                "cs_led":              ai.get("cs_led",              "No"),
                "call_engagement":     ai.get("call_engagement",     "No"),
                "requester":           t["requester"],
                "resolution_date":     t["resolved_at"],
                "time_taken":          t["time_taken"],
                "summary":             summary,
                "url":                 t["url"],
            })
        return jsonify({"success": True, "tickets": enriched})
    except TokenExpiredError as e:
        return jsonify({"success": False, "error": str(e), "token_expired": True}), 401
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/clear-cache", methods=["POST"])
def clear_cache():
    """Clear cached report for a specific account."""
    err = check_token()
    if err: return jsonify(err), 401
    body    = request.get_json()
    account = body.get("account","").strip()
    if not account:
        return jsonify({"success": False, "error": "Account name required"}), 400
    pattern = f"ticketlens:report:{account.lower().strip().replace(' ','_').replace('/','_')}"
    deleted = cache_delete(pattern)
    return jsonify({
        "success": True,
        "message": f"Cache cleared for {account}" if deleted else f"No cache found for {account}",
        "keys_deleted": deleted
    })

@app.route("/api/cache-status", methods=["GET"])
def cache_status():
    """Check Redis cache connection status."""
    r = get_redis()
    if not r:
        return jsonify({"connected": False, "reason": "No REDIS_URL configured or Redis unavailable"})
    try:
        info = r.info("memory")
        return jsonify({
            "connected":     True,
            "used_memory":   info.get("used_memory_human","?"),
            "ttl_hours":     CACHE_TTL // 3600,
            "cache_strategy":"per_account",
            "note":          "All TAMs share the same cached report per account"
        })
    except Exception as e:
        return jsonify({"connected": False, "reason": str(e)})


@app.route("/api/debug-encoding", methods=["GET"])
def debug_encoding():
    import json, sys
    from flask import Response
    test_data = {"test": "Ruby Labs — Vadym", "python": sys.version, "utf8_json_exists": "utf8_json" in dir()}
    # Try raw Response
    return Response(json.dumps(test_data, ensure_ascii=False), mimetype="application/json; charset=utf-8")

@app.route("/api/health", methods=["GET"])
def health():
    has_token   = bool(os.getenv("GLEAN_API_TOKEN"))
    has_refresh = bool(os.getenv("GLEAN_REFRESH_TOKEN"))
    return jsonify({
        "status":        "ok" if has_token else "no_token",
        "service":       "TicketLens", "version": "2.1.0", "ai": "Glean",
        "access_token":  "present" if has_token  else "missing — run get_token.py",
        "refresh_token": "present" if has_refresh else "missing — run get_token.py",
        "auto_refresh":  "enabled (every 50 min)" if has_refresh else "disabled",
    })

if __name__ == "__main__":
    state = _load_token_state()
    if not state["access_token"]:
        print("\n⚠️  No GLEAN_API_TOKEN. Run: python get_token.py\n")
    elif not state["refresh_token"]:
        print("\n⚠️  No refresh token — auto-refresh disabled. Re-run: python get_token.py\n")
    else:
        print("\n✅ Glean tokens loaded. Auto-refresh enabled (every 50 min).\n")
    app.run(host="0.0.0.0", port=5000, debug=False)
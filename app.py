from flask import Flask, request, jsonify, send_from_directory
from urllib.parse import urlparse, urljoin, urldefrag
from html.parser import HTMLParser
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import sqlite3
import urllib.request
import urllib.error
import urllib.robotparser
import ssl
import socket
import ipaddress
import hashlib
import math
import os
import re
import secrets
import threading
import time
import uuid

BASE = Path(__file__).resolve().parent
STATIC = BASE / "static"
DATA_DIR = Path(os.getenv("KB_DATA_DIR", str(BASE / "data"))).resolve()
DB = DATA_DIR / "kb_search.db"

UA = os.getenv("KB_CRAWLER_USER_AGENT", "KBSearchBot/3.0 (+production prototype)")
ADMIN_TOKEN = os.getenv("KB_ADMIN_TOKEN", "").strip()
MAX_CRAWL_PAGES = max(1, min(int(os.getenv("KB_MAX_CRAWL_PAGES", "100")), 500))
CRAWL_DELAY = max(0.05, float(os.getenv("KB_CRAWL_DELAY", "0.20")))
REQUEST_TIMEOUT = max(3, int(os.getenv("KB_REQUEST_TIMEOUT", "15")))
MAX_HTML_BYTES = max(100_000, int(os.getenv("KB_MAX_HTML_BYTES", "2000000")))

app = Flask(__name__, static_folder=None)
app.config["JSON_SORT_KEYS"] = False

crawl_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="kb-crawler")
crawl_jobs = {}
crawl_jobs_lock = threading.Lock()
crawl_lock = threading.Lock()
robots_cache = {}

# Simple per-process rate limits. Production platforms should also add edge/WAF limits.
rate_state = {}
rate_lock = threading.Lock()

def now():
    return time.time()

def client_ip():
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.remote_addr or "unknown"

def rate_limit(bucket, limit, window_seconds):
    key = (bucket, client_ip())
    t = now()
    with rate_lock:
        arr = [x for x in rate_state.get(key, []) if t - x < window_seconds]
        if len(arr) >= limit:
            rate_state[key] = arr
            return False
        arr.append(t)
        rate_state[key] = arr
    return True

def db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=30000")
    return conn

def init_db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = db()
    conn.executescript("""
    PRAGMA journal_mode=WAL;
    PRAGMA synchronous=NORMAL;

    CREATE TABLE IF NOT EXISTS pages(
      id INTEGER PRIMARY KEY,
      url TEXT UNIQUE NOT NULL,
      domain TEXT NOT NULL,
      title TEXT,
      text TEXT,
      description TEXT,
      category TEXT DEFAULT 'all',
      status INTEGER DEFAULT 200,
      content_hash TEXT,
      crawled_at REAL,
      depth INTEGER DEFAULT 0
    );

    CREATE TABLE IF NOT EXISTS links(
      source_url TEXT NOT NULL,
      target_url TEXT NOT NULL,
      UNIQUE(source_url,target_url)
    );

    CREATE TABLE IF NOT EXISTS crawl_runs(
      id INTEGER PRIMARY KEY,
      seed_url TEXT,
      pages_indexed INTEGER,
      started_at REAL,
      finished_at REAL
    );

    CREATE INDEX IF NOT EXISTS idx_pages_domain ON pages(domain);
    CREATE INDEX IF NOT EXISTS idx_pages_category ON pages(category);
    CREATE INDEX IF NOT EXISTS idx_links_target ON links(target_url);
    """)
    try:
        conn.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS pages_fts "
            "USING fts5(title, text, description, content='pages', content_rowid='id')"
        )
        conn.executescript("""
        CREATE TRIGGER IF NOT EXISTS pages_ai AFTER INSERT ON pages BEGIN
          INSERT INTO pages_fts(rowid,title,text,description)
          VALUES(new.id,new.title,new.text,new.description);
        END;

        CREATE TRIGGER IF NOT EXISTS pages_ad AFTER DELETE ON pages BEGIN
          INSERT INTO pages_fts(pages_fts,rowid,title,text,description)
          VALUES('delete',old.id,old.title,old.text,old.description);
        END;

        CREATE TRIGGER IF NOT EXISTS pages_au AFTER UPDATE ON pages BEGIN
          INSERT INTO pages_fts(pages_fts,rowid,title,text,description)
          VALUES('delete',old.id,old.title,old.text,old.description);
          INSERT INTO pages_fts(rowid,title,text,description)
          VALUES(new.id,new.title,new.text,new.description);
        END;
        """)
    except sqlite3.OperationalError:
        pass

    seed_demo(conn)
    conn.commit()
    conn.close()

def seed_demo(conn):
    demos = [
      ("kb://demo/ai","demo.local","Artificial Intelligence: A Practical Introduction",
       "Artificial intelligence machine learning neural networks generative AI systems models training inference and practical applications.",
       "A concise introduction to modern artificial intelligence.","technology"),
      ("kb://demo/web","demo.local","Modern Web Development Fundamentals",
       "HTML CSS JavaScript responsive design web architecture frontend backend APIs databases deployment production hosting.",
       "Core concepts for building modern websites.","education"),
      ("kb://demo/finance","demo.local","Financial Freedom: A Step-by-Step Framework",
       "Financial freedom budgeting emergency fund saving investing long term planning wealth habits and responsible money management.",
       "A structured approach to financial freedom.","business"),
      ("kb://demo/animation","demo.local","3D Animation Production Workflow",
       "3D animation modeling texturing rigging character animation lighting rendering storyboarding motion graphics video production.",
       "A practical 3D production pipeline.","creative"),
      ("kb://demo/search","demo.local","How Search Engines Crawl, Index and Rank",
       "Search engines crawl web pages build indexes retrieve matching documents and rank results using relevance authority quality freshness and trust.",
       "Overview of search engine architecture.","technology"),
    ]
    for u,d,t,txt,desc,cat in demos:
        try:
            conn.execute(
                """INSERT INTO pages
                (url,domain,title,text,description,category,status,content_hash,crawled_at,depth)
                VALUES(?,?,?,?,?,?,?,?,?,0)""",
                (u,d,t,txt,desc,cat,200,hashlib.sha256(txt.encode()).hexdigest(),now())
            )
        except sqlite3.IntegrityError:
            pass

class Extractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_skip = 0
        self.title = ""
        self.in_title = False
        self.text_parts = []
        self.links = []
        self.description = ""

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("script","style","noscript","svg","canvas"):
            self.in_skip += 1
        if tag == "title":
            self.in_title = True
        if tag == "a" and attrs.get("href"):
            self.links.append(attrs["href"])
        if tag == "meta" and attrs.get("name","").lower() == "description":
            self.description = attrs.get("content","")[:500]

    def handle_endtag(self, tag):
        if tag in ("script","style","noscript","svg","canvas") and self.in_skip:
            self.in_skip -= 1
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_skip:
            return
        s = re.sub(r"\s+", " ", data).strip()
        if not s:
            return
        if self.in_title:
            self.title += (" " + s)
        self.text_parts.append(s)

def clean_url(url):
    if not url:
        return None
    url, _ = urldefrag(url.strip())
    p = urlparse(url)
    if p.scheme not in ("http", "https"):
        return None
    if not p.hostname:
        return None
    if p.username or p.password:
        return None
    # Production crawler accepts only standard web ports.
    if p.port not in (None, 80, 443):
        return None
    return p._replace(fragment="").geturl()

def assert_public_url(url):
    """Best-effort SSRF protection for public deployment."""
    cleaned = clean_url(url)
    if not cleaned:
        raise ValueError("Only public http/https URLs on ports 80/443 are allowed.")

    p = urlparse(cleaned)
    host = p.hostname
    if not host:
        raise ValueError("Invalid hostname.")

    try:
        infos = socket.getaddrinfo(host, p.port or (443 if p.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        raise ValueError(f"DNS lookup failed for {host}.") from e

    if not infos:
        raise ValueError("Hostname did not resolve.")

    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise ValueError("Private, loopback, link-local, reserved, or non-public targets are blocked.")

    return cleaned

class SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        safe = assert_public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, safe)

safe_opener = urllib.request.build_opener(SafeRedirectHandler())

def fetch_url(url, timeout=REQUEST_TIMEOUT, max_bytes=MAX_HTML_BYTES, html_only=True):
    url = assert_public_url(url)
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml;q=0.9,text/plain;q=0.5,*/*;q=0.1"
        }
    )
    ctx = ssl.create_default_context()
    # HTTPS handler with normal certificate verification.
    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=ctx),
        SafeRedirectHandler()
    )
    with opener.open(req, timeout=timeout) as r:
        ctype = r.headers.get_content_type()
        if html_only and ctype not in ("text/html", "application/xhtml+xml"):
            return None
        data = r.read(max_bytes + 1)
        if len(data) > max_bytes:
            data = data[:max_bytes]
        charset = r.headers.get_content_charset() or "utf-8"
        return data.decode(charset, errors="replace"), getattr(r, "status", 200), ctype

def robots_allowed(url):
    p = urlparse(url)
    origin = f"{p.scheme}://{p.netloc}"
    if origin not in robots_cache:
        rp = urllib.robotparser.RobotFileParser()
        robots_url = origin + "/robots.txt"
        try:
            got = fetch_url(robots_url, max_bytes=500_000, html_only=False)
            if got:
                text, _, _ = got
                rp.parse(text.splitlines())
            else:
                rp.parse([])
        except Exception:
            # If robots.txt is unavailable, do not treat that as an explicit block.
            rp.parse([])
        robots_cache[origin] = rp
    try:
        return robots_cache[origin].can_fetch(UA, url)
    except Exception:
        return True

def categorize(text):
    t = text.lower()
    scores = {
      "technology": sum(t.count(w) for w in ["software","computer","ai","technology","web","data","programming","cloud"]),
      "business": sum(t.count(w) for w in ["business","finance","sales","marketing","money","company","customer"]),
      "creative": sum(t.count(w) for w in ["design","animation","video","art","creative","film","music"]),
      "education": sum(t.count(w) for w in ["learn","education","school","student","course","study","training"])
    }
    k = max(scores, key=scores.get)
    return k if scores[k] > 0 else "all"

def crawl(seed_url, max_pages=20, job_id=None):
    with crawl_lock:
        seed = assert_public_url(seed_url)
        domain = urlparse(seed).netloc.lower()
        max_pages = max(1, min(int(max_pages), MAX_CRAWL_PAGES))
        queue = [(seed, 0)]
        seen = set()
        indexed = 0
        errors = []
        started = now()
        conn = db()

        def set_job(**kwargs):
            if not job_id:
                return
            with crawl_jobs_lock:
                crawl_jobs.setdefault(job_id, {}).update(kwargs)

        set_job(status="running", pages_indexed=0, visited=0, seed_url=seed)

        while queue and indexed < max_pages:
            url, depth = queue.pop(0)
            if url in seen:
                continue
            seen.add(url)
            set_job(visited=len(seen), current_url=url)

            try:
                safe_url = assert_public_url(url)
            except Exception as e:
                errors.append({"url": url, "error": str(e)[:180]})
                continue

            if urlparse(safe_url).netloc.lower() != domain:
                continue

            if not robots_allowed(safe_url):
                errors.append({"url": safe_url, "error": "Blocked by robots.txt"})
                continue

            try:
                got = fetch_url(safe_url)
                if not got:
                    continue
                html, status, _ = got
                ex = Extractor()
                ex.feed(html)

                text = re.sub(r"\s+", " ", " ".join(ex.text_parts)).strip()
                if len(text) < 80:
                    continue

                title = ex.title.strip()[:300] or safe_url
                desc = ex.description.strip()[:500]
                cat = categorize(title + " " + text[:5000])
                h = hashlib.sha256(text.encode("utf-8", errors="ignore")).hexdigest()

                conn.execute(
                    """INSERT INTO pages
                    (url,domain,title,text,description,category,status,content_hash,crawled_at,depth)
                    VALUES(?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(url) DO UPDATE SET
                    domain=excluded.domain,title=excluded.title,text=excluded.text,
                    description=excluded.description,category=excluded.category,
                    status=excluded.status,content_hash=excluded.content_hash,
                    crawled_at=excluded.crawled_at,depth=excluded.depth""",
                    (safe_url,domain,title,text[:300000],desc,cat,status,h,now(),depth)
                )

                for href in ex.links:
                    target = clean_url(urljoin(safe_url, href))
                    if not target:
                        continue
                    try:
                        # Validate before adding to graph/queue.
                        target = assert_public_url(target)
                    except Exception:
                        continue
                    conn.execute(
                        "INSERT OR IGNORE INTO links(source_url,target_url) VALUES(?,?)",
                        (safe_url, target)
                    )
                    if (
                        urlparse(target).netloc.lower() == domain
                        and target not in seen
                        and depth < 4
                        and len(queue) < 500
                    ):
                        queue.append((target, depth + 1))

                conn.commit()
                indexed += 1
                set_job(pages_indexed=indexed)
                time.sleep(CRAWL_DELAY)

            except Exception as e:
                errors.append({"url": safe_url, "error": str(e)[:180]})

        conn.execute(
            "INSERT INTO crawl_runs(seed_url,pages_indexed,started_at,finished_at) VALUES(?,?,?,?)",
            (seed,indexed,started,now())
        )
        try:
            conn.execute("INSERT INTO pages_fts(pages_fts) VALUES('rebuild')")
        except sqlite3.OperationalError:
            pass
        conn.commit()
        conn.close()

        result = {
            "seed_url": seed,
            "domain": domain,
            "pages_indexed": indexed,
            "visited": len(seen),
            "errors": errors[:20]
        }
        set_job(status="completed", result=result, current_url=None)
        return result

def crawl_job(job_id, seed_url, max_pages):
    try:
        result = crawl(seed_url, max_pages, job_id)
        return result
    except Exception as e:
        with crawl_jobs_lock:
            crawl_jobs.setdefault(job_id, {}).update(
                status="failed",
                error=str(e),
                current_url=None
            )

def clamp(x):
    return max(0, min(100, int(round(x))))

def page_signals(row, relevance, conn):
    url = row["url"]
    domain = row["domain"]
    text = row["text"] or ""
    indeg = conn.execute(
        "SELECT COUNT(*) c FROM links WHERE target_url=?",
        (url,)
    ).fetchone()["c"]

    authority = clamp(35 + 18 * math.log1p(indeg))
    quality = clamp(35 + min(55, len(text) / 120))
    age_days = max(0, (now() - (row["crawled_at"] or now())) / 86400)
    freshness = clamp(100 * math.exp(-age_days / 45))
    user_value = clamp(45 + min(45, len(text) / 200) + (5 if row["description"] else 0))

    trust = 55
    if str(url).startswith("https://"):
        trust += 20
    if domain and "." in domain:
        trust += 10
    if row["status"] == 200:
        trust += 10
    if str(url).startswith("kb://demo/"):
        trust = 75

    return {
        "relevance": clamp(relevance),
        "authority": authority,
        "quality": quality,
        "freshness": freshness,
        "user_value": user_value,
        "trust": clamp(trust)
    }

def search_index(q, category="all", limit=20):
    q = (q or "").strip()
    if not q:
        return []

    terms = [t for t in re.findall(r"[A-Za-z0-9]+", q) if len(t) > 1]
    if not terms:
        return []

    conn = db()
    match = " OR ".join(f'"{t}"' for t in terms[:12])
    rows = []

    try:
        sql = """SELECT p.*, bm25(pages_fts,4.0,1.0,2.0) AS bm
                 FROM pages_fts
                 JOIN pages p ON p.id=pages_fts.rowid
                 WHERE pages_fts MATCH ?"""
        params = [match]
        if category != "all":
            sql += " AND p.category=?"
            params.append(category)
        sql += " ORDER BY bm LIMIT 80"
        rows = conn.execute(sql, params).fetchall()

        bms = [abs(float(r["bm"])) for r in rows] if rows else [0]
        lo, hi = min(bms), max(bms)

    except sqlite3.OperationalError:
        like = "%" + "%".join(terms) + "%"
        sql = "SELECT p.*, 1.0 AS bm FROM pages p WHERE (title LIKE ? OR text LIKE ?)"
        params = [like, like]
        if category != "all":
            sql += " AND category=?"
            params.append(category)
        rows = conn.execute(sql, params).fetchall()
        lo = hi = 1

    results = []
    for r in rows:
        bm = abs(float(r["bm"]))
        relevance = 88 if hi == lo else 100 - ((bm - lo) / (hi - lo)) * 45

        sig = page_signals(r, relevance, conn)
        kb = clamp(
            .30 * sig["relevance"] +
            .18 * sig["authority"] +
            .18 * sig["quality"] +
            .10 * sig["freshness"] +
            .12 * sig["user_value"] +
            .12 * sig["trust"]
        )

        snippet = (r["description"] or "").strip()
        if not snippet:
            body = re.sub(r"\s+", " ", r["text"] or "")
            snippet = (body[:300] + "…") if len(body) > 300 else body

        results.append({
            "url": r["url"],
            "domain": r["domain"],
            "title": r["title"],
            "category": r["category"],
            "snippet": snippet,
            "kb_score": kb,
            "signals": sig
        })

    conn.close()
    results.sort(key=lambda x: x["kb_score"], reverse=True)
    return results[:limit]

def stats():
    conn = db()
    result = {
        "pages": conn.execute("SELECT COUNT(*) c FROM pages").fetchone()["c"],
        "domains": conn.execute("SELECT COUNT(DISTINCT domain) c FROM pages").fetchone()["c"],
        "links": conn.execute("SELECT COUNT(*) c FROM links").fetchone()["c"],
        "crawls": conn.execute("SELECT COUNT(*) c FROM crawl_runs").fetchone()["c"],
        "crawler_enabled": bool(ADMIN_TOKEN)
    }
    conn.close()
    return result

def require_admin():
    if not ADMIN_TOKEN:
        return jsonify({
            "error": "Crawler is disabled because KB_ADMIN_TOKEN is not configured on the server."
        }), 503

    supplied = request.headers.get("X-KB-Admin-Token", "").strip()
    if not supplied or not secrets.compare_digest(supplied, ADMIN_TOKEN):
        return jsonify({"error": "Invalid admin token."}), 401

    return None

@app.after_request
def security_headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; "
        "connect-src 'self'; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "frame-ancestors 'none'"
    )
    return resp

@app.get("/")
def home():
    return send_from_directory(STATIC, "index.html")

@app.get("/admin")
def admin():
    return send_from_directory(STATIC, "admin.html")

@app.get("/health")
def health():
    try:
        conn = db()
        conn.execute("SELECT 1").fetchone()
        conn.close()
        return jsonify({"status": "ok"}), 200
    except Exception as e:
        return jsonify({"status": "error", "detail": str(e)}), 503

@app.get("/ready")
def ready():
    return health()

@app.get("/api/stats")
def api_stats():
    return jsonify(stats())

@app.get("/api/search")
def api_search():
    if not rate_limit("search", 120, 60):
        return jsonify({"error": "Search rate limit exceeded."}), 429

    q = request.args.get("q", "")
    category = request.args.get("category", "all")
    if category not in ("all","technology","business","creative","education"):
        category = "all"

    return jsonify({
        "query": q,
        "results": search_index(q, category)
    })

@app.post("/api/crawl")
def api_crawl():
    auth = require_admin()
    if auth:
        return auth

    if not rate_limit("crawl", 10, 3600):
        return jsonify({"error": "Crawler rate limit exceeded."}), 429

    body = request.get_json(silent=True) or {}
    seed_url = (body.get("seed_url") or "").strip()
    max_pages = body.get("max_pages", 20)

    try:
        seed_url = assert_public_url(seed_url)
        max_pages = max(1, min(int(max_pages), MAX_CRAWL_PAGES))
    except Exception as e:
        return jsonify({"error": str(e)}), 400

    job_id = uuid.uuid4().hex
    with crawl_jobs_lock:
        crawl_jobs[job_id] = {
            "id": job_id,
            "status": "queued",
            "seed_url": seed_url,
            "pages_indexed": 0,
            "visited": 0,
            "created_at": now()
        }

    crawl_executor.submit(crawl_job, job_id, seed_url, max_pages)
    return jsonify({"job_id": job_id, "status": "queued"}), 202

@app.get("/api/crawl/<job_id>")
def api_crawl_status(job_id):
    auth = require_admin()
    if auth:
        return auth

    with crawl_jobs_lock:
        job = crawl_jobs.get(job_id)
        if not job:
            return jsonify({"error": "Unknown crawl job."}), 404
        return jsonify(dict(job))

@app.get("/<path:path>")
def static_files(path):
    target = STATIC / path
    if target.is_file():
        return send_from_directory(STATIC, path)
    return jsonify({"error": "Not found"}), 404

init_db()

if __name__ == "__main__":
    port = int(os.getenv("PORT", os.getenv("KB_PORT", "8080")))
    host = os.getenv("KB_HOST", "127.0.0.1")
    debug = os.getenv("KB_DEBUG", "0") == "1"
    print(f"KB Search local server: http://{host}:{port}")
    app.run(host=host, port=port, debug=debug, threaded=True)

#!/usr/bin/env python3
"""AI 그룹웨어 공유 서버.

정적 파일을 제공하고, 브라우저 localStorage(ai-groupware-*) 값을 data/groupware.db(SQLite)에 보관해
여러 기기가 같은 데이터를 보도록 한다. 표준 라이브러리만 사용한다.

  python3 server.py                  # 0.0.0.0:8765
  GW_PORT=9000 python3 server.py
  GW_DATA_GO_KR_KEY=인증키 python3 server.py   # 공휴일·사업자 조회 (없으면 data/data-go-kr.key)

로그인: 아이디·비밀번호 계정(회원과 1:1)과 세션 쿠키를 사용한다. 처음 접속하면 login.html에서 마스터 계정을 만든다.
  GW_PASSWORD 또는 data/password 파일이 있으면 그 값이 '최초 설정 키'가 된다(없으면 누구나 최초 설정 가능).
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

import ai_service

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(ROOT, "data")
DB_PATH = os.path.join(DATA_DIR, "groupware.db")
DATA_GO_KR_KEY_FILE = os.path.join(DATA_DIR, "data-go-kr.key")
HOLIDAY_DIR = os.path.join(DATA_DIR, "holidays")
ATTACHMENTS_DIR = os.path.join(DATA_DIR, "attachments")
LEGACY_JSON = os.path.join(DATA_DIR, "store.json")
BACKUP_DIR = os.path.join(DATA_DIR, "backups")
BACKUP_DAILY_DAYS = 90
KEY_PREFIX = "ai-groupware-"
MAX_BODY = 20 * 1024 * 1024
MAX_ATTACHMENT_BYTES = 5 * 1024 * 1024
ALLOWED_ATTACHMENT_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".pdf", ".txt"}
ALLOWED_ATTACHMENT_MIMES = {"image/jpeg", "image/png", "image/webp", "application/pdf", "text/plain"}
BLOCKED_PREFIXES = ("/data", "/server.py", "/ai_service.py", "/deploy", "/tests", "/docs", "/.")
PLAN_LIMITS = {"free": 30, "starter": 300, "growth": 1000, "pro": 3000}
QUOTA_FEATURES = ("ocr_draft", "extract_todo")
DEFAULT_MENU_ROLES = {
    "directory": ["master", "admin", "member"],
    "cost": ["master", "admin"],
    "sales": ["master", "admin", "member"],
    "meeting": ["master", "admin", "member"],
    "receipt": ["master", "admin", "member"],
    "approval": ["master", "admin", "member"],
    "finance": ["master", "admin"],
    "document": ["master", "admin", "member"],
}
STORE_KEY_MENU = {
    KEY_PREFIX + "cost-v1": "cost",
    KEY_PREFIX + "projects": "sales",
    KEY_PREFIX + "receipts": "receipt",
}
SESSION_COOKIE = "gw_session"
SESSION_DAYS = 30
PUBLIC_PATHS = ("/login.html", "/styles.css")
PUBLIC_PREFIXES = ("/fonts/",)
USERNAME_RE = re.compile(r"^[\w.\-@]{3,40}$")
MIN_PASSWORD = 8
INITIAL_PASSWORD = "1234"  # 가입 승인·비밀번호 초기화 때 정해지는 임시 비밀번호
PHONE_RE = re.compile(r"^[0-9+\-() ]{7,20}$")
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
MAX_PENDING_SIGNUPS = 100
MAX_FAILS = 5
FAIL_WINDOW = 300
fails = {}  # ip -> [실패 시각]
signup_hits = {}  # ip -> [가입 요청 시각]
reset_hits = {}  # ip -> [비밀번호 초기화 요청 시각]
SIGNUPS_PER_HOUR = 5
RESET_REQUESTS_PER_HOUR = 10
BIZ_PER_MINUTE = 30
HOLIDAY_TTL = 7 * 86400
HOLIDAY_URL = "https://apis.data.go.kr/B090041/openapi/service/SpcdeInfoService/getRestDeInfo"
BIZ_URL = "https://api.odcloud.kr/api/nts-businessman/v1/status"
BIZ_NO_RE = re.compile(r"^\d{10}$")

lock = threading.Lock()
biz_hits = {}  # ip -> [조회 시각]
holiday_locks = {}


def data_go_kr_key():
    """공공데이터포털 인증키. 환경 변수가 있으면 파일보다 우선한다."""
    env = os.environ.get("GW_DATA_GO_KR_KEY", "").strip()
    if env:
        return env
    try:
        with open(DATA_GO_KR_KEY_FILE, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def key_from_env():
    return bool(os.environ.get("GW_DATA_GO_KR_KEY", "").strip())


def save_data_go_kr_key(key):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(DATA_GO_KR_KEY_FILE, "w", encoding="utf-8") as f:
        f.write(key.strip() + "\n")
    try:
        os.chmod(DATA_GO_KR_KEY_FILE, 0o600)
    except OSError:
        pass


def hide_key(text, key):
    if not text or not key:
        return text or ""
    hidden = text.replace(key, "***").replace(quote(key, safe=""), "***")
    return hidden[:300]


def key_variants(key):
    """인코딩된 키와 디코딩된 키를 중복 없이 돌려준다."""
    opts = []
    if "%" in key:
        opts.append(key)
        plain = unquote(key)
        if plain != key:
            opts.append(quote(plain, safe=""))
    else:
        opts.append(quote(key, safe=""))
    out = []
    for item in opts:
        if item and item not in out:
            out.append(item)
    return out


def http_json(url, method="GET", payload=None, timeout=12):
    data = None
    headers = {"Accept": "application/json", "User-Agent": "ai-groupware"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            raw = res.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        if raw.lstrip().startswith("<"):
            raise RuntimeError("외부 API 오류 (%s)" % exc.code)
        try:
            parsed = json.loads(raw)
        except ValueError:
            raise RuntimeError("외부 API 오류 (%s)" % exc.code)
        if isinstance(parsed, dict):
            raise RuntimeError(str(parsed.get("msg") or parsed.get("message") or "외부 API 오류"))
        raise RuntimeError("외부 API 오류 (%s)" % exc.code)
    if raw.lstrip().startswith("<"):
        raise RuntimeError("외부 API가 JSON 대신 XML을 반환했습니다. 인증키(디코딩 키)와 API 활용 신청을 확인하세요.")
    return json.loads(raw)


def parse_holiday_items(body):
    """특일 정보 응답에서 공휴일(날짜, 이름) 목록을 뽑는다. 결과 코드가 00이 아니면 예외."""
    response = body.get("response") if isinstance(body, dict) else None
    header = (response or {}).get("header") or {}
    code = str(header.get("resultCode") or "")
    if code != "00":
        raise RuntimeError("%s %s" % (code or "??", header.get("resultMsg") or "공휴일 조회 실패"))
    items = ((response or {}).get("body") or {}).get("items") or {}
    item = items.get("item") if isinstance(items, dict) else None
    if not item:
        return []
    if isinstance(item, dict):
        item = [item]
    found = []
    for it in item:
        if str(it.get("isHoliday") or "Y") != "Y":
            continue
        loc = str(it.get("locdate") or "")
        if len(loc) == 8 and loc.isdigit():
            found.append(("%s-%s-%s" % (loc[:4], loc[4:6], loc[6:8]), str(it.get("dateName") or "공휴일")))
    return found


def fetch_holiday_month(year, month, key_token):
    query = "serviceKey=" + key_token + "&" + urlencode({
        "solYear": str(year),
        "solMonth": "%02d" % month,
        "numOfRows": "30",
        "_type": "json",
    })
    return parse_holiday_items(http_json(HOLIDAY_URL + "?" + query))


def fetch_holiday_year(year, key):
    variants = key_variants(key)
    chosen = variants[0]
    try:
        fetch_holiday_month(year, 1, chosen)
    except RuntimeError as exc:
        if len(variants) > 1 and ("30" in str(exc) or "SERVICE_KEY" in str(exc)):
            chosen = variants[1]
        else:
            raise
    days = {}

    def one(month):
        return fetch_holiday_month(year, month, chosen)

    with ThreadPoolExecutor(max_workers=4) as pool:
        for found in pool.map(one, range(1, 13)):
            for iso, name in found:
                if iso in days and name not in days[iso].split("·"):
                    days[iso] = days[iso] + "·" + name
                else:
                    days.setdefault(iso, name)
    return [{"date": iso, "name": days[iso]} for iso in sorted(days)]


def read_holiday_cache(year):
    path = os.path.join(HOLIDAY_DIR, "%d.json" % year)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("days"), list):
        return None
    return data


def holiday_year(year, key):
    """(days, error). 캐시가 신선하면 API를 호출하지 않는다."""
    with lock:
        if year not in holiday_locks:
            holiday_locks[year] = threading.Lock()
        year_lock = holiday_locks[year]
    with year_lock:
        cached = read_holiday_cache(year)
        if cached and time.time() - float(cached.get("fetched") or 0) < float(cached.get("ttl") or HOLIDAY_TTL):
            return cached["days"], ""
        if not key:
            return (cached["days"] if cached else []), ""
        try:
            days = fetch_holiday_year(year, key)
        except Exception as exc:
            if cached:
                return cached["days"], "공휴일 갱신에 실패해 저장된 목록을 사용합니다."
            return [], hide_key(str(exc), key)
        ttl = HOLIDAY_TTL if len(days) >= 8 else 86400
        os.makedirs(HOLIDAY_DIR, exist_ok=True)
        with open(os.path.join(HOLIDAY_DIR, "%d.json" % year), "w", encoding="utf-8") as f:
            json.dump({"fetched": time.time(), "ttl": ttl, "days": days}, f, ensure_ascii=False)
        return days, ""


def format_ymd(value):
    text = str(value or "")
    if len(text) == 8 and text.isdigit():
        return "%s-%s-%s" % (text[:4], text[4:6], text[6:8])
    return text


def lookup_business(b_no, key):
    last = None
    for token in key_variants(key):
        try:
            body = http_json(BIZ_URL + "?serviceKey=" + token, "POST", {"b_no": [b_no]})
        except Exception as exc:
            last = exc
            continue
        if not isinstance(body, dict) or "data" not in body:
            last = RuntimeError(str((body or {}).get("msg") or (body or {}).get("message") or "사업자 조회에 실패했습니다.") if isinstance(body, dict) else "사업자 조회에 실패했습니다.")
            continue
        row = (body.get("data") or [None])[0] or {}
        return {
            "b_no": row.get("b_no") or b_no,
            "statusCode": row.get("b_stt_cd") or "",
            "status": row.get("b_stt") or "",
            "taxType": row.get("tax_type") or "",
            "taxTypeCode": row.get("tax_type_cd") or "",
            "endDate": format_ymd(row.get("end_dt")),
        }
    raise RuntimeError(hide_key(str(last or "사업자 조회에 실패했습니다."), key))


def biz_rate_limited(ip):
    now = time.time()
    biz_hits[ip] = [t for t in biz_hits.get(ip, []) if now - t < 60]
    if len(biz_hits[ip]) >= BIZ_PER_MINUTE:
        return True
    biz_hits[ip].append(now)
    return False


def connect():
    os.makedirs(DATA_DIR, exist_ok=True)
    return sqlite3.connect(DB_PATH, timeout=10)


def init_db():
    """테이블을 만들고, DB가 비어 있으면 예전 data/store.json 내용을 한 번 옮겨 담는다."""
    with connect() as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, v INTEGER NOT NULL, value TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS users (member_id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE, "
                   "salt BLOB NOT NULL, hash BLOB NOT NULL)")
        # must_change=1: 초기 비밀번호 상태. 이 비밀번호로는 로그인되지 않고 새 비밀번호를 설정해야 한다
        if "must_change" not in [c[1] for c in db.execute("PRAGMA table_info(users)")]:
            db.execute("ALTER TABLE users ADD COLUMN must_change INTEGER NOT NULL DEFAULT 0")
        # 이전 방식(비밀번호 미설정, 빈 해시)으로 만든 계정은 초기 비밀번호 상태로 바꾼다
        for (member_id,) in db.execute("SELECT member_id FROM users WHERE length(hash) = 0").fetchall():
            salt = secrets.token_bytes(16)
            db.execute("UPDATE users SET salt = ?, hash = ?, must_change = 1 WHERE member_id = ?",
                       (salt, hash_password(INITIAL_PASSWORD, salt), member_id))
        db.execute("CREATE TABLE IF NOT EXISTS reset_requests (id INTEGER PRIMARY KEY AUTOINCREMENT, member_id TEXT NOT NULL, "
                   "created REAL NOT NULL, status TEXT NOT NULL DEFAULT 'pending')")
        db.execute("CREATE TABLE IF NOT EXISTS signups (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, phone TEXT NOT NULL, "
                   "email TEXT NOT NULL, created REAL NOT NULL, status TEXT NOT NULL DEFAULT 'pending')")
        if "username" not in [c[1] for c in db.execute("PRAGMA table_info(signups)")]:
            db.execute("ALTER TABLE signups ADD COLUMN username TEXT NOT NULL DEFAULT ''")
        db.execute("CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, member_id TEXT NOT NULL, expires REAL NOT NULL)")
        db.execute(
            "CREATE TABLE IF NOT EXISTS attachments ("
            "id TEXT PRIMARY KEY, original_name TEXT NOT NULL, stored_name TEXT NOT NULL, "
            "content_type TEXT NOT NULL, size_bytes INTEGER NOT NULL, sha256 TEXT NOT NULL, "
            "scope TEXT NOT NULL, uploaded_by TEXT NOT NULL, created_at REAL NOT NULL)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS ai_audit_logs ("
            "id TEXT PRIMARY KEY, created_at REAL NOT NULL, member_id TEXT NOT NULL, "
            "member_name TEXT NOT NULL, member_role TEXT NOT NULL, feature TEXT NOT NULL, "
            "provider TEXT NOT NULL, target_type TEXT NOT NULL DEFAULT '', target_id TEXT NOT NULL DEFAULT '', "
            "attachment_id TEXT NOT NULL DEFAULT '', input_summary TEXT NOT NULL DEFAULT '', "
            "suggested_json TEXT NOT NULL DEFAULT '{}', final_json TEXT NOT NULL DEFAULT '', "
            "edited_fields TEXT NOT NULL DEFAULT '[]', human_verified INTEGER NOT NULL DEFAULT 0, "
            "verified_by TEXT NOT NULL DEFAULT '', verified_at REAL, status TEXT NOT NULL DEFAULT 'suggested')"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS ai_settings ("
            "id INTEGER PRIMARY KEY CHECK (id = 1), plan TEXT NOT NULL DEFAULT 'starter', "
            "monthly_limit INTEGER NOT NULL DEFAULT 300, external_consent INTEGER NOT NULL DEFAULT 0, "
            "updated_at REAL NOT NULL)"
        )
        db.execute(
            "INSERT OR IGNORE INTO ai_settings (id, plan, monthly_limit, external_consent, updated_at) "
            "VALUES (1, 'starter', 300, 0, ?)",
            (time.time(),),
        )
        empty = db.execute("SELECT COUNT(*) FROM kv").fetchone()[0] == 0
        if empty and os.path.exists(LEGACY_JSON):
            with open(LEGACY_JSON, encoding="utf-8") as f:
                legacy = json.load(f)
            db.executemany("INSERT INTO kv (key, v, value) VALUES (?, ?, ?)",
                           [(k, e["v"], e["value"]) for k, e in legacy.items()])
            print("store.json -> %s: %d개 항목을 옮겼습니다" % (os.path.basename(DB_PATH), len(legacy)), flush=True)


def load_store():
    with connect() as db:
        return {k: {"v": v, "value": value} for k, v, value in db.execute("SELECT key, v, value FROM kv")}


def get_entry(key):
    with connect() as db:
        row = db.execute("SELECT v, value FROM kv WHERE key = ?", (key,)).fetchone()
    return {"v": row[0], "value": row[1]} if row else None


def put_entry(key, entry):
    backup_today()
    with connect() as db:
        db.execute("INSERT INTO kv (key, v, value) VALUES (?, ?, ?) "
                   "ON CONFLICT(key) DO UPDATE SET v = excluded.v, value = excluded.value",
                   (key, entry["v"], entry["value"]))


def delete_entry(key):
    backup_today()
    with connect() as db:
        db.execute("DELETE FROM kv WHERE key = ?", (key,))


def backup_today():
    """하루 첫 저장 직전에 전날까지의 상태를 보관한다."""
    if not os.path.exists(DB_PATH):
        return
    os.makedirs(BACKUP_DIR, exist_ok=True)
    target = os.path.join(BACKUP_DIR, "groupware-%s.db" % date.today().isoformat())
    if os.path.exists(target):
        return
    src = connect()
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    prune_backups()


def prune_backups():
    """최근 BACKUP_DAILY_DAYS일은 매일, 그 이전은 달마다 가장 이른 백업 하나만 영구 보관한다."""
    cutoff = (date.today() - timedelta(days=BACKUP_DAILY_DAYS)).isoformat()
    kept_months = set()
    for name in sorted(f for f in os.listdir(BACKUP_DIR) if f.startswith("groupware-") and f.endswith(".db")):
        day = name[len("groupware-"):-len(".db")]
        if day >= cutoff:
            continue
        month = day[:7]
        if month in kept_months:
            os.remove(os.path.join(BACKUP_DIR, name))
        else:
            kept_months.add(month)


# ---------- 계정 · 세션 ----------
def hash_password(password, salt):
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)


def has_users():
    with connect() as db:
        return db.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0


def find_user(username):
    """(member_id, username, salt, hash, must_change) 또는 None"""
    with connect() as db:
        return db.execute("SELECT member_id, username, salt, hash, must_change FROM users WHERE username = ?", (username,)).fetchone()


def digits(phone):
    return re.sub(r"\D", "", phone or "")


def set_user(member_id, username, password=None):
    """계정을 만들거나 바꾼다. password가 있으면 본인이 정한 비밀번호로 저장하고,
    없으면 아이디만 바꾼다(새 계정이면 초기 비밀번호로 만든다). 오류 메시지 또는 None을 돌려준다."""
    with connect() as db:
        dup = db.execute("SELECT member_id FROM users WHERE username = ?", (username,)).fetchone()
        if dup and dup[0] != member_id:
            return "이미 사용 중인 아이디입니다."
        row = db.execute("SELECT 1 FROM users WHERE member_id = ?", (member_id,)).fetchone()
        if row is None:
            initial = password is None
            salt = secrets.token_bytes(16)
            db.execute("INSERT INTO users (member_id, username, salt, hash, must_change) VALUES (?, ?, ?, ?, ?)",
                       (member_id, username, salt, hash_password(INITIAL_PASSWORD if initial else password, salt), 1 if initial else 0))
            return None
        db.execute("UPDATE users SET username = ? WHERE member_id = ?", (username, member_id))
        if password is not None:
            salt = secrets.token_bytes(16)
            db.execute("UPDATE users SET salt = ?, hash = ?, must_change = 0 WHERE member_id = ?",
                       (salt, hash_password(password, salt), member_id))
    return None


def reset_password(member_id):
    """비밀번호를 초기 비밀번호로 되돌린다. 본인이 로그인해서 새 비밀번호를 설정해야 한다."""
    with connect() as db:
        salt = secrets.token_bytes(16)
        db.execute("UPDATE users SET salt = ?, hash = ?, must_change = 1 WHERE member_id = ?",
                   (salt, hash_password(INITIAL_PASSWORD, salt), member_id))
        db.execute("DELETE FROM sessions WHERE member_id = ?", (member_id,))


def delete_user(member_id):
    with connect() as db:
        db.execute("DELETE FROM users WHERE member_id = ?", (member_id,))
        db.execute("DELETE FROM sessions WHERE member_id = ?", (member_id,))


def all_accounts():
    """회원 id -> {아이디, 초기 비밀번호 상태 여부}. 비밀번호 값은 어디에도 내보내지 않는다."""
    with connect() as db:
        return {m: {"username": u, "mustChange": bool(c)}
                for m, u, c in db.execute("SELECT member_id, username, must_change FROM users")}


def all_usernames():
    return {m: a["username"] for m, a in all_accounts().items()}


def verify(user, password):
    return user is not None and hmac.compare_digest(hash_password(password, user[2]), user[3])


# ---------- 가입 요청 ----------
def add_signup(name, phone, email, username):
    with connect() as db:
        db.execute("INSERT INTO signups (name, phone, email, created, username) VALUES (?, ?, ?, ?, ?)",
                   (name, phone, email, time.time(), username))


def pending_signups():
    with connect() as db:
        rows = db.execute("SELECT id, name, phone, email, created, username FROM signups WHERE status = 'pending' ORDER BY id").fetchall()
    return [{"id": r[0], "name": r[1], "phone": r[2], "email": r[3], "created": r[4], "username": r[5]} for r in rows]


def get_signup(signup_id):
    with connect() as db:
        return db.execute("SELECT id, name, phone, email, username FROM signups WHERE id = ? AND status = 'pending'", (signup_id,)).fetchone()


def finish_signup(signup_id, status):
    with connect() as db:
        db.execute("UPDATE signups SET status = ? WHERE id = ?", (status, signup_id))


# ---------- 비밀번호 초기화 요청 ----------
def add_reset_request(member_id):
    with connect() as db:
        if db.execute("SELECT 1 FROM reset_requests WHERE member_id = ? AND status = 'pending'", (member_id,)).fetchone():
            return
        db.execute("INSERT INTO reset_requests (member_id, created) VALUES (?, ?)", (member_id, time.time()))


def pending_resets():
    with connect() as db:
        rows = db.execute("SELECT r.id, r.member_id, r.created, u.username FROM reset_requests r "
                          "JOIN users u ON u.member_id = r.member_id WHERE r.status = 'pending' ORDER BY r.id").fetchall()
    out = []
    for rid, member_id, created, username in rows:
        member = member_of(member_id)
        if member and member.get("active") is not False:
            out.append({"id": rid, "memberId": member_id, "name": member.get("name", ""), "username": username,
                        "role": member.get("role"), "created": created})
    return out


def get_reset(reset_id):
    with connect() as db:
        return db.execute("SELECT id, member_id FROM reset_requests WHERE id = ? AND status = 'pending'", (reset_id,)).fetchone()


def finish_reset(reset_id, status):
    with connect() as db:
        db.execute("UPDATE reset_requests SET status = ? WHERE id = ?", (status, reset_id))


def can_manage(me, target):
    """마스터는 모든 회원, 관리자는 일반 회원의 계정만 관리한다."""
    return bool(me and target) and (me.get("role") == "master" or (me.get("role") == "admin" and target.get("role") == "member"))


def create_session(member_id):
    token = secrets.token_urlsafe(32)
    with connect() as db:
        db.execute("DELETE FROM sessions WHERE expires < ?", (time.time(),))
        db.execute("INSERT INTO sessions (token, member_id, expires) VALUES (?, ?, ?)",
                   (token, member_id, time.time() + SESSION_DAYS * 86400))
    return token


def drop_sessions(member_id, keep=None):
    with connect() as db:
        db.execute("DELETE FROM sessions WHERE member_id = ? AND token IS NOT ?", (member_id, keep))


def drop_session(token):
    with connect() as db:
        db.execute("DELETE FROM sessions WHERE token = ?", (token,))


def members_list():
    entry = get_entry(KEY_PREFIX + "members")
    try:
        return json.loads(entry["value"]) if entry else []
    except ValueError:
        return []


def member_of(member_id):
    for m in members_list():
        if m.get("id") == member_id:
            return m
    return None


def setup_key():
    pw = os.environ.get("GW_PASSWORD")
    if pw:
        return pw
    path = os.path.join(DATA_DIR, "password")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return f.read().strip() or None
    return None


def master_member_id():
    for m in members_list():
        if m.get("role") == "master" and m.get("active") is not False:
            return m["id"]
    return None


# 쓰기·읽기 권한이 필요한 데이터: 서버 측 RBAC 강제
MASTER_ONLY_KEYS = (KEY_PREFIX + "menu-permissions", KEY_PREFIX + "menu-order")
MEMBERS_KEY = KEY_PREFIX + "members"
PROFILE_PREFIX = KEY_PREFIX + "profile-"
RECEIPTS_KEY = KEY_PREFIX + "receipts"
PROJECTS_KEY = KEY_PREFIX + "projects"
COST_KEY = KEY_PREFIX + "cost-v1"


def get_menu_permissions():
    """서버 측 메뉴별 허용 등급 맵을 반환한다(마스터는 항상 포함)."""
    entry = get_entry(KEY_PREFIX + "menu-permissions")
    saved = {}
    if entry:
        try:
            parsed = json.loads(entry["value"])
            if isinstance(parsed, dict):
                saved = parsed
        except ValueError:
            saved = {}
    perms = {}
    all_roles = ("master", "admin", "member")
    for menu_id, default_roles in DEFAULT_MENU_ROLES.items():
        val = saved.get(menu_id)
        if isinstance(val, list):
            roles = list(val)
        elif val == "all":
            roles = list(all_roles)
        elif val == "admin":
            roles = ["master", "admin"]
        else:
            roles = list(default_roles)
        if "master" not in roles:
            roles.insert(0, "master")
        perms[menu_id] = [r for r in all_roles if r in roles]
    return perms


def can_access_menu(member_id, menu_id):
    me = member_of(member_id)
    if not me or me.get("active") is False:
        return False
    role = me.get("role")
    if role == "master":
        return True
    allowed = get_menu_permissions().get(menu_id)
    return allowed is None or role in allowed


def may_read(member_id, key):
    menu_id = STORE_KEY_MENU.get(key)
    if menu_id:
        return can_access_menu(member_id, menu_id)
    return True


def load_store_for(member_id):
    return {k: v for k, v in load_store().items() if may_read(member_id, k)}


def _json_list(raw):
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, list) else []
    except ValueError:
        return []


def _receipt_core(v):
    return (
        v.get("date"), v.get("kind"), v.get("account"), v.get("partner"),
        v.get("summary"), v.get("amount"), v.get("memo"), v.get("writer"),
        v.get("bizNo"), v.get("status"),
    )


def validate_receipts_write(me, new_value):
    """일반 회원의 전표 승인/반려·승인전표 수정·타인 전표 삭제를 서버에서 차단한다."""
    if me.get("role") in ("master", "admin"):
        return None
    try:
        new_list = json.loads(new_value)
    except ValueError:
        return "전표 데이터 형식이 올바르지 않습니다."
    if not isinstance(new_list, list):
        return "전표 데이터 형식이 올바르지 않습니다."
    old_entry = get_entry(RECEIPTS_KEY)
    old_list = _json_list(old_entry["value"] if old_entry else "")
    old_by_id = {str(v.get("id")): v for v in old_list if isinstance(v, dict) and v.get("id")}
    new_by_id = {str(v.get("id")): v for v in new_list if isinstance(v, dict) and v.get("id")}
    my_name = me.get("name", "")

    for oid, old_v in old_by_id.items():
        if oid not in new_by_id:
            if old_v.get("status") == "approved" or old_v.get("writer") != my_name:
                return "승인된 전표나 다른 사람의 전표는 마스터·관리자만 삭제할 수 있습니다."

    for nid, new_v in new_by_id.items():
        old_v = old_by_id.get(nid)
        if old_v is None:
            if new_v.get("status") not in (None, "", "pending"):
                return "일반 회원은 전표를 승인 또는 반려 상태로 등록할 수 없습니다."
        else:
            if new_v.get("status") != old_v.get("status"):
                return "전표 승인·반려는 마스터·관리자만 처리할 수 있습니다."
            if _receipt_core(new_v) != _receipt_core(old_v):
                if old_v.get("status") != "pending":
                    return "승인 또는 반려된 전표는 일반 회원이 수정할 수 없습니다."
                if old_v.get("writer") != my_name:
                    return "다른 사람이 작성한 전표는 수정할 수 없습니다."
    return None


def validate_projects_write(me, new_value):
    """일반 회원의 프로젝트 삭제를 서버에서 차단한다."""
    if me.get("role") in ("master", "admin"):
        return None
    try:
        new_list = json.loads(new_value)
    except ValueError:
        return "프로젝트 데이터 형식이 올바르지 않습니다."
    if not isinstance(new_list, list):
        return "프로젝트 데이터 형식이 올바르지 않습니다."
    old_entry = get_entry(PROJECTS_KEY)
    old_list = _json_list(old_entry["value"] if old_entry else "")
    old_ids = {str(p.get("id")) for p in old_list if isinstance(p, dict) and p.get("id")}
    new_ids = {str(p.get("id")) for p in new_list if isinstance(p, dict) and p.get("id")}
    if old_ids - new_ids:
        return "프로젝트 삭제는 마스터·관리자만 할 수 있습니다."
    return None


def check_write_permission(member_id, key, value):
    """(허용 여부, 거부 사유)를 돌려준다. value가 None이면 삭제 요청."""
    if key.startswith(PROFILE_PREFIX):
        if key == PROFILE_PREFIX + member_id:
            return True, ""
        return False, "본인의 회원정보만 수정할 수 있습니다."
    me = member_of(member_id) or {}
    role = me.get("role")
    if key in MASTER_ONLY_KEYS:
        return (role == "master", "" if role == "master" else "마스터만 이 설정을 변경할 수 있습니다.")
    if key == MEMBERS_KEY:
        return (role in ("master", "admin"), "" if role in ("master", "admin") else "회원 정보는 마스터·관리자만 수정할 수 있습니다.")
    menu_id = STORE_KEY_MENU.get(key)
    if menu_id:
        if not can_access_menu(member_id, menu_id):
            return False, "해당 메뉴에 대한 접근 권한이 없습니다."
        if value is None and role not in ("master", "admin"):
            return False, "업무 데이터 전체 삭제는 마스터·관리자만 할 수 있습니다."
        if value is not None and key == RECEIPTS_KEY:
            err = validate_receipts_write(me, value)
            if err:
                return False, err
        if value is not None and key == PROJECTS_KEY:
            err = validate_projects_write(me, value)
            if err:
                return False, err
    return True, ""


def may_write(member_id, key, value):
    """이 회원이 해당 키를 value로 바꿔도 되는지 (value는 삭제 시 None)."""
    ok, _ = check_write_permission(member_id, key, value)
    return ok


# ---------- 증빙 파일 저장소 · AI 설정 · 한도 · 감사 로그 ----------
def save_attachment(member_id, scope, filename, content_type, raw_bytes):
    if scope not in ("cost", "receipt"):
        raise ValueError("첨부 범위(scope)는 cost 또는 receipt여야 합니다.")
    if not raw_bytes:
        raise ValueError("빈 파일은 업로드할 수 없습니다.")
    if len(raw_bytes) > MAX_ATTACHMENT_BYTES:
        raise ValueError("파일 크기는 최대 5MB까지 허용됩니다.")
    original = os.path.basename(str(filename or "attachment")).strip() or "attachment"
    ext = os.path.splitext(original)[1].lower()
    ctype = (content_type or "").split(";")[0].strip().lower()
    if ext not in ALLOWED_ATTACHMENT_EXTS:
        raise ValueError("지원하지 않는 파일 형식입니다. (JPG, PNG, WEBP, PDF, TXT 허용)")
    if ctype and ctype not in ALLOWED_ATTACHMENT_MIMES and ctype != "application/octet-stream":
        raise ValueError("지원하지 않는 MIME 형식입니다.")
    if not ctype or ctype == "application/octet-stream":
        ctype = {
            ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
            ".webp": "image/webp", ".pdf": "application/pdf", ".txt": "text/plain",
        }.get(ext, "application/octet-stream")
    att_id = "att-" + date.today().strftime("%Y%m%d") + "-" + secrets.token_hex(6)
    stored_name = att_id + ext
    os.makedirs(ATTACHMENTS_DIR, exist_ok=True)
    with open(os.path.join(ATTACHMENTS_DIR, stored_name), "wb") as f:
        f.write(raw_bytes)
    sha = hashlib.sha256(raw_bytes).hexdigest()
    now = time.time()
    with connect() as db:
        db.execute(
            "INSERT INTO attachments (id, original_name, stored_name, content_type, size_bytes, sha256, scope, uploaded_by, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (att_id, original[:120], stored_name, ctype, len(raw_bytes), sha, scope, member_id, now),
        )
    return {
        "id": att_id,
        "filename": original[:120],
        "contentType": ctype,
        "sizeBytes": len(raw_bytes),
        "scope": scope,
        "url": "/api/attachments/" + att_id,
        "createdAt": now,
    }


def get_attachment(att_id):
    with connect() as db:
        row = db.execute(
            "SELECT id, original_name, stored_name, content_type, size_bytes, sha256, scope, uploaded_by, created_at "
            "FROM attachments WHERE id = ?",
            (att_id,),
        ).fetchone()
    if not row:
        return None
    return {
        "id": row[0], "filename": row[1], "storedName": row[2], "contentType": row[3],
        "sizeBytes": row[4], "sha256": row[5], "scope": row[6], "uploadedBy": row[7], "createdAt": row[8],
    }


def read_attachment_bytes(att):
    path = os.path.join(ATTACHMENTS_DIR, att["storedName"])
    with open(path, "rb") as f:
        return f.read()


def get_ai_settings():
    with connect() as db:
        row = db.execute("SELECT plan, monthly_limit, external_consent, updated_at FROM ai_settings WHERE id = 1").fetchone()
    if not row:
        return {"plan": "starter", "monthlyLimit": 300, "externalConsent": False, "updatedAt": 0}
    return {"plan": row[0], "monthlyLimit": int(row[1]), "externalConsent": bool(row[2]), "updatedAt": row[3]}


def update_ai_settings(plan=None, monthly_limit=None, external_consent=None):
    cur = get_ai_settings()
    next_plan = plan if plan in PLAN_LIMITS else cur["plan"]
    if monthly_limit is not None:
        next_limit = max(0, min(100000, int(monthly_limit)))
    elif plan in PLAN_LIMITS:
        next_limit = PLAN_LIMITS[plan]
    else:
        next_limit = cur["monthlyLimit"]
    next_consent = cur["externalConsent"] if external_consent is None else bool(external_consent)
    now = time.time()
    with connect() as db:
        db.execute(
            "UPDATE ai_settings SET plan = ?, monthly_limit = ?, external_consent = ?, updated_at = ? WHERE id = 1",
            (next_plan, next_limit, 1 if next_consent else 0, now),
        )
    return get_ai_settings()


def current_month_window():
    today = date.today()
    month_start = datetime(today.year, today.month, 1).timestamp()
    next_y = today.year + (1 if today.month == 12 else 0)
    next_m = 1 if today.month == 12 else today.month + 1
    reset_iso = "%04d-%02d-01" % (next_y, next_m)
    return "%04d-%02d" % (today.year, today.month), month_start, reset_iso


def ai_quota_status():
    settings = get_ai_settings()
    month_str, start_ts, reset_iso = current_month_window()
    placeholders = ",".join("?" for _ in QUOTA_FEATURES)
    with connect() as db:
        used = db.execute(
            "SELECT COUNT(*) FROM ai_audit_logs WHERE created_at >= ? AND feature IN (" + placeholders + ") AND status != 'blocked_quota'",
            (start_ts,) + QUOTA_FEATURES,
        ).fetchone()[0]
    limit = settings["monthlyLimit"]
    remaining = max(0, limit - used)
    pct = round(used / limit * 100, 1) if limit > 0 else 100.0
    has_api_key = bool(os.environ.get("GW_AI_API_KEY", "").strip())
    provider = "live" if (has_api_key and settings["externalConsent"]) else "mock"
    return {
        "plan": settings["plan"],
        "month": month_str,
        "used": used,
        "limit": limit,
        "remaining": remaining,
        "pct": pct,
        "resetAt": reset_iso,
        "warning80": limit > 0 and used >= int(limit * 0.8),
        "exceeded": limit <= 0 or used >= limit,
        "externalConsent": settings["externalConsent"],
        "hasApiKey": has_api_key,
        "provider": provider,
    }


def record_ai_audit(member_id, feature, provider, input_summary="", suggested=None,
                    target_type="", target_id="", attachment_id="", status="suggested"):
    me = member_of(member_id) or {}
    run_id = "airun-" + secrets.token_hex(6)
    now = time.time()
    with connect() as db:
        db.execute(
            "INSERT INTO ai_audit_logs (id, created_at, member_id, member_name, member_role, feature, provider, "
            "target_type, target_id, attachment_id, input_summary, suggested_json, status) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                run_id, now, member_id, str(me.get("name") or ""), str(me.get("role") or ""),
                feature, provider, target_type, target_id, attachment_id,
                ai_service.mask_pii(str(input_summary or ""))[:300],
                json.dumps(suggested or {}, ensure_ascii=False),
                status,
            ),
        )
    return run_id


def confirm_ai_audit(run_id, member_id, target_type, target_id, final_data):
    with connect() as db:
        row = db.execute(
            "SELECT member_id, suggested_json, status FROM ai_audit_logs WHERE id = ?",
            (run_id,),
        ).fetchone()
        if not row:
            return None
        try:
            suggested = json.loads(row[1] or "{}")
        except ValueError:
            suggested = {}
        final_dict = final_data if isinstance(final_data, dict) else {}
        compare_keys = ("date", "amount", "partner", "vendor", "bizNo", "summary", "item", "category", "account", "evidence", "kind", "text", "dueDate")
        edited = []
        for k in compare_keys:
            if k in final_dict:
                sv = suggested.get(k)
                if sv is None and k == "vendor":
                    sv = suggested.get("partner")
                if sv is None and k == "item":
                    sv = suggested.get("summary")
                if sv is not None and str(sv).strip() != str(final_dict.get(k) or "").strip():
                    edited.append(k)
        next_status = "edited_accepted" if edited else "accepted"
        now = time.time()
        db.execute(
            "UPDATE ai_audit_logs SET target_type = ?, target_id = ?, final_json = ?, edited_fields = ?, "
            "human_verified = 1, verified_by = ?, verified_at = ?, status = ? WHERE id = ?",
            (
                str(target_type or ""), str(target_id or ""),
                json.dumps(final_dict, ensure_ascii=False),
                json.dumps(edited, ensure_ascii=False),
                member_id, now, next_status, run_id,
            ),
        )
    return {"runId": run_id, "status": next_status, "editedFields": edited, "humanVerified": True, "verifiedBy": member_id, "verifiedAt": now}


def list_ai_audit(limit=50, feature=""):
    lim = max(1, min(200, int(limit or 50)))
    with connect() as db:
        if feature:
            rows = db.execute(
                "SELECT id, created_at, member_id, member_name, member_role, feature, provider, target_type, target_id, "
                "attachment_id, input_summary, edited_fields, human_verified, verified_by, verified_at, status, "
                "suggested_json, final_json "
                "FROM ai_audit_logs WHERE feature = ? ORDER BY created_at DESC LIMIT ?",
                (feature, lim),
            ).fetchall()
        else:
            rows = db.execute(
                "SELECT id, created_at, member_id, member_name, member_role, feature, provider, target_type, target_id, "
                "attachment_id, input_summary, edited_fields, human_verified, verified_by, verified_at, status, "
                "suggested_json, final_json "
                "FROM ai_audit_logs ORDER BY created_at DESC LIMIT ?",
                (lim,),
            ).fetchall()
        stats_row = db.execute(
            "SELECT COUNT(*), SUM(human_verified), "
            "SUM(CASE WHEN status = 'accepted' THEN 1 ELSE 0 END), "
            "SUM(CASE WHEN status = 'blocked_quota' THEN 1 ELSE 0 END) FROM ai_audit_logs"
        ).fetchone()
    members_by_id = {str(m.get("id")): m.get("name") or "" for m in members_list() if isinstance(m, dict)}
    logs = []
    for r in rows:
        try:
            edited = json.loads(r[11] or "[]")
        except ValueError:
            edited = []
        try:
            suggested_data = json.loads(r[16] or "{}")
            if not isinstance(suggested_data, dict):
                suggested_data = {}
        except ValueError:
            suggested_data = {}
        try:
            final_data = json.loads(r[17] or "{}") if r[17] else {}
            if not isinstance(final_data, dict):
                final_data = {}
        except ValueError:
            final_data = {}
        verified_by = r[13] or ""
        logs.append({
            "id": r[0], "createdAt": r[1], "memberId": r[2], "memberName": r[3], "memberRole": r[4],
            "feature": r[5], "provider": r[6], "targetType": r[7], "targetId": r[8],
            "attachmentId": r[9], "inputSummary": r[10], "editedFields": edited,
            "humanVerified": bool(r[12]), "verifiedBy": verified_by,
            "verifiedByName": members_by_id.get(str(verified_by), "") if verified_by else "",
            "verifiedAt": r[14], "status": r[15],
            "suggestedData": suggested_data, "finalData": final_data,
        })
    return {
        "logs": logs,
        "stats": {
            "totalRuns": int(stats_row[0] or 0),
            "verifiedCount": int(stats_row[1] or 0),
            "zeroEditCount": int(stats_row[2] or 0),
            "blockedQuotaCount": int(stats_row[3] or 0),
        },
        "quota": ai_quota_status(),
    }


def rate_limited(ip):
    now = time.time()
    fails[ip] = [t for t in fails.get(ip, []) if now - t < FAIL_WINDOW]
    return len(fails[ip]) >= MAX_FAILS


def check_credentials(username, password):
    """(오류 메시지 | None). 아이디 형식과 비밀번호 길이를 검사한다."""
    if not USERNAME_RE.match(username or ""):
        return "아이디는 3~40자의 글자·숫자와 . _ - @ 만 쓸 수 있습니다."
    if password is not None and len(password) < MIN_PASSWORD:
        return "비밀번호는 %d자 이상이어야 합니다." % MIN_PASSWORD
    return None


init_db()

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT, **kwargs)

    def log_message(self, fmt, *args):
        if self.path.startswith("/api/"):
            super().log_message(fmt, *args)

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    # ---------- 인증 ----------
    def token(self):
        cookie = SimpleCookie(self.headers.get("Cookie", ""))
        return cookie[SESSION_COOKIE].value if SESSION_COOKIE in cookie else None

    def current_member_id(self):
        """유효한 세션의 회원 id (비활성·삭제된 회원이면 None)."""
        token = self.token()
        if not token:
            return None
        with connect() as db:
            row = db.execute("SELECT member_id FROM sessions WHERE token = ? AND expires > ?", (token, time.time())).fetchone()
        if not row:
            return None
        member = member_of(row[0])
        if member is None or member.get("active") is False:
            return None
        return row[0]

    def is_public(self, path):
        return path in PUBLIC_PATHS or any(path.startswith(p) for p in PUBLIC_PREFIXES)

    def require_login(self):
        """로그인된 회원 id를 돌려준다. 아니면 응답을 보내고 None."""
        member_id = self.current_member_id()
        if member_id:
            return member_id
        path = urlsplit(self.path).path
        if path.endswith(".html") or path.endswith("/"):
            self.send_response(HTTPStatus.FOUND)
            self.send_header("Location", "/login.html?next=" + quote(self.path))
            self.send_header("Content-Length", "0")
            self.end_headers()
        else:
            self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "로그인이 필요합니다."})
        return None

    def set_cookie(self, token, max_age):
        self.send_header("Set-Cookie", "%s=%s; Path=/; HttpOnly; SameSite=Lax; Max-Age=%d" % (SESSION_COOKIE, token, max_age))

    def send_json(self, status, payload, token=None):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if token is not None:
            self.set_cookie(token, SESSION_DAYS * 86400 if token else 0)
        self.end_headers()
        self.wfile.write(body)

    def read_json(self, max_bytes=64 * 1024):
        length = int(self.headers.get("Content-Length") or 0)
        if length > max_bytes:
            return None
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def store_key(self):
        path = urlsplit(self.path).path
        if not path.startswith("/api/store/"):
            return None
        key = unquote(path[len("/api/store/"):])
        return key if key.startswith(KEY_PREFIX) else None

    @staticmethod
    def blocked(path):
        path = os.path.normpath(unquote(path)).replace("\\", "/")
        if path.startswith("/.") or path.endswith(".py"):
            return True
        return any(path == p or path.startswith(p + "/") for p in BLOCKED_PREFIXES if p != "/.")

    def holiday_span(self):
        qs = parse_qs(urlsplit(self.path).query)
        this_year = date.today().year
        try:
            start = int((qs.get("from") or [str(this_year)])[0])
            end = int((qs.get("to") or [str(start)])[0])
        except ValueError:
            start = end = this_year
        start = max(2000, min(2100, start))
        end = max(2000, min(2100, end))
        if end < start:
            start, end = end, start
        if end - start > 2:
            end = start + 2
        return range(start, end + 1)

    def send_holidays(self):
        key = data_go_kr_key()
        days = []
        errors = []
        for year in self.holiday_span():
            found, error = holiday_year(year, key)
            days.extend(found)
            if error and error not in errors:
                errors.append(error)
        self.send_json(HTTPStatus.OK, {
            "configured": bool(key),
            "days": days,
            "error": errors[0] if errors else "",
        })

    def send_integration_status(self, member_id):
        me = member_of(member_id) or {}
        key = data_go_kr_key()
        payload = {"configured": bool(key), "fromEnv": key_from_env()}
        if me.get("role") == "master" and key and not key_from_env():
            payload["hint"] = key[:4] + "…" + key[-4:] if len(key) > 12 else "설정됨"
        self.send_json(HTTPStatus.OK, payload)

    def handle_integration_key(self, body, member_id):
        me = member_of(member_id) or {}
        if me.get("role") != "master":
            return self.send_json(HTTPStatus.FORBIDDEN, {"error": "인증키는 마스터만 저장할 수 있습니다."})
        if key_from_env():
            return self.send_json(HTTPStatus.CONFLICT, {"error": "환경 변수 GW_DATA_GO_KR_KEY가 설정되어 있어 화면에서 바꿀 수 없습니다."})
        key = str(body.get("key") or "").strip()
        if len(key) < 10 or len(key) > 400 or any(ch.isspace() for ch in key):
            return self.send_json(HTTPStatus.BAD_REQUEST, {"error": "인증키 형식이 올바르지 않습니다."})
        save_data_go_kr_key(key)
        self.send_json(HTTPStatus.OK, {"ok": True, "configured": True})

    def handle_business(self, body, ip):
        if biz_rate_limited(ip):
            return self.send_json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "조회가 너무 많습니다. 잠시 후 다시 해 주세요."})
        key = data_go_kr_key()
        if not key:
            return self.send_json(HTTPStatus.SERVICE_UNAVAILABLE, {
                "configured": False,
                "error": "공공데이터포털 인증키가 없습니다.",
            })
        b_no = re.sub(r"\D", "", str(body.get("b_no") or ""))
        if not BIZ_NO_RE.match(b_no):
            return self.send_json(HTTPStatus.BAD_REQUEST, {"error": "사업자등록번호 10자리를 입력하세요."})
        try:
            found = lookup_business(b_no, key)
        except Exception as exc:
            return self.send_json(HTTPStatus.BAD_GATEWAY, {"error": hide_key(str(exc), key) or "사업자 조회에 실패했습니다."})
        self.send_json(HTTPStatus.OK, found)

    # ---------- GET / HEAD ----------
    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/status":
            return self.send_json(HTTPStatus.OK, {"setup": not has_users(), "keyRequired": bool(setup_key())})
        if self.blocked(path):
            return self.send_error(HTTPStatus.NOT_FOUND)
        if not self.is_public(path):
            member_id = self.require_login()
            if member_id is None:
                return
            if path == "/api/me":
                return self.send_json(HTTPStatus.OK, {"memberId": member_id, "username": all_usernames().get(member_id, "")})
            if path == "/api/store":
                return self.send_json(HTTPStatus.OK, load_store_for(member_id))
            if path == "/api/ai/status":
                return self.send_json(HTTPStatus.OK, ai_quota_status())
            if path == "/api/ai/audit":
                if (member_of(member_id) or {}).get("role") not in ("master", "admin"):
                    return self.send_json(HTTPStatus.FORBIDDEN, {"error": "AI 감사 로그는 마스터·관리자만 열람할 수 있습니다."})
                qs = parse_qs(urlsplit(self.path).query)
                lim = (qs.get("limit") or ["50"])[0]
                feat = (qs.get("feature") or [""])[0]
                return self.send_json(HTTPStatus.OK, list_ai_audit(limit=lim, feature=feat))
            if path.startswith("/api/attachments/"):
                att_id = unquote(path[len("/api/attachments/"):]).strip("/")
                return self.handle_attachment_get(att_id, member_id)
            if path == "/api/accounts":
                me = member_of(member_id)
                if me.get("role") not in ("master", "admin"):
                    return self.send_json(HTTPStatus.FORBIDDEN, {"error": "권한이 없습니다."})
                return self.send_json(HTTPStatus.OK, all_accounts())
            if path == "/api/reset-requests":
                me = member_of(member_id)
                if (me or {}).get("role") not in ("master", "admin"):
                    return self.send_json(HTTPStatus.FORBIDDEN, {"error": "권한이 없습니다."})
                return self.send_json(HTTPStatus.OK, [r for r in pending_resets() if can_manage(me, {"role": r["role"]}) and r["memberId"] != member_id])
            if path == "/api/signups":
                if (member_of(member_id) or {}).get("role") not in ("master", "admin"):
                    return self.send_json(HTTPStatus.FORBIDDEN, {"error": "권한이 없습니다."})
                return self.send_json(HTTPStatus.OK, pending_signups())
            if path == "/api/holidays":
                return self.send_holidays()
            if path == "/api/integrations":
                return self.send_integration_status(member_id)
        return super().do_GET()

    def do_HEAD(self):
        path = urlsplit(self.path).path
        if self.blocked(path):
            return self.send_error(HTTPStatus.NOT_FOUND)
        if not self.is_public(path) and self.require_login() is None:
            return
        super().do_HEAD()

    def handle_attachment_get(self, att_id, member_id):
        att = get_attachment(att_id)
        if not att:
            return self.send_json(HTTPStatus.NOT_FOUND, {"error": "첨부파일을 찾을 수 없습니다."})
        if not can_access_menu(member_id, att["scope"]):
            return self.send_json(HTTPStatus.FORBIDDEN, {"error": "이 첨부파일을 열람할 권한이 없습니다."})
        try:
            raw = read_attachment_bytes(att)
        except OSError:
            return self.send_json(HTTPStatus.NOT_FOUND, {"error": "첨부파일 원본이 없습니다."})
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", att["contentType"])
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Disposition", "inline; filename*=UTF-8''" + quote(att["filename"]))
        self.end_headers()
        self.wfile.write(raw)

    def handle_attachment_upload(self, body, member_id):
        scope = str(body.get("scope") or "receipt").strip()
        if scope not in ("cost", "receipt"):
            return self.send_json(HTTPStatus.BAD_REQUEST, {"error": "첨부 범위는 cost 또는 receipt여야 합니다."})
        if not can_access_menu(member_id, scope):
            return self.send_json(HTTPStatus.FORBIDDEN, {"error": "해당 메뉴에 첨부파일을 올릴 권한이 없습니다."})
        b64 = str(body.get("dataBase64") or "").strip()
        if "," in b64 and b64.startswith("data:"):
            b64 = b64.split(",", 1)[1]
        try:
            raw = base64.b64decode(b64, validate=True)
        except (ValueError, TypeError):
            return self.send_json(HTTPStatus.BAD_REQUEST, {"error": "파일 인코딩이 올바르지 않습니다."})
        try:
            meta = save_attachment(member_id, scope, body.get("filename"), body.get("contentType"), raw)
        except ValueError as exc:
            return self.send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        return self.send_json(HTTPStatus.OK, meta)

    def handle_ai_ocr_draft(self, body, member_id):
        scope = str(body.get("scope") or "receipt").strip()
        if scope not in ("cost", "receipt"):
            return self.send_json(HTTPStatus.BAD_REQUEST, {"error": "추출 범위는 cost 또는 receipt여야 합니다."})
        if not can_access_menu(member_id, scope):
            return self.send_json(HTTPStatus.FORBIDDEN, {"error": "해당 메뉴에 접근할 권한이 없습니다."})
        quota = ai_quota_status()
        if quota["exceeded"]:
            record_ai_audit(member_id, "ocr_draft", quota["provider"], input_summary=str(body.get("filename") or body.get("attachmentId") or ""), status="blocked_quota")
            return self.send_json(HTTPStatus.TOO_MANY_REQUESTS, {
                "error": "이번 달 AI 호출 한도(%d회)를 모두 사용했습니다. 다음 달 %s에 초기화됩니다. 파일 첨부와 수기 입력은 계속 이용할 수 있습니다." % (quota["limit"], quota["resetAt"]),
                "quota": quota,
            })

        att_meta = None
        if body.get("attachmentId"):
            att_meta = get_attachment(str(body.get("attachmentId")))
            if not att_meta:
                return self.send_json(HTTPStatus.NOT_FOUND, {"error": "첨부파일을 찾을 수 없습니다."})
            if not can_access_menu(member_id, att_meta["scope"]):
                return self.send_json(HTTPStatus.FORBIDDEN, {"error": "이 첨부파일에 접근할 권한이 없습니다."})
            try:
                raw = read_attachment_bytes(att_meta)
            except OSError:
                return self.send_json(HTTPStatus.NOT_FOUND, {"error": "첨부파일 원본을 읽을 수 없습니다."})
            filename, content_type = att_meta["filename"], att_meta["contentType"]
        else:
            b64 = str(body.get("dataBase64") or "").strip()
            if "," in b64 and b64.startswith("data:"):
                b64 = b64.split(",", 1)[1]
            try:
                raw = base64.b64decode(b64, validate=True)
            except (ValueError, TypeError):
                return self.send_json(HTTPStatus.BAD_REQUEST, {"error": "파일 인코딩이 올바르지 않습니다."})
            try:
                att_meta = save_attachment(member_id, scope, body.get("filename"), body.get("contentType"), raw)
            except ValueError as exc:
                return self.send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            filename, content_type = att_meta["filename"], att_meta["contentType"]

        settings = get_ai_settings()
        extractor = ai_service.get_document_extractor(external_consent=settings["externalConsent"])
        try:
            draft = extractor.extract(filename, raw, content_type, scope=scope)
        except Exception as exc:
            return self.send_json(HTTPStatus.BAD_GATEWAY, {"error": "AI 초안 추출에 실패했습니다: " + str(exc)[:160]})

        biz_check = None
        biz_no = re.sub(r"\D", "", str(draft.get("bizNo") or ""))
        gov_key = data_go_kr_key()
        if BIZ_NO_RE.match(biz_no) and gov_key:
            try:
                biz_check = lookup_business(biz_no, gov_key)
            except Exception:
                biz_check = None

        run_id = record_ai_audit(
            member_id, "ocr_draft", draft.get("provider", "mock"),
            input_summary="scope=%s file=%s" % (scope, filename),
            suggested=draft,
            target_type="expense" if scope == "cost" else "voucher",
            attachment_id=att_meta["id"],
            status="suggested",
        )
        return self.send_json(HTTPStatus.OK, {
            "aiRunId": run_id,
            "attachmentId": att_meta["id"],
            "attachmentName": filename,
            "attachmentUrl": "/api/attachments/" + att_meta["id"],
            "provider": draft.get("provider", "mock"),
            "isMock": bool(draft.get("isMock", True)),
            "draft": draft,
            "bizCheck": biz_check,
            "quota": ai_quota_status(),
        })

    def handle_ai_precheck(self, body, member_id):
        scope = str(body.get("scope") or "all").strip()
        if scope not in ("all", "receipt", "cost"):
            scope = "all"
        can_receipt = can_access_menu(member_id, "receipt")
        can_cost = can_access_menu(member_id, "cost")
        if scope == "cost" and not can_cost:
            return self.send_json(HTTPStatus.FORBIDDEN, {"error": "비용관리 점검 권한이 없습니다."})
        if scope == "receipt" and not can_receipt:
            return self.send_json(HTTPStatus.FORBIDDEN, {"error": "전표관리 점검 권한이 없습니다."})

        receipts = []
        if can_receipt and scope in ("all", "receipt"):
            entry = get_entry(RECEIPTS_KEY)
            receipts = _json_list(entry["value"] if entry else "")
        cost_data = None
        if can_cost and scope in ("all", "cost"):
            entry = get_entry(COST_KEY)
            if entry:
                try:
                    cost_data = json.loads(entry["value"])
                except ValueError:
                    cost_data = None
        result = ai_service.run_precheck(
            receipts=receipts,
            cost_data=cost_data,
            can_access_cost=can_cost,
            scope=scope,
            draft=body.get("draft") if isinstance(body.get("draft"), dict) else None,
        )
        checked_scopes = []
        if can_receipt and scope in ("all", "receipt"):
            checked_scopes.append("receipt")
        if can_cost and scope in ("all", "cost"):
            checked_scopes.append("cost")
        result["checkedScopes"] = checked_scopes
        return self.send_json(HTTPStatus.OK, result)

    def handle_ai_extract_todo(self, body, member_id):
        text = str(body.get("text") or "").strip()
        if not text:
            return self.send_json(HTTPStatus.BAD_REQUEST, {"error": "추출할 텍스트를 입력하세요."})
        quota = ai_quota_status()
        if quota["exceeded"]:
            record_ai_audit(member_id, "extract_todo", quota["provider"], input_summary=text[:120], status="blocked_quota")
            return self.send_json(HTTPStatus.TOO_MANY_REQUESTS, {
                "error": "이번 달 AI 호출 한도(%d회)를 모두 사용했습니다. 수기로 할 일을 추가할 수 있습니다." % quota["limit"],
                "quota": quota,
            })
        today = date.today()
        holiday_days = []
        for y in (today.year, today.year + 1):
            cached = read_holiday_cache(y)
            if cached and isinstance(cached.get("days"), list):
                holiday_days.extend(cached["days"])
        active = [m for m in members_list() if m.get("active") is not False]
        draft = ai_service.extract_todo_draft(
            text=text,
            active_members=active,
            holiday_days=holiday_days,
            today_str=str(body.get("today") or today.isoformat()),
            requester=str(body.get("requester") or ""),
        )
        run_id = record_ai_audit(
            member_id, "extract_todo", draft.get("provider", "mock"),
            input_summary=text[:160],
            suggested=draft,
            target_type="todo",
            status="suggested",
        )
        return self.send_json(HTTPStatus.OK, {"aiRunId": run_id, "draft": draft, "quota": ai_quota_status()})

    def handle_ai_settings_update(self, body, member_id):
        if (member_of(member_id) or {}).get("role") != "master":
            return self.send_json(HTTPStatus.FORBIDDEN, {"error": "구독 플랜과 AI 정책은 마스터만 변경할 수 있습니다."})
        plan = body.get("plan")
        if plan is not None and plan not in PLAN_LIMITS:
            return self.send_json(HTTPStatus.BAD_REQUEST, {"error": "지원하지 않는 플랜입니다."})
        limit = body.get("monthlyLimit")
        if limit is not None:
            try:
                limit = int(limit)
            except (TypeError, ValueError):
                return self.send_json(HTTPStatus.BAD_REQUEST, {"error": "월 한도는 숫자로 입력해 주세요."})
        consent = body.get("externalConsent")
        update_ai_settings(plan=plan, monthly_limit=limit, external_consent=consent)
        return self.send_json(HTTPStatus.OK, {"ok": True, "quota": ai_quota_status()})

    # ---------- POST: 로그인 · 로그아웃 · 최초 설정 · AI ----------
    def do_POST(self):
        path = urlsplit(self.path).path
        ip = self.client_address[0]
        max_bytes = 8 * 1024 * 1024 if path in ("/api/attachments", "/api/ai/ocr-draft") else 64 * 1024
        body = self.read_json(max_bytes=max_bytes)
        if body is None:
            return self.send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "요청 크기가 허용 한도를 초과했습니다."})
        if path == "/api/attachments":
            member_id = self.require_login()
            if member_id is None:
                return
            return self.handle_attachment_upload(body, member_id)
        if path == "/api/ai/ocr-draft":
            member_id = self.require_login()
            if member_id is None:
                return
            return self.handle_ai_ocr_draft(body, member_id)
        if path == "/api/ai/precheck":
            member_id = self.require_login()
            if member_id is None:
                return
            return self.handle_ai_precheck(body, member_id)
        if path == "/api/ai/extract-todo":
            member_id = self.require_login()
            if member_id is None:
                return
            return self.handle_ai_extract_todo(body, member_id)
        if path == "/api/ai/settings":
            member_id = self.require_login()
            if member_id is None:
                return
            return self.handle_ai_settings_update(body, member_id)
        if path.startswith("/api/ai/audit/") and path.endswith("/confirm"):
            member_id = self.require_login()
            if member_id is None:
                return
            parts = path.split("/")
            if len(parts) != 6:
                return self.send_error(HTTPStatus.NOT_FOUND)
            confirmed = confirm_ai_audit(parts[4], member_id, body.get("targetType"), body.get("targetId"), body.get("finalData"))
            if not confirmed:
                return self.send_json(HTTPStatus.NOT_FOUND, {"error": "AI 감사 로그를 찾을 수 없습니다."})
            return self.send_json(HTTPStatus.OK, confirmed)
        if path == "/api/business/status":
            if self.require_login() is None:
                return
            return self.handle_business(body, ip)
        if path == "/api/integrations/key":
            member_id = self.require_login()
            if member_id is None:
                return
            return self.handle_integration_key(body, member_id)
        if path == "/api/login":
            if rate_limited(ip):
                return self.send_json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "시도가 너무 많습니다. 잠시 후 다시 해 주세요."})
            user = find_user(str(body.get("username", "")).strip())
            password = str(body.get("password", ""))
            member = member_of(user[0]) if user else None
            if user is None:
                hash_password(password, b"\0" * 16)  # 아이디 존재 여부가 응답 시간으로 드러나지 않게
            ok = verify(user, password)
            if not ok or member is None or member.get("active") is False:
                fails.setdefault(ip, []).append(time.time())
                return self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "아이디 또는 비밀번호가 맞지 않습니다."})
            fails.pop(ip, None)  # 맞게 입력하면 실패 횟수를 지운다
            if user[4]:
                # 초기 비밀번호로 로그인한 경우: 로그인시키지 않고 새 비밀번호 설정 화면으로 보낸다
                return self.send_json(HTTPStatus.OK, {"mustChange": True})
            return self.send_json(HTTPStatus.OK, {"ok": True}, create_session(user[0]))
        if path == "/api/setup":
            if has_users():
                return self.send_json(HTTPStatus.CONFLICT, {"error": "이미 설정되었습니다."})
            if rate_limited(ip):
                return self.send_json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "시도가 너무 많습니다. 잠시 후 다시 해 주세요."})
            key = setup_key()
            if key and not hmac.compare_digest(str(body.get("key", "")).encode(), key.encode()):
                fails.setdefault(ip, []).append(time.time())
                return self.send_json(HTTPStatus.FORBIDDEN, {"error": "설정 키가 맞지 않습니다."})
            username, password = str(body.get("username", "")).strip(), str(body.get("password", ""))
            error = check_credentials(username, password)
            if error:
                return self.send_json(HTTPStatus.BAD_REQUEST, {"error": error})
            with lock:
                member_id = master_member_id()
                if member_id is None and get_entry(KEY_PREFIX + "members") is None:
                    # 데이터가 전혀 없는 새 설치: 설정하는 사람이 첫 마스터 회원이 된다
                    member_id = "m-" + secrets.token_hex(4)
                    first = [{"id": member_id, "name": username, "title": "", "role": "master", "active": True,
                              "createdAt": int(time.time() * 1000)}]
                    put_entry(KEY_PREFIX + "members", {"v": 1, "value": json.dumps(first, ensure_ascii=False)})
                if member_id is None:
                    return self.send_json(HTTPStatus.BAD_REQUEST, {"error": "활성 마스터 회원이 없습니다. 데이터를 확인해 주세요."})
                error = set_user(member_id, username, password)
            if error:
                return self.send_json(HTTPStatus.BAD_REQUEST, {"error": error})
            return self.send_json(HTTPStatus.OK, {"ok": True}, create_session(member_id))
        if path == "/api/signup":
            now = time.time()
            signup_hits[ip] = [t for t in signup_hits.get(ip, []) if now - t < 3600]
            if len(signup_hits[ip]) >= SIGNUPS_PER_HOUR:
                return self.send_json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "요청이 너무 많습니다. 잠시 후 다시 해 주세요."})
            name = str(body.get("name", "")).strip()
            phone = str(body.get("phone", "")).strip()
            email = str(body.get("email", "")).strip()
            username = str(body.get("username", "")).strip()
            error = None
            if not 1 <= len(name) <= 20:
                error = "이름을 1~20자로 입력해 주세요."
            elif not PHONE_RE.match(phone) or len(digits(phone)) < 8:
                error = "전화번호를 올바르게 입력해 주세요."
            elif not EMAIL_RE.match(email) or len(email) > 80:
                error = "이메일 형식이 올바르지 않습니다."
            elif check_credentials(username, None):
                error = check_credentials(username, None)
            elif find_user(username) or any(r["username"].lower() == username.lower() for r in pending_signups()):
                error = "이미 사용 중이거나 요청된 아이디입니다. 다른 아이디를 입력해 주세요."
            elif len(pending_signups()) >= MAX_PENDING_SIGNUPS:
                error = "가입 요청이 너무 많이 쌓여 있습니다. 관리자에게 문의해 주세요."
            elif any(digits(r["phone"]) == digits(phone) for r in pending_signups()):
                error = "이미 같은 전화번호로 요청되어 있습니다. 관리자의 승인을 기다려 주세요."
            if error:
                return self.send_json(HTTPStatus.BAD_REQUEST, {"error": error})
            signup_hits[ip].append(now)
            add_signup(name, phone, email, username)
            return self.send_json(HTTPStatus.OK, {"ok": True})
        if path == "/api/create-password":
            # 초기 비밀번호(1234)를 아는 본인이 새 비밀번호를 정한다
            if rate_limited(ip):
                return self.send_json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "시도가 너무 많습니다. 잠시 후 다시 해 주세요."})
            user = find_user(str(body.get("username", "")).strip())
            member = member_of(user[0]) if user else None
            if user is None:
                hash_password("x", b"\0" * 16)
            if user is None or not user[4] or not verify(user, str(body.get("current", ""))) or member is None or member.get("active") is False:
                fails.setdefault(ip, []).append(time.time())
                return self.send_json(HTTPStatus.FORBIDDEN, {"error": "초기 비밀번호가 맞지 않거나, 이미 비밀번호가 설정되어 있습니다."})
            password = str(body.get("password", ""))
            error = check_credentials(user[1], password)
            if not error and password == INITIAL_PASSWORD:
                error = "초기 비밀번호와 다른 비밀번호를 입력해 주세요."
            if error:
                return self.send_json(HTTPStatus.BAD_REQUEST, {"error": error})
            with lock:
                set_user(user[0], user[1], password)
            return self.send_json(HTTPStatus.OK, {"ok": True}, create_session(user[0]))
        if path == "/api/reset-request":
            # 이름과 아이디가 모두 맞는 계정만 접수하되, 맞는지 여부는 응답으로 알려 주지 않는다(계정 존재 여부 노출 방지)
            now = time.time()
            reset_hits[ip] = [t for t in reset_hits.get(ip, []) if now - t < 3600]
            if len(reset_hits[ip]) >= RESET_REQUESTS_PER_HOUR:
                return self.send_json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "요청이 너무 많습니다. 잠시 후 다시 해 주세요."})
            name = str(body.get("name", "")).strip()
            username = str(body.get("username", "")).strip()
            if not name or not username:
                return self.send_json(HTTPStatus.BAD_REQUEST, {"error": "이름과 아이디를 입력해 주세요."})
            reset_hits[ip].append(now)
            user = find_user(username)
            member = member_of(user[0]) if user else None
            if member and member.get("active") is not False and member.get("name") == name:
                add_reset_request(user[0])
            return self.send_json(HTTPStatus.OK, {"ok": True})
        if path.startswith("/api/reset-requests/"):
            return self.handle_reset_action(path)
        if path.startswith("/api/signups/"):
            return self.handle_signup_action(path, body)
        if path.startswith("/api/accounts/") and path.endswith("/reset"):
            found = self.account_target()
            if not found:
                return
            me, target_id = found
            if target_id == self.current_member_id():
                return self.send_json(HTTPStatus.BAD_REQUEST, {"error": "본인 비밀번호는 내 계정 메뉴의 '비밀번호 변경'으로 바꿔 주세요."})
            account = all_accounts().get(target_id)
            if not account:
                return self.send_json(HTTPStatus.NOT_FOUND, {"error": "로그인 계정이 없습니다."})
            with lock:
                reset_password(target_id)
            return self.send_json(HTTPStatus.OK, {"ok": True})
        if path == "/api/logout":
            if self.token():
                drop_session(self.token())
            return self.send_json(HTTPStatus.OK, {"ok": True}, "")
        if path == "/api/password":
            member_id = self.require_login()
            if member_id is None:
                return
            user = find_user(all_usernames().get(member_id, ""))
            if rate_limited(ip) or not verify(user, str(body.get("current", ""))):
                fails.setdefault(ip, []).append(time.time())
                return self.send_json(HTTPStatus.FORBIDDEN, {"error": "현재 비밀번호가 맞지 않습니다."})
            new = str(body.get("password", ""))
            error = check_credentials(user[1], new)
            if error:
                return self.send_json(HTTPStatus.BAD_REQUEST, {"error": error})
            with lock:
                set_user(member_id, user[1], new)
                drop_sessions(member_id, keep=self.token())
            return self.send_json(HTTPStatus.OK, {"ok": True})
        self.send_error(HTTPStatus.NOT_FOUND)

    # ---------- 계정 관리 (마스터·관리자) ----------
    def account_target(self):
        """(요청자 회원, 대상 회원 id) 또는 응답을 보내고 None."""
        member_id = self.require_login()
        if member_id is None:
            return None
        path = urlsplit(self.path).path
        if not path.startswith("/api/accounts/"):
            self.send_error(HTTPStatus.NOT_FOUND)
            return None
        target_id = unquote(path[len("/api/accounts/"):])
        if target_id.endswith("/reset"):
            target_id = target_id[:-len("/reset")]
        me, target = member_of(member_id), member_of(target_id)
        if target is None:
            self.send_json(HTTPStatus.NOT_FOUND, {"error": "회원을 찾을 수 없습니다."})
            return None
        # 마스터는 모두, 관리자는 일반 회원만 (본인 계정은 /api/password · 아래 아이디 변경만)
        allowed = me.get("role") == "master" or (me.get("role") == "admin" and target.get("role") == "member")
        if not allowed:
            self.send_json(HTTPStatus.FORBIDDEN, {"error": "이 회원의 계정을 관리할 권한이 없습니다."})
            return None
        return me, target_id

    def do_PATCH(self):
        found = self.account_target()
        if not found:
            return
        _, target_id = found
        body = self.read_json()
        username = str(body.get("username", "")).strip()
        error = check_credentials(username, None)
        if error:
            return self.send_json(HTTPStatus.BAD_REQUEST, {"error": error})
        with lock:
            error = set_user(target_id, username)
        if error:
            return self.send_json(HTTPStatus.BAD_REQUEST, {"error": error})
        self.send_json(HTTPStatus.OK, {"ok": True})

    def handle_reset_action(self, path):
        """POST /api/reset-requests/<id>/approve | reject  (마스터·관리자) — 승인하면 초기 비밀번호(1234)로 되돌린다"""
        member_id = self.require_login()
        if member_id is None:
            return
        me = member_of(member_id)
        if (me or {}).get("role") not in ("master", "admin"):
            return self.send_json(HTTPStatus.FORBIDDEN, {"error": "권한이 없습니다."})
        parts = path.split("/")  # ['', 'api', 'reset-requests', '<id>', 'approve']
        if len(parts) != 5 or not parts[3].isdigit() or parts[4] not in ("approve", "reject"):
            return self.send_error(HTTPStatus.NOT_FOUND)
        req = get_reset(int(parts[3]))
        if req is None:
            return self.send_json(HTTPStatus.NOT_FOUND, {"error": "이미 처리되었거나 없는 요청입니다."})
        if req[1] == member_id or not can_manage(me, member_of(req[1])):
            return self.send_json(HTTPStatus.FORBIDDEN, {"error": "이 회원의 비밀번호를 초기화할 권한이 없습니다."})
        with lock:
            if parts[4] == "approve":
                reset_password(req[1])
            finish_reset(req[0], "approved" if parts[4] == "approve" else "rejected")
        self.send_json(HTTPStatus.OK, {"ok": True})

    def handle_signup_action(self, path, body):
        """POST /api/signups/<id>/approve | reject  (마스터·관리자)"""
        member_id = self.require_login()
        if member_id is None:
            return
        if (member_of(member_id) or {}).get("role") not in ("master", "admin"):
            return self.send_json(HTTPStatus.FORBIDDEN, {"error": "권한이 없습니다."})
        parts = path.split("/")  # ['', 'api', 'signups', '<id>', 'approve']
        if len(parts) != 5 or not parts[3].isdigit() or parts[4] not in ("approve", "reject"):
            return self.send_error(HTTPStatus.NOT_FOUND)
        req = get_signup(int(parts[3]))
        if req is None:
            return self.send_json(HTTPStatus.NOT_FOUND, {"error": "이미 처리되었거나 없는 요청입니다."})
        if parts[4] == "reject":
            finish_signup(req[0], "rejected")
            return self.send_json(HTTPStatus.OK, {"ok": True})
        name = str(body.get("name") or req[1]).strip()
        title = str(body.get("title", "")).strip()[:20]
        username = str(body.get("username") or req[4] or "").strip()
        error = check_credentials(username, None)
        if not error and not 1 <= len(name) <= 20:
            error = "이름을 1~20자로 입력해 주세요."
        if error:
            return self.send_json(HTTPStatus.BAD_REQUEST, {"error": error})
        with lock:
            members = members_list()
            if any(m.get("name") == name for m in members):
                return self.send_json(HTTPStatus.CONFLICT, {"error": "같은 이름의 회원이 이미 있습니다. 이름을 구분해서 입력해 주세요."})
            if find_user(username):
                return self.send_json(HTTPStatus.CONFLICT, {"error": "이미 사용 중인 아이디입니다."})
            new_id = "m-" + secrets.token_hex(4)
            members.append({"id": new_id, "name": name, "title": title, "role": "member", "active": True,
                            "createdAt": int(time.time() * 1000)})
            current = get_entry(MEMBERS_KEY)
            put_entry(MEMBERS_KEY, {"v": (current["v"] if current else 0) + 1, "value": json.dumps(members, ensure_ascii=False)})
            put_entry(PROFILE_PREFIX + new_id, {"v": 1, "value": json.dumps(
                {"phone": req[2], "email": req[3], "address": "", "emergency": "", "updatedAt": int(time.time() * 1000)}, ensure_ascii=False)})
            set_user(new_id, username)
            finish_signup(req[0], "approved")
        self.send_json(HTTPStatus.OK, {"ok": True, "memberId": new_id})

    def do_PUT(self):
        key = self.store_key()
        if key is None:
            return self.send_error(HTTPStatus.NOT_FOUND)
        member_id = self.require_login()
        if member_id is None:
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            return self.send_error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        value = self.rfile.read(length).decode("utf-8")
        allowed, reason = check_write_permission(member_id, key, value)
        if not allowed:
            return self.send_json(HTTPStatus.FORBIDDEN, {"error": reason or "이 정보를 수정할 권한이 없습니다."})
        base = self.headers.get("X-Base-Version")
        with lock:
            current = get_entry(key)
            current_v = current["v"] if current else 0
            if base is not None and base != "" and int(base) != current_v:
                return self.send_json(HTTPStatus.CONFLICT, {"key": key, "entry": current})
            entry = {"v": current_v + 1, "value": value}
            put_entry(key, entry)
        self.send_json(HTTPStatus.OK, entry)

    def do_DELETE(self):
        path = urlsplit(self.path).path
        if path.startswith("/api/accounts/"):
            found = self.account_target()
            if not found:
                return
            me, target_id = found
            if target_id == self.current_member_id():
                return self.send_json(HTTPStatus.BAD_REQUEST, {"error": "본인 계정은 삭제할 수 없습니다."})
            with lock:
                delete_user(target_id)
            return self.send_json(HTTPStatus.OK, {"ok": True})
        key = self.store_key()
        if key is None:
            return self.send_error(HTTPStatus.NOT_FOUND)
        member_id = self.require_login()
        if member_id is None:
            return
        allowed, reason = check_write_permission(member_id, key, None)
        if not allowed:
            return self.send_json(HTTPStatus.FORBIDDEN, {"error": reason or "이 정보를 삭제할 권한이 없습니다."})
        with lock:
            delete_entry(key)
        self.send_json(HTTPStatus.OK, {"ok": True})


def main():
    port = int(os.environ.get("GW_PORT", "8765"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    state = "계정 있음" if has_users() else "계정 없음 - login.html에서 최초 설정" + (" (설정 키 필요)" if setup_key() else "")
    print("AI 그룹웨어 서버: http://0.0.0.0:%d  (%s)" % (port, state), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

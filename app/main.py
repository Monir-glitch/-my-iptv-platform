from __future__ import annotations

import csv
import hashlib
import io
import os
import re
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Any
from urllib.parse import urlparse

from fastapi import FastAPI, Request, HTTPException, Depends, UploadFile, File
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, StreamingResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

BASE_DIR = Path(__file__).resolve().parent.parent

# Load a simple .env file without requiring an additional dependency.
def load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value

load_env_file(BASE_DIR / ".env")

STATIC_DIR = Path(__file__).resolve().parent / "static"
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = "postgresql://" + DATABASE_URL[len("postgres://"):]
USE_POSTGRES = DATABASE_URL.startswith("postgresql://")
DB_PATH = Path(os.getenv("DATABASE_PATH", str(BASE_DIR / "data" / "my_iptv.sqlite3")))
if not USE_POSTGRES:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

if USE_POSTGRES:
    import psycopg
    from psycopg.rows import dict_row
    DB_INTEGRITY_ERRORS = (sqlite3.IntegrityError, psycopg.IntegrityError)
else:
    DB_INTEGRITY_ERRORS = (sqlite3.IntegrityError,)

ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "ChangeThisStrongPassword123!")
SESSION_SECRET = os.getenv("SESSION_SECRET", "dev-only-change-me")
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").lower() == "true"

app = FastAPI(title="My IPTV Admin API", version="0.1.0")
app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    session_cookie="myiptv_session",
    same_site="lax",
    https_only=COOKIE_SECURE,
    max_age=60 * 60 * 8,
)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def password_hash(value: str) -> str:
    salt = b"my-iptv-admin-v1"
    return hashlib.pbkdf2_hmac("sha256", value.encode("utf-8"), salt, 240_000).hex()


ADMIN_PASSWORD_HASH = password_hash(ADMIN_PASSWORD)


def _pg_sql(query: str, params):
    """Translate the small SQLite-style placeholder subset used by this app to psycopg."""
    if isinstance(params, dict):
        query = re.sub(r"(?<!:):([A-Za-z_][A-Za-z0-9_]*)", r"%(\1)s", query)
    else:
        query = query.replace("?", "%s")
    return query


@contextmanager
def db():
    if USE_POSTGRES:
        conn = psycopg.connect(DATABASE_URL, row_factory=dict_row, connect_timeout=15)
    else:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
    try:
        if USE_POSTGRES:
            class PgCompat:
                def __init__(self, raw):
                    self.raw = raw
                def execute(self, query, params=()):
                    return self.raw.execute(_pg_sql(query, params), params)
                def commit(self):
                    return self.raw.commit()
                def rollback(self):
                    return self.raw.rollback()
            yield PgCompat(conn)
        else:
            yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    if USE_POSTGRES:
        schema = """
        CREATE TABLE IF NOT EXISTS channels (
            id BIGSERIAL PRIMARY KEY,
            name TEXT NOT NULL,
            country TEXT NOT NULL DEFAULT 'International',
            language TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL DEFAULT 'General',
            stream_url TEXT NOT NULL,
            backup_url TEXT NOT NULL DEFAULT '',
            logo_url TEXT NOT NULL DEFAULT '',
            epg_id TEXT NOT NULL DEFAULT '',
            enabled INTEGER NOT NULL DEFAULT 1,
            rights_verified INTEGER NOT NULL DEFAULT 0,
            m3u_allowed INTEGER NOT NULL DEFAULT 0,
            rights_expiry TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_channels_country ON channels(country);
        CREATE INDEX IF NOT EXISTS idx_channels_category ON channels(category);
        CREATE INDEX IF NOT EXISTS idx_channels_enabled ON channels(enabled);
        CREATE TABLE IF NOT EXISTS playlists (
            id BIGSERIAL PRIMARY KEY,
            name TEXT NOT NULL,
            slug TEXT NOT NULL UNIQUE,
            country_filter TEXT NOT NULL DEFAULT '',
            category_filter TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS playlist_tokens (
            id BIGSERIAL PRIMARY KEY,
            playlist_id BIGINT NOT NULL,
            token_hash TEXT NOT NULL UNIQUE,
            token_prefix TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL DEFAULT '',
            revoked_at TEXT NOT NULL DEFAULT '',
            last_used_at TEXT NOT NULL DEFAULT '',
            FOREIGN KEY(playlist_id) REFERENCES playlists(id) ON DELETE CASCADE
        );
        """
    else:
        schema = """
        CREATE TABLE IF NOT EXISTS channels (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            country TEXT NOT NULL DEFAULT 'International',
            language TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL DEFAULT 'General',
            stream_url TEXT NOT NULL,
            backup_url TEXT NOT NULL DEFAULT '',
            logo_url TEXT NOT NULL DEFAULT '',
            epg_id TEXT NOT NULL DEFAULT '',
            enabled INTEGER NOT NULL DEFAULT 1,
            rights_verified INTEGER NOT NULL DEFAULT 0,
            m3u_allowed INTEGER NOT NULL DEFAULT 0,
            rights_expiry TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_channels_country ON channels(country);
        CREATE INDEX IF NOT EXISTS idx_channels_category ON channels(category);
        CREATE INDEX IF NOT EXISTS idx_channels_enabled ON channels(enabled);
        CREATE TABLE IF NOT EXISTS playlists (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            slug TEXT NOT NULL UNIQUE,
            country_filter TEXT NOT NULL DEFAULT '',
            category_filter TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS playlist_tokens (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            playlist_id INTEGER NOT NULL,
            token_hash TEXT NOT NULL UNIQUE,
            token_prefix TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL DEFAULT '',
            revoked_at TEXT NOT NULL DEFAULT '',
            last_used_at TEXT NOT NULL DEFAULT '',
            FOREIGN KEY(playlist_id) REFERENCES playlists(id) ON DELETE CASCADE
        );
        """
    with db() as conn:
        for statement in schema.split(";"):
            if statement.strip():
                conn.execute(statement)
        if USE_POSTGRES:
            playlist_columns = {r["column_name"] for r in conn.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() AND table_name='playlists'"
            ).fetchall()}
        else:
            playlist_columns = {r["name"] for r in conn.execute("PRAGMA table_info(playlists)").fetchall()}
        if "country_filter" not in playlist_columns:
            conn.execute("ALTER TABLE playlists ADD COLUMN country_filter TEXT NOT NULL DEFAULT ''")
        if "category_filter" not in playlist_columns:
            conn.execute("ALTER TABLE playlists ADD COLUMN category_filter TEXT NOT NULL DEFAULT ''")
        count = conn.execute("SELECT COUNT(*) AS n FROM playlists").fetchone()["n"]
        if count == 0:
            conn.execute(
                "INSERT INTO playlists(name, slug, created_at, enabled) VALUES(?,?,?,1)",
                ("Master Playlist", "all", now_iso()),
            )


init_db()


def require_admin(request: Request):
    if not request.session.get("admin"):
        raise HTTPException(status_code=401, detail="Authentication required")
    return True


def clean_url(value: str, required: bool = False) -> str:
    value = (value or "").strip()
    if not value:
        if required:
            raise HTTPException(status_code=400, detail="Stream URL is required")
        return ""
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise HTTPException(status_code=400, detail="URL must be a valid HTTP or HTTPS URL")
    if len(value) > 2048:
        raise HTTPException(status_code=400, detail="URL is too long")
    return value


def split_extinf(line: str) -> tuple[dict[str, str], str]:
    # Split an EXTINF line into attributes and display name, respecting quoted commas.
    payload = line.split(":", 1)[1] if ":" in line else ""
    quote = ""
    comma_at = -1
    for index, char in enumerate(payload):
        if char in ("'", '"'):
            if not quote:
                quote = char
            elif quote == char:
                quote = ""
        elif char == "," and not quote:
            comma_at = index
            break
    if comma_at >= 0:
        attribute_text = payload[:comma_at]
        display_name = payload[comma_at + 1:].strip()
    else:
        attribute_text = payload
        display_name = ""

    attributes = {}
    pattern = re.compile(r"([A-Za-z0-9_-]+)\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s,]+))")
    for match in pattern.finditer(attribute_text):
        attributes[match.group(1).lower()] = (
            match.group(2) if match.group(2) is not None
            else match.group(3) if match.group(3) is not None
            else match.group(4) or ""
        ).strip()
    return attributes, display_name


def parse_m3u_entries(content: str) -> tuple[list[dict[str, str]], int]:
    # Read standard M3U channel entries and ignore comments/HLS segment lines.
    entries: list[dict[str, str]] = []
    malformed = 0
    pending_extinf = ""
    pending_group = ""

    for raw_line in content.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw_line.strip()
        if not line:
            continue
        if line.upper().startswith("#EXTINF:"):
            pending_extinf = line
            pending_group = ""
            continue
        if line.upper().startswith("#EXTGRP:"):
            pending_group = line.split(":", 1)[1].strip()
            continue
        if line.startswith("#"):
            continue
        if not pending_extinf:
            continue

        attributes, display_name = split_extinf(pending_extinf)
        name = attributes.get("tvg-name") or display_name
        if not name:
            malformed += 1
            pending_extinf = ""
            pending_group = ""
            continue

        entries.append({
            "name": name[:250],
            "country": attributes.get("tvg-country") or attributes.get("country") or "International",
            "language": attributes.get("tvg-language") or attributes.get("language") or "",
            "category": attributes.get("group-title") or pending_group or "General",
            "stream_url": line,
            "logo_url": attributes.get("tvg-logo") or "",
            "epg_id": attributes.get("tvg-id") or "",
        })
        pending_extinf = ""
        pending_group = ""

    return entries, malformed


def channel_dict(row: Any) -> dict:
    return {k: row[k] for k in row.keys()}


def get_channel_or_404(conn, channel_id: int):
    row = conn.execute("SELECT * FROM channels WHERE id=?", (channel_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Channel not found")
    return row


@app.get("/", response_class=HTMLResponse)
def home():
    return (STATIC_DIR / "index.html").read_text(encoding="utf-8")


@app.get("/api/health")
def health():
    return {"status": "ok", "app": "My IPTV", "time": now_iso()}


@app.post("/api/login")
async def login(request: Request):
    data = await request.json()
    username = str(data.get("username", ""))
    password = str(data.get("password", ""))
    if not secrets.compare_digest(username, ADMIN_USERNAME) or not secrets.compare_digest(
        password_hash(password), ADMIN_PASSWORD_HASH
    ):
        raise HTTPException(status_code=401, detail="Incorrect username or password")
    request.session.clear()
    request.session["admin"] = True
    request.session["username"] = ADMIN_USERNAME
    return {"ok": True, "username": ADMIN_USERNAME}


@app.post("/api/logout")
def logout(request: Request, _=Depends(require_admin)):
    request.session.clear()
    return {"ok": True}


@app.get("/api/me")
def me(request: Request):
    if not request.session.get("admin"):
        return {"authenticated": False}
    return {"authenticated": True, "username": request.session.get("username", ADMIN_USERNAME)}


@app.get("/api/dashboard")
def dashboard(_=Depends(require_admin)):
    with db() as conn:
        total = conn.execute("SELECT COUNT(*) n FROM channels").fetchone()["n"]
        enabled = conn.execute("SELECT COUNT(*) n FROM channels WHERE enabled=1").fetchone()["n"]
        publishable = conn.execute(
            "SELECT COUNT(*) n FROM channels WHERE enabled=1 AND rights_verified=1 AND m3u_allowed=1"
        ).fetchone()["n"]
        pending = conn.execute(
            "SELECT COUNT(*) n FROM channels WHERE enabled=1 AND (rights_verified=0 OR m3u_allowed=0)"
        ).fetchone()["n"]
        countries = conn.execute("SELECT COUNT(DISTINCT country) n FROM channels").fetchone()["n"]
        categories = conn.execute("SELECT COUNT(DISTINCT category) n FROM channels").fetchone()["n"]
        return {
            "total_channels": total,
            "enabled_channels": enabled,
            "publishable_channels": publishable,
            "pending_rights": pending,
            "countries": countries,
            "categories": categories,
        }


@app.get("/api/channels")
def list_channels(
    q: str = "",
    country: str = "",
    category: str = "",
    _=Depends(require_admin),
):
    sql = "SELECT * FROM channels WHERE 1=1"
    args = []
    if q.strip():
        sql += " AND (name LIKE ? OR language LIKE ? OR epg_id LIKE ?)"
        term = f"%{q.strip()}%"
        args.extend([term, term, term])
    if country:
        sql += " AND country=?"
        args.append(country)
    if category:
        sql += " AND category=?"
        args.append(category)
    sql += " ORDER BY country, category, name"
    with db() as conn:
        rows = conn.execute(sql, args).fetchall()
        return [channel_dict(r) for r in rows]


@app.post("/api/channels")
async def create_channel(request: Request, _=Depends(require_admin)):
    data = await request.json()
    name = str(data.get("name", "")).strip()
    if not name:
        raise HTTPException(status_code=400, detail="Channel name is required")
    stream_url = clean_url(data.get("stream_url", ""), required=True)
    backup_url = clean_url(data.get("backup_url", ""))
    logo_url = clean_url(data.get("logo_url", ""))
    enabled = 1 if data.get("enabled", True) else 0
    rights_verified = 1 if data.get("rights_verified", False) else 0
    m3u_allowed = 1 if data.get("m3u_allowed", False) else 0
    stamp = now_iso()
    with db() as conn:
        cur = conn.execute("""
            INSERT INTO channels
            (name,country,language,category,stream_url,backup_url,logo_url,epg_id,
             enabled,rights_verified,m3u_allowed,rights_expiry,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id
        """, (
            name, str(data.get("country", "International")).strip(),
            str(data.get("language", "")).strip(),
            str(data.get("category", "General")).strip(),
            stream_url, backup_url, logo_url,
            str(data.get("epg_id", "")).strip(),
            enabled, rights_verified, m3u_allowed,
            str(data.get("rights_expiry", "")).strip(), stamp, stamp
        ))
        new_id = cur.fetchone()["id"]
        return channel_dict(get_channel_or_404(conn, new_id))


@app.put("/api/channels/{channel_id}")
async def update_channel(channel_id: int, request: Request, _=Depends(require_admin)):
    data = await request.json()
    with db() as conn:
        old = get_channel_or_404(conn, channel_id)
        fields = {
            "name": str(data.get("name", old["name"])).strip(),
            "country": str(data.get("country", old["country"])).strip(),
            "language": str(data.get("language", old["language"])).strip(),
            "category": str(data.get("category", old["category"])).strip(),
            "stream_url": clean_url(data.get("stream_url", old["stream_url"]), required=True),
            "backup_url": clean_url(data.get("backup_url", old["backup_url"])),
            "logo_url": clean_url(data.get("logo_url", old["logo_url"])),
            "epg_id": str(data.get("epg_id", old["epg_id"])).strip(),
            "enabled": 1 if data.get("enabled", bool(old["enabled"])) else 0,
            "rights_verified": 1 if data.get("rights_verified", bool(old["rights_verified"])) else 0,
            "m3u_allowed": 1 if data.get("m3u_allowed", bool(old["m3u_allowed"])) else 0,
            "rights_expiry": str(data.get("rights_expiry", old["rights_expiry"])).strip(),
            "updated_at": now_iso(),
        }
        if not fields["name"]:
            raise HTTPException(status_code=400, detail="Channel name is required")
        conn.execute("""
            UPDATE channels SET name=:name,country=:country,language=:language,category=:category,
            stream_url=:stream_url,backup_url=:backup_url,logo_url=:logo_url,epg_id=:epg_id,
            enabled=:enabled,rights_verified=:rights_verified,m3u_allowed=:m3u_allowed,
            rights_expiry=:rights_expiry,updated_at=:updated_at WHERE id=:id
        """, {**fields, "id": channel_id})
        return channel_dict(get_channel_or_404(conn, channel_id))


@app.delete("/api/channels/{channel_id}")
def delete_channel(channel_id: int, _=Depends(require_admin)):
    with db() as conn:
        get_channel_or_404(conn, channel_id)
        conn.execute("DELETE FROM channels WHERE id=?", (channel_id,))
    return {"ok": True}


@app.get("/api/meta")
def metadata(_=Depends(require_admin)):
    with db() as conn:
        countries = [r["country"] for r in conn.execute(
            "SELECT DISTINCT country FROM channels ORDER BY country"
        ).fetchall()]
        categories = [r["category"] for r in conn.execute(
            "SELECT DISTINCT category FROM channels ORDER BY category"
        ).fetchall()]
        return {"countries": countries, "categories": categories}


@app.get("/api/playlists")
def playlists(_=Depends(require_admin)):
    with db() as conn:
        rows = conn.execute("SELECT * FROM playlists ORDER BY id").fetchall()
        result = []
        for row in rows:
            sql = "SELECT COUNT(*) n FROM channels WHERE enabled=1 AND rights_verified=1 AND m3u_allowed=1 AND (rights_expiry='' OR rights_expiry >= ?)"
            args = [datetime.now(timezone.utc).date().isoformat()]
            if row["country_filter"]:
                sql += " AND country=?"
                args.append(row["country_filter"])
            if row["category_filter"]:
                sql += " AND category=?"
                args.append(row["category_filter"])
            count = conn.execute(sql, args).fetchone()["n"]
            result.append({**dict(row), "publishable_channels": count})
        return result


@app.post("/api/playlists")
async def create_playlist(request: Request, _=Depends(require_admin)):
    data = await request.json()
    name = str(data.get("name", "")).strip()
    slug = str(data.get("slug", "")).strip().lower()
    if not name or not slug or not slug.replace("-", "").replace("_", "").isalnum():
        raise HTTPException(status_code=400, detail="Enter a name and a valid slug (letters, numbers, - or _)")
    with db() as conn:
        try:
            cur = conn.execute(
                "INSERT INTO playlists(name,slug,country_filter,category_filter,created_at,enabled) VALUES(?,?,?,?,?,1) RETURNING id",
                (name, slug, str(data.get("country_filter", "")).strip(), str(data.get("category_filter", "")).strip(), now_iso())
            )
        except DB_INTEGRITY_ERRORS:
            raise HTTPException(status_code=409, detail="Playlist slug already exists")
        new_id = cur.fetchone()["id"]
        return dict(conn.execute("SELECT * FROM playlists WHERE id=?", (new_id,)).fetchone())


@app.post("/api/playlists/{playlist_id}/tokens")
def create_playlist_token(playlist_id: int, _=Depends(require_admin)):
    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
    prefix = raw_token[:8]
    with db() as conn:
        playlist = conn.execute("SELECT * FROM playlists WHERE id=? AND enabled=1", (playlist_id,)).fetchone()
        if not playlist:
            raise HTTPException(status_code=404, detail="Playlist not found or disabled")
        conn.execute("""
            INSERT INTO playlist_tokens(playlist_id,token_hash,token_prefix,created_at)
            VALUES(?,?,?,?)
        """, (playlist_id, token_hash, prefix, now_iso()))
    return {
        "token": raw_token,
        "playlist_url": f"/p/{raw_token}.m3u",
        "warning": "Copy this token now. It is not stored in plaintext and cannot be shown again."
    }


@app.get("/api/tokens")
def list_tokens(_=Depends(require_admin)):
    with db() as conn:
        rows = conn.execute("""
            SELECT t.id,t.playlist_id,t.token_prefix,t.created_at,t.expires_at,t.revoked_at,
                   t.last_used_at,p.name AS playlist_name
            FROM playlist_tokens t JOIN playlists p ON p.id=t.playlist_id
            ORDER BY t.id DESC
        """).fetchall()
        return [dict(r) for r in rows]


@app.post("/api/tokens/{token_id}/revoke")
def revoke_token(token_id: int, _=Depends(require_admin)):
    with db() as conn:
        cur = conn.execute(
            "UPDATE playlist_tokens SET revoked_at=? WHERE id=? AND revoked_at=''",
            (now_iso(), token_id)
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Active token not found")
    return {"ok": True}


def build_m3u(conn, country: str = "", category: str = "") -> str:
    sql = """
        SELECT * FROM channels
        WHERE enabled=1 AND rights_verified=1 AND m3u_allowed=1
        AND (rights_expiry='' OR rights_expiry >= ?)
    """
    args = [datetime.now(timezone.utc).date().isoformat()]
    if country:
        sql += " AND country=?"
        args.append(country)
    if category:
        sql += " AND category=?"
        args.append(category)
    sql += " ORDER BY country, category, name"
    rows = conn.execute(sql, args).fetchall()
    lines = ["#EXTM3U"]
    def attr(value: str) -> str:
        return str(value or "").replace("\\", "\\\\").replace('"', "'").replace("\r", " ").replace("\n", " ")

    for row in rows:
        group = attr(row["category"] or "General")
        name = attr(row["name"]).replace(",", " ")
        attrs = [
            f'tvg-name="{name}"',
            f'group-title="{group}"',
        ]
        if row["epg_id"]:
            attrs.append(f'tvg-id="{attr(row["epg_id"])}"')
        if row["logo_url"]:
            attrs.append(f'tvg-logo="{attr(row["logo_url"])}"')
        lines.append(f'#EXTINF:-1 {" ".join(attrs)},{name}')
        lines.append(row["stream_url"])
    return "\n".join(lines) + "\n"


@app.get("/p/{token}.m3u")
def private_playlist(token: str):
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    with db() as conn:
        row = conn.execute("""
            SELECT t.*,p.enabled AS playlist_enabled,
                   p.country_filter AS country_filter,p.category_filter AS category_filter
            FROM playlist_tokens t JOIN playlists p ON p.id=t.playlist_id
            WHERE t.token_hash=?
        """, (token_hash,)).fetchone()
        if not row or row["revoked_at"] or not row["playlist_enabled"]:
            raise HTTPException(status_code=404, detail="Playlist not found")
        if row["expires_at"] and row["expires_at"] < now_iso():
            raise HTTPException(status_code=410, detail="Playlist token expired")
        conn.execute("UPDATE playlist_tokens SET last_used_at=? WHERE id=?", (now_iso(), row["id"]))
        content = build_m3u(conn, row["country_filter"], row["category_filter"])
    return PlainTextResponse(
        content,
        media_type="audio/x-mpegurl",
        headers={"Cache-Control": "private, no-store", "Content-Disposition": 'inline; filename="my-iptv.m3u"'}
    )


@app.get("/api/playlists/{playlist_id}/preview")
def playlist_preview(playlist_id: int, country: str = "", category: str = "", _=Depends(require_admin)):
    with db() as conn:
        playlist = conn.execute("SELECT * FROM playlists WHERE id=?", (playlist_id,)).fetchone()
        if not playlist:
            raise HTTPException(status_code=404, detail="Playlist not found")
        effective_country = country or playlist["country_filter"]
        effective_category = category or playlist["category_filter"]
        return PlainTextResponse(build_m3u(conn, effective_country, effective_category), media_type="audio/x-mpegurl")


@app.get("/api/export/channels.csv")
def export_csv(_=Depends(require_admin)):
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "name","country","language","category","stream_url","backup_url","logo_url",
        "epg_id","enabled","rights_verified","m3u_allowed","rights_expiry"
    ])
    with db() as conn:
        rows = conn.execute("SELECT * FROM channels ORDER BY id").fetchall()
        for r in rows:
            writer.writerow([
                r["name"],r["country"],r["language"],r["category"],r["stream_url"],
                r["backup_url"],r["logo_url"],r["epg_id"],bool(r["enabled"]),
                bool(r["rights_verified"]),bool(r["m3u_allowed"]),r["rights_expiry"]
            ])
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=my_iptv_channels.csv"}
    )


@app.post("/api/import/channels.csv")
async def import_csv(file: UploadFile = File(...), _=Depends(require_admin)):
    if not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Upload a CSV file")
    raw = await file.read()
    if len(raw) > 2_000_000:
        raise HTTPException(status_code=413, detail="CSV file is too large (2 MB maximum)")
    try:
        text = raw.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))
        required = {"name", "stream_url"}
        if not required.issubset(set(reader.fieldnames or [])):
            raise HTTPException(status_code=400, detail="CSV must include name and stream_url columns")
        imported = 0
        with db() as conn:
            for row in reader:
                name = (row.get("name") or "").strip()
                url = clean_url(row.get("stream_url") or "", required=True)
                if not name:
                    continue
                conn.execute("""
                    INSERT INTO channels
                    (name,country,language,category,stream_url,backup_url,logo_url,epg_id,
                     enabled,rights_verified,m3u_allowed,rights_expiry,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """, (
                    name, (row.get("country") or "International").strip(),
                    (row.get("language") or "").strip(),
                    (row.get("category") or "General").strip(),
                    url, clean_url(row.get("backup_url") or ""),
                    clean_url(row.get("logo_url") or ""),
                    (row.get("epg_id") or "").strip(),
                    1 if (row.get("enabled") or "").lower() in ("true","1","yes") else 0,
                    1 if (row.get("rights_verified") or "").lower() in ("true","1","yes") else 0,
                    1 if (row.get("m3u_allowed") or "").lower() in ("true","1","yes") else 0,
                    (row.get("rights_expiry") or "").strip(), now_iso(), now_iso()
                ))
                imported += 1
        return {"ok": True, "imported": imported}
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="CSV must be UTF-8 encoded")


@app.post("/api/import/channels.m3u")
async def import_m3u(file: UploadFile = File(...), _=Depends(require_admin)):
    filename = (file.filename or "").lower()
    if not filename.endswith((".m3u", ".m3u8", ".txt")):
        raise HTTPException(status_code=400, detail="Upload an .m3u or .m3u8 playlist file")
    raw = await file.read()
    if len(raw) > 5_000_000:
        raise HTTPException(status_code=413, detail="M3U file is too large (5 MB maximum)")
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            content = raw.decode("latin-1")
        except UnicodeDecodeError:
            raise HTTPException(status_code=400, detail="Could not read this playlist file")

    entries, malformed = parse_m3u_entries(content)
    if not entries:
        raise HTTPException(
            status_code=400,
            detail="No channel entries found. Please upload a channel playlist containing #EXTINF lines."
        )
    if len(entries) > 10000:
        raise HTTPException(status_code=413, detail="Playlist contains too many entries (10,000 maximum)")

    imported = 0
    invalid_urls = 0
    duplicates = 0
    stamp = now_iso()
    with db() as conn:
        existing_urls = {
            row["stream_url"] for row in conn.execute("SELECT stream_url FROM channels").fetchall()
        }
        seen_urls = set()
        for entry in entries:
            try:
                stream_url = clean_url(entry["stream_url"], required=True)
            except HTTPException:
                invalid_urls += 1
                continue

            if stream_url in existing_urls or stream_url in seen_urls:
                duplicates += 1
                continue

            logo_url = ""
            if entry["logo_url"]:
                try:
                    logo_url = clean_url(entry["logo_url"])
                except HTTPException:
                    logo_url = ""

            conn.execute("""
                INSERT INTO channels
                (name,country,language,category,stream_url,backup_url,logo_url,epg_id,
                 enabled,rights_verified,m3u_allowed,rights_expiry,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                entry["name"].strip(),
                entry["country"].strip() or "International",
                entry["language"].strip(),
                entry["category"].strip() or "General",
                stream_url, "", logo_url, entry["epg_id"].strip(),
                1, 0, 0, "", stamp, stamp
            ))
            seen_urls.add(stream_url)
            imported += 1

    return {
        "ok": True,
        "found": len(entries),
        "imported": imported,
        "duplicates": duplicates,
        "invalid_urls": invalid_urls,
        "malformed": malformed,
        "skipped": duplicates + invalid_urls + malformed,
        "rights_review_required": True,
    }


@app.get("/api/playlists/{playlist_id}/download")
def download_playlist(playlist_id: int, country: str = "", category: str = "", _=Depends(require_admin)):
    with db() as conn:
        playlist = conn.execute("SELECT * FROM playlists WHERE id=?", (playlist_id,)).fetchone()
        if not playlist:
            raise HTTPException(status_code=404, detail="Playlist not found")
        effective_country = country or playlist["country_filter"]
        effective_category = category or playlist["category_filter"]
        content = build_m3u(conn, effective_country, effective_category)
    filename = f"{playlist['slug']}.m3u"
    return PlainTextResponse(
        content,
        media_type="audio/x-mpegurl",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )

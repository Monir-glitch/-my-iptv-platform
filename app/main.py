from __future__ import annotations

import csv
import hashlib
import io
import os
import re
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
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

# Refuse an insecure public HTTPS configuration instead of silently using demo secrets.
if COOKIE_SECURE:
    if ADMIN_PASSWORD == "ChangeThisStrongPassword123!" or len(ADMIN_PASSWORD) < 14:
        raise RuntimeError("Set a unique ADMIN_PASSWORD (at least 14 characters) before production deployment")
    if SESSION_SECRET == "dev-only-change-me" or len(SESSION_SECRET) < 64:
        raise RuntimeError("Set SESSION_SECRET to at least 64 random characters before production deployment")

app = FastAPI(title="My IPTV Admin API", version="0.2.0")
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


def _split_extinf(line: str) -> tuple[str, str]:
    """Split #EXTINF metadata from display title at the first unquoted comma."""
    quoted = False
    escaped = False
    for i, char in enumerate(line):
        if char == '"' and not escaped:
            quoted = not quoted
        if char == "," and not quoted:
            return line[:i], line[i + 1:].strip()
        escaped = (char == "\\" and not escaped)
        if char != "\\":
            escaped = False
    return line, ""


def _parse_extinf_attributes(header: str) -> dict[str, str]:
    # Handles quoted values with spaces and both quote styles.
    pattern = r"([A-Za-z0-9_-]+)\s*=\s*(?:\"([^\"]*)\"|'([^']*)')"
    return {m.group(1).lower(): (m.group(2) if m.group(2) is not None else m.group(3))
            for m in re.finditer(pattern, header)}


def parse_m3u(text: str) -> list[dict[str, str]]:
    """Parse standard M3U/M3U8 EXTINF entries; ignore unrelated directives."""
    lines = [line.strip().lstrip("\ufeff") for line in text.replace("\r", "").split("\n")]
    if not any(line.upper().startswith("#EXTM3U") for line in lines[:5]):
        raise HTTPException(status_code=400, detail="Invalid M3U file: #EXTM3U header not found")

    entries: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    pending_group = ""
    for line in lines:
        if not line:
            continue
        upper = line.upper()
        if upper.startswith("#EXTGRP:"):
            pending_group = line.split(":", 1)[1].strip()
            continue
        if upper.startswith("#EXTINF:"):
            header, display_name = _split_extinf(line)
            attrs = _parse_extinf_attributes(header)
            name = display_name or attrs.get("tvg-name", "")
            current = {
                "name": name.strip(),
                "country": attrs.get("tvg-country", attrs.get("country", "International")).strip() or "International",
                "language": attrs.get("tvg-language", attrs.get("language", "")).strip(),
                "category": attrs.get("group-title", pending_group or "General").strip() or "General",
                "stream_url": "",
                "logo_url": attrs.get("tvg-logo", "").strip(),
                "epg_id": attrs.get("tvg-id", "").strip(),
            }
            pending_group = ""
            continue
        if line.startswith("#"):
            continue
        # The first non-comment line after EXTINF is the stream URL.
        if current is not None and not current["stream_url"]:
            current["stream_url"] = line
            if current["name"] and current["stream_url"]:
                entries.append(current)
            current = None
    return entries


@app.post("/api/import/channels.m3u")
async def import_m3u(file: UploadFile = File(...), _=Depends(require_admin)):
    filename = (file.filename or "").lower()
    if not filename.endswith((".m3u", ".m3u8")):
        raise HTTPException(status_code=400, detail="Upload an .m3u or .m3u8 file")
    raw = await file.read(5_000_001)
    if len(raw) > 5_000_000:
        raise HTTPException(status_code=413, detail="M3U file is too large (5 MB maximum)")
    try:
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            content = raw.decode("utf-16")
        else:
            content = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="M3U file must be UTF-8 or UTF-16 encoded")

    entries = parse_m3u(content)
    if not entries:
        raise HTTPException(status_code=400, detail="No valid channel entries found in this M3U file")
    if len(entries) > 5000:
        raise HTTPException(status_code=413, detail="M3U contains too many entries (5,000 maximum)")

    imported = skipped = invalid = 0
    stamp = now_iso()
    with db() as conn:
        existing = {r["stream_url"] for r in conn.execute("SELECT stream_url FROM channels").fetchall()}
        seen = set()
        for item in entries:
            name = item["name"].strip()
            url = item["stream_url"].strip()
            if not name or not url:
                invalid += 1
                continue
            try:
                url = clean_url(url, required=True)
                logo_url = clean_url(item.get("logo_url", ""))
            except HTTPException:
                invalid += 1
                continue
            if url in existing or url in seen:
                skipped += 1
                continue
            conn.execute("""
                INSERT INTO channels
                (name,country,language,category,stream_url,backup_url,logo_url,epg_id,
                 enabled,rights_verified,m3u_allowed,rights_expiry,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                name[:200], item.get("country", "International")[:100],
                item.get("language", "")[:100], item.get("category", "General")[:150],
                url, "", logo_url, item.get("epg_id", "")[:200],
                1, 0, 0, "", stamp, stamp
            ))
            seen.add(url)
            imported += 1
    return {
        "ok": True,
        "imported": imported,
        "skipped_duplicates": skipped,
        "skipped_invalid": invalid,
        "message": "Imported channels are not rights-approved. Review rights and M3U redistribution permission before publishing."
    }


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


# ---------------------------------------------------------------------------
# Customer accounts, monthly subscriptions, and manual bKash/Nagad payments
# ---------------------------------------------------------------------------

def customer_password_hash(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), 240_000
    ).hex()


def init_customer_db() -> None:
    if USE_POSTGRES:
        schema = """
        CREATE TABLE IF NOT EXISTS customers (
            id BIGSERIAL PRIMARY KEY,
            name TEXT NOT NULL,
            phone TEXT NOT NULL UNIQUE,
            email TEXT NOT NULL DEFAULT '',
            password_salt TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            subscription_expires_at TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS customer_payments (
            id BIGSERIAL PRIMARY KEY,
            customer_id BIGINT NOT NULL,
            method TEXT NOT NULL,
            amount_bdt INTEGER NOT NULL,
            transaction_id TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            admin_note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            reviewed_at TEXT NOT NULL DEFAULT '',
            FOREIGN KEY(customer_id) REFERENCES customers(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS customer_playlist_tokens (
            id BIGSERIAL PRIMARY KEY,
            customer_id BIGINT NOT NULL,
            token_hash TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            revoked_at TEXT NOT NULL DEFAULT '',
            FOREIGN KEY(customer_id) REFERENCES customers(id) ON DELETE CASCADE
        );
        """
    else:
        schema = """
        CREATE TABLE IF NOT EXISTS customers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            phone TEXT NOT NULL UNIQUE,
            email TEXT NOT NULL DEFAULT '',
            password_salt TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            subscription_expires_at TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS customer_payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL,
            method TEXT NOT NULL,
            amount_bdt INTEGER NOT NULL,
            transaction_id TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            admin_note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            reviewed_at TEXT NOT NULL DEFAULT '',
            FOREIGN KEY(customer_id) REFERENCES customers(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS customer_playlist_tokens (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL,
            token_hash TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            revoked_at TEXT NOT NULL DEFAULT '',
            FOREIGN KEY(customer_id) REFERENCES customers(id) ON DELETE CASCADE
        );
        """
    with db() as conn:
        for statement in schema.split(";"):
            if statement.strip():
                conn.execute(statement)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_customer_payments_status ON customer_payments(status)"
        )
        # Prevent the same provider transaction from being submitted more than once.
        # Never delete legacy payment records automatically if duplicates already exist.
        duplicate_tx = conn.execute(
            "SELECT method,transaction_id FROM customer_payments "
            "GROUP BY method,transaction_id HAVING COUNT(*)>1 LIMIT 1"
        ).fetchone()
        if duplicate_tx:
            import logging
            logging.getLogger(__name__).error(
                "Legacy duplicate payment transaction IDs exist; resolve them before "
                "the database-level unique index can be enabled."
            )
        else:
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_customer_payment_method_txid "
                "ON customer_payments(method, transaction_id)"
            )


init_customer_db()


def require_customer(request: Request):
    customer_id = request.session.get("customer_id")
    if not customer_id:
        raise HTTPException(status_code=401, detail="Customer login required")
    with db() as conn:
        customer = conn.execute(
            "SELECT * FROM customers WHERE id=?", (customer_id,)
        ).fetchone()
    if not customer:
        request.session.pop("customer_id", None)
        raise HTTPException(status_code=401, detail="Customer account not found")
    return customer


def customer_is_active(customer: Any) -> bool:
    expiry = str(customer["subscription_expires_at"] or "")
    return bool(expiry and expiry > now_iso())


def public_customer_data(customer: Any) -> dict:
    return {
        "id": customer["id"],
        "name": customer["name"],
        "phone": customer["phone"],
        "email": customer["email"],
        "subscription_expires_at": customer["subscription_expires_at"],
        "subscription_active": customer_is_active(customer),
    }


@app.post("/api/customer/register")
async def customer_register(request: Request):
    data = await request.json()
    name = str(data.get("name", "")).strip()
    phone = re.sub(r"\s+", "", str(data.get("phone", "")))
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))
    if len(name) < 2:
        raise HTTPException(status_code=400, detail="Enter your full name")
    if not re.fullmatch(r"\+?[0-9]{10,15}", phone):
        raise HTTPException(status_code=400, detail="Enter a valid phone number")
    if len(password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")
    salt = secrets.token_hex(16)
    with db() as conn:
        try:
            cur = conn.execute(
                """INSERT INTO customers
                   (name,phone,email,password_salt,password_hash,created_at)
                   VALUES(?,?,?,?,?,?) RETURNING id""",
                (name, phone, email, salt, customer_password_hash(password, salt), now_iso()),
            )
            customer_id = cur.fetchone()["id"]
        except DB_INTEGRITY_ERRORS:
            raise HTTPException(status_code=409, detail="This phone number is already registered")
        customer = conn.execute("SELECT * FROM customers WHERE id=?", (customer_id,)).fetchone()
    request.session.pop("admin", None)
    request.session["customer_id"] = customer_id
    request.session["customer_phone"] = phone
    return {"ok": True, "customer": public_customer_data(customer)}


@app.post("/api/customer/login")
async def customer_login(request: Request):
    data = await request.json()
    phone = re.sub(r"\s+", "", str(data.get("phone", "")))
    password = str(data.get("password", ""))
    with db() as conn:
        customer = conn.execute("SELECT * FROM customers WHERE phone=?", (phone,)).fetchone()
    if not customer or not secrets.compare_digest(
        customer_password_hash(password, customer["password_salt"]),
        customer["password_hash"],
    ):
        raise HTTPException(status_code=401, detail="Incorrect phone number or password")
    request.session.pop("admin", None)
    request.session["customer_id"] = customer["id"]
    request.session["customer_phone"] = phone
    return {"ok": True, "customer": public_customer_data(customer)}


@app.post("/api/customer/logout")
def customer_logout(request: Request):
    request.session.pop("customer_id", None)
    request.session.pop("customer_phone", None)
    return {"ok": True}


@app.get("/api/customer/me")
def customer_me(customer=Depends(require_customer)):
    return public_customer_data(customer)


@app.get("/api/customer/payments")
def customer_payment_history(customer=Depends(require_customer)):
    with db() as conn:
        rows = conn.execute(
            """SELECT id,method,amount_bdt,transaction_id,status,admin_note,created_at,reviewed_at
               FROM customer_payments WHERE customer_id=? ORDER BY id DESC""",
            (customer["id"],),
        ).fetchall()
    return [dict(row) for row in rows]


@app.post("/api/customer/payments")
async def customer_submit_payment(request: Request, customer=Depends(require_customer)):
    data = await request.json()
    method = str(data.get("method", "")).strip().lower()
    transaction_id = str(data.get("transaction_id", "")).strip()
    try:
        amount = int(data.get("amount_bdt", 0))
    except (TypeError, ValueError):
        amount = 0
    if method not in ("bkash", "nagad"):
        raise HTTPException(status_code=400, detail="Choose bKash or Nagad")
    if amount <= 0 or amount > 1_000_000:
        raise HTTPException(status_code=400, detail="Enter a valid payment amount in BDT")
    if not re.fullmatch(r"[A-Za-z0-9_-]{6,50}", transaction_id):
        raise HTTPException(status_code=400, detail="Enter a valid Transaction ID")
    with db() as conn:
        duplicate = conn.execute(
            "SELECT id FROM customer_payments WHERE method=? AND transaction_id=?",
            (method, transaction_id),
        ).fetchone()
        if duplicate:
            raise HTTPException(status_code=409, detail="This Transaction ID has already been submitted")
        try:
            cur = conn.execute(
                """INSERT INTO customer_payments
                   (customer_id,method,amount_bdt,transaction_id,status,created_at)
                   VALUES(?,?,?,?, 'pending', ?) RETURNING id""",
                (customer["id"], method, amount, transaction_id, now_iso()),
            )
            payment_id = cur.fetchone()["id"]
        except DB_INTEGRITY_ERRORS:
            raise HTTPException(status_code=409, detail="This Transaction ID has already been submitted")
    return {
        "ok": True,
        "payment_id": payment_id,
        "status": "pending",
        "message": "Payment submitted. Your subscription starts only after admin verification.",
    }


@app.post("/api/customer/playlist-link")
def customer_create_playlist_link(request: Request, customer=Depends(require_customer)):
    if not customer_is_active(customer):
        raise HTTPException(status_code=403, detail="Your subscription is not active")
    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
    with db() as conn:
        conn.execute(
            """INSERT INTO customer_playlist_tokens
               (customer_id,token_hash,created_at,expires_at)
               VALUES(?,?,?,?)""",
            (customer["id"], token_hash, now_iso(), customer["subscription_expires_at"]),
        )
    return {
        "ok": True,
        "playlist_url": f"/c/{raw_token}.m3u",
        "expires_at": customer["subscription_expires_at"],
        "note": "Keep this private playlist link secret. It works only while the subscription is active.",
    }


@app.get("/c/{token}.m3u")
def customer_private_playlist(token: str):
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    with db() as conn:
        row = conn.execute(
            """SELECT t.*,c.subscription_expires_at
               FROM customer_playlist_tokens t
               JOIN customers c ON c.id=t.customer_id
               WHERE t.token_hash=?""",
            (token_hash,),
        ).fetchone()
        if not row or row["revoked_at"]:
            raise HTTPException(status_code=404, detail="Playlist link not found")
        if row["expires_at"] <= now_iso() or row["subscription_expires_at"] <= now_iso():
            raise HTTPException(status_code=410, detail="Subscription or playlist link expired")
        content = build_m3u(conn)
    return PlainTextResponse(
        content,
        media_type="audio/x-mpegurl",
        headers={"Cache-Control": "private, no-store", "Content-Disposition": 'inline; filename="customer-iptv.m3u"'},
    )


@app.get("/api/admin/customer-payments")
def admin_customer_payments(status: str = "pending", _=Depends(require_admin)):
    if status not in ("pending", "approved", "rejected", "all"):
        raise HTTPException(status_code=400, detail="Invalid payment status")
    sql = """SELECT p.*,c.name AS customer_name,c.phone AS customer_phone
             FROM customer_payments p JOIN customers c ON c.id=p.customer_id"""
    args = []
    if status != "all":
        sql += " WHERE p.status=?"
        args.append(status)
    sql += " ORDER BY p.id DESC"
    with db() as conn:
        return [dict(row) for row in conn.execute(sql, args).fetchall()]


@app.post("/api/admin/customer-payments/{payment_id}/decision")
async def admin_review_customer_payment(
    payment_id: int, request: Request, _=Depends(require_admin)
):
    data = await request.json()
    decision = str(data.get("decision", "")).strip().lower()
    note = str(data.get("note", "")).strip()[:500]
    if decision not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="Decision must be approve or reject")
    with db() as conn:
        payment = conn.execute(
            "SELECT * FROM customer_payments WHERE id=?", (payment_id,)
        ).fetchone()
        if not payment:
            raise HTTPException(status_code=404, detail="Payment not found")
        if payment["status"] != "pending":
            raise HTTPException(status_code=409, detail="This payment has already been reviewed")
        if decision == "approve":
            customer = conn.execute(
                "SELECT * FROM customers WHERE id=?", (payment["customer_id"],)
            ).fetchone()
            start = datetime.now(timezone.utc)
            old_expiry = str(customer["subscription_expires_at"] or "")
            if old_expiry:
                try:
                    parsed_expiry = datetime.fromisoformat(old_expiry.replace("Z", "+00:00"))
                    if parsed_expiry > start:
                        start = parsed_expiry
                except ValueError:
                    pass
            new_expiry = (start + timedelta(days=30)).isoformat()
            conn.execute(
                "UPDATE customers SET subscription_expires_at=? WHERE id=?",
                (new_expiry, payment["customer_id"]),
            )
            new_status = "approved"
        else:
            new_expiry = ""
            new_status = "rejected"
        updated = conn.execute(
            """UPDATE customer_payments
               SET status=?,admin_note=?,reviewed_at=? WHERE id=? AND status='pending'""",
            (new_status, note, now_iso(), payment_id),
        )
        if updated.rowcount != 1:
            raise HTTPException(status_code=409, detail="This payment has already been reviewed")
    return {"ok": True, "status": new_status, "subscription_expires_at": new_expiry}


@app.get("/customer", response_class=HTMLResponse)
def customer_portal():
    return HTMLResponse(r"""
<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>My IPTV Customer Portal</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#0b1020;color:#eef2ff;font:16px Arial,sans-serif}
main{max-width:620px;margin:28px auto;padding:18px}.card{background:#151e32;border:1px solid #303b55;border-radius:18px;padding:20px;margin:14px 0}
h1{font-size:27px}h2{font-size:20px}input,select,button{width:100%;padding:13px;margin:7px 0;border-radius:10px;border:1px solid #394660;background:#0f1729;color:#fff;font-size:16px}
button{background:#8982f7;border:0;font-weight:bold;color:#fff}button.secondary{background:#26334d}small,.muted{color:#aab6ce}.hidden{display:none}.row{display:flex;gap:8px}.row button{flex:1}
.status{padding:10px;border-radius:10px;background:#202d45;margin:8px 0;overflow-wrap:anywhere}
</style></head><body><main>
<h1>My IPTV</h1><p class="muted">Customer registration, monthly subscription and payment portal</p>
<section id="auth" class="card">
<div class="row"><button class="secondary" onclick="showAuth('login')">Login</button><button onclick="showAuth('register')">Register</button></div>
<form id="loginForm"><h2>Customer Login</h2><input name="phone" placeholder="Phone number" required><input name="password" type="password" placeholder="Password" required><button>Login</button></form>
<form id="registerForm" class="hidden"><h2>Create Account</h2><input name="name" placeholder="Full name" required><input name="phone" placeholder="Phone number" required><input name="email" type="email" placeholder="Email (optional)"><input name="password" type="password" minlength="8" placeholder="Password (at least 8 characters)" required><button>Create account</button></form>
</section>
<section id="account" class="hidden">
<div class="card"><h2>My Account</h2><div id="customerInfo" class="status"></div><button class="secondary" onclick="makePlaylist()">Generate private M3U link</button><div id="playlist" class="status hidden"></div><button class="secondary" onclick="logout()">Logout</button></div>
<div class="card"><h2>Submit Monthly Payment</h2><p class="muted">Send payment to your IPTV business bKash or Nagad merchant/personal number, then submit the correct transaction details below. Admin verification is required.</p>
<form id="paymentForm"><select name="method" required><option value="">Choose payment method</option><option value="bkash">bKash</option><option value="nagad">Nagad</option></select><input name="amount_bdt" type="number" min="1" placeholder="Amount (BDT)" required><input name="transaction_id" placeholder="Transaction ID" required><button>Submit payment for verification</button></form></div>
<div class="card"><h2>Payment History</h2><div id="history" class="muted">Loading…</div></div>
</section><p id="message" class="status hidden"></p>
</main><script>
const $=s=>document.querySelector(s);
function msg(t){$('#message').textContent=t;$('#message').classList.remove('hidden')}
function showAuth(which){$('#loginForm').classList.toggle('hidden',which!=='login');$('#registerForm').classList.toggle('hidden',which!=='register')}
async function api(url,opts={}){const r=await fetch(url,{credentials:'same-origin',headers:{'Content-Type':'application/json',...(opts.headers||{})},...opts});let d={};try{d=await r.json()}catch{}if(!r.ok)throw Error(d.detail||'Request failed');return d}
async function formSubmit(form,url){const obj=Object.fromEntries(new FormData(form).entries());return api(url,{method:'POST',body:JSON.stringify(obj)})}
$('#loginForm').onsubmit=async e=>{e.preventDefault();try{await formSubmit(e.target,'/api/customer/login');await loadAccount()}catch(x){msg(x.message)}};
$('#registerForm').onsubmit=async e=>{e.preventDefault();try{await formSubmit(e.target,'/api/customer/register');await loadAccount()}catch(x){msg(x.message)}};
$('#paymentForm').onsubmit=async e=>{e.preventDefault();try{const d=await formSubmit(e.target,'/api/customer/payments');msg(d.message);e.target.reset();await loadHistory()}catch(x){msg(x.message)}};
async function loadHistory(){const rows=await api('/api/customer/payments');$('#history').innerHTML=rows.length?rows.map(p=>`<div class="status">${p.method.toUpperCase()} · ৳${p.amount_bdt} · ${p.transaction_id}<br>Status: ${p.status}<br><small>${p.created_at}</small></div>`).join(''):'No payments submitted yet.'}
async function loadAccount(){try{const c=await api('/api/customer/me');$('#auth').classList.add('hidden');$('#account').classList.remove('hidden');$('#customerInfo').textContent=`${c.name} · ${c.phone} · Subscription: ${c.subscription_active?'Active':'Inactive'} · Expires: ${c.subscription_expires_at||'Not active'}`;await loadHistory()}catch{$('#auth').classList.remove('hidden');$('#account').classList.add('hidden')}}
async function makePlaylist(){try{const d=await api('/api/customer/playlist-link',{method:'POST'});$('#playlist').textContent=location.origin+d.playlist_url+' (valid until '+d.expires_at+')';$('#playlist').classList.remove('hidden')}catch(x){msg(x.message)}}
async function logout(){await api('/api/customer/logout',{method:'POST'});location.reload()}
loadAccount();
</script></body></html>
""")

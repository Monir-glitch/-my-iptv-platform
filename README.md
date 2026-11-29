# My IPTV — Private M3U Admin Platform (MVP)

A local-first, single-admin IPTV playlist management MVP.

## Included

- Responsive admin panel with dark/light theme
- Single Super Admin login
- Channel CRUD (create, edit, delete, enable/disable)
- Country and category metadata
- Primary and backup stream URLs
- Rights gate: a channel is only exported when permission is verified and M3U redistribution is allowed
- Private playlists with random access tokens (only token hashes are stored)
- Master M3U and category/country-filtered M3U output
- CSV channel import/export
- SQLite database for easy local setup

This MVP does **not** provide TV channel streams. Add only stream URLs that you own or are explicitly licensed to redistribute. Free-to-air availability alone does not automatically grant redistribution rights.

## Requirements

- Python 3.10+
- Internet connection only to install Python packages

## Run locally

### Windows PowerShell

```powershell
cd my_iptv_platform
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` and set a strong `ADMIN_PASSWORD` and a long random `SESSION_SECRET`, then:

```powershell
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000

### macOS / Linux

```bash
cd my_iptv_platform
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env`, then:

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000

## First login

Use the username and password from `.env`. Do not use the sample password on an internet-facing server.

## M3U usage

In the admin panel:
1. Add a channel.
2. Set its country and category.
3. Add its primary stream URL and optional backup URL.
4. Tick **Rights verified** and **M3U redistribution allowed** only after you have permission.
5. Save the channel.
6. Create a private playlist and generate a token.
7. Copy the generated playlist URL into a compatible IPTV player.

When creating a playlist, optional country and category filters can scope its output. The playlist URL format is:

`http://127.0.0.1:8000/p/<TOKEN>.m3u`

The token is shown only once when generated. If lost, revoke it and create a new token.

## CSV format

The export button creates a CSV template-compatible file. Required columns:

`name,country,language,category,stream_url,backup_url,logo_url,epg_id,enabled,rights_verified,m3u_allowed`

For safety, imported rows are never automatically marked as rights-verified unless the CSV explicitly contains `true` in both rights columns. Review every source before publishing.

## Important production notes

This is an MVP intended for local testing and early development, not a hardened public production deployment.

Before hosting publicly:
- Use HTTPS.
- Set `COOKIE_SECURE=true`.
- Set strong environment secrets.
- Use PostgreSQL and managed backups for production.
- Add rate limiting, MFA, CSRF protection, audit logs, and monitoring.
- Restrict admin access (VPN/IP allowlist where possible).
- Configure a provider-domain allowlist before implementing automated stream checks.
- Review content rights for each channel, territory, platform, and playlist distribution method.

The app does not bypass DRM, provider logins, cookies, paywalls, or geo-restrictions. It only manages authorized source URLs supplied by the administrator.


## Android phone access

The dashboard is responsive and includes PWA install metadata. For access from anywhere, deploy it to a VPS with a domain and HTTPS using `docker-compose.yml`, `Caddyfile`, and `.env.production.example`. Then open the HTTPS domain in Chrome and choose **Install app** or **Add to Home screen**. See `DEPLOY_ANDROID_PHONE.md`.

The requirements include `python-multipart` for secure CSV file upload handling in FastAPI.

## Free Android deployment (no international card)

For a hobby/test deployment, see `RENDER_DEPLOY_ANDROID.md`. This uses a Render Free Web Service plus Neon Free Postgres. Render free services sleep after 15 minutes idle and local files are ephemeral; Neon is used so channel data is not stored on Render's temporary filesystem. Use the Render `onrender.com` address initially; DuckDNS is not used as Render's service hostname.

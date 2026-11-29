# My IPTV — Android deployment with no international card

This package can be tested using Render's Free Web Service and Neon Free Postgres. Both offer free entry tiers without requiring an international card according to their current official product information. Free tiers are for testing/hobby use, not dependable commercial production.

## Important limitations

- Render Free Web Services sleep after 15 minutes without traffic and can take about a minute to wake.
- Render Free Web Service local files are ephemeral. Do not use SQLite on Render for persistent channel data.
- Render's own Free Postgres expires after 30 days, so use Neon Free Postgres for this test setup.
- Neon Free has usage quotas and compute can scale to zero while idle.
- Use Render's assigned `*.onrender.com` address initially. Keep the DuckDNS name registered, but do not point it at Render: DuckDNS updates A/AAAA IP records and Render's service routing uses its own hostname/custom-domain DNS process. We can connect a suitable custom domain later.
- Do not use this free setup for a commercial IPTV service, high traffic, or guaranteed 24/7 live streaming.

## Step A — Create Neon database (Android Chrome)

1. Open https://neon.com/ and sign up using Google or GitHub.
2. Create a project named `my-iptv`.
3. Choose a nearby available region for your app's likely audience (for Bangladesh, select the closest available region shown; do not assume a region if unavailable).
4. Open the Connect panel and copy the pooled connection string for PostgreSQL.
5. Treat the connection string as a password. Do not send it in chat or show it in screenshots.

## Step B — Put source code in GitHub

1. Create a private GitHub repository named `my-iptv-platform`.
2. Upload the contents of this project folder (not the ZIP file itself) to the repository root.
3. Ensure the repository contains `app/`, `requirements.txt`, and the other source files.
4. Never upload `.env`, database files, passwords, API tokens, or private stream credentials. `.gitignore` excludes `.env` and `data/`.

## Step C — Deploy on Render

1. Open https://render.com/ and sign up; connect GitHub.
2. Choose New > Web Service, then select the private `my-iptv-platform` repository.
3. Choose Python 3 runtime (not Docker).
4. Set Build Command: `pip install -r requirements.txt`
5. Set Start Command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
6. Choose the Free instance.
7. Add environment variables:
   - `ADMIN_USERNAME` = a username you choose
   - `ADMIN_PASSWORD` = a unique strong password
   - `SESSION_SECRET` = a long random secret (at least 64 random characters)
   - `DATABASE_URL` = Neon pooled PostgreSQL connection string
   - `COOKIE_SECURE` = `true`
8. Deploy and wait for the build to finish.
9. Open the Render-generated `https://<service-name>.onrender.com` address and sign in.

## Step D — Install on Android

In Chrome, open the Render HTTPS URL, tap the three-dot menu, then choose Install app or Add to Home screen.

## Notes

- The application supports SQLite for local development and PostgreSQL for hosted deployment.
- Do not add streams unless you have explicit permission to access and redistribute them. This project does not bypass DRM, subscriptions, authentication, or geo-restrictions.
- Before real production use, add MFA, login rate limiting, CSRF protections, backups, monitoring, and a paid always-on host/database plan.

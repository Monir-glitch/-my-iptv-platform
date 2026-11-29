# Use My IPTV from an Android phone

## Recommended setup

The Android phone is the control device. The application and database run continuously on a VPS. You do not need to keep your phone or a home computer switched on.

## What you need

- A domain name.
- A Linux VPS (Ubuntu 24.04 LTS is a suitable starting point; 2 vCPU and 4 GB RAM is a comfortable initial target for the admin/API workload, not video relay).
- A DNS A record pointing your chosen subdomain to the VPS public IP.
- SSH access to the VPS.

Do not send passwords, SSH private keys, provider credentials, or access tokens in chat.

## Deploy

1. Upload and extract this project on the VPS.
2. Copy `.env.production.example` to `.env`.
3. Set `DOMAIN`, a unique strong `ADMIN_PASSWORD`, and a long random `SESSION_SECRET`.
4. Open TCP ports 80 and 443 in the VPS firewall.
5. Run:

   ```bash
   docker compose up -d --build
   ```

6. Open `https://YOUR_DOMAIN` on your Android phone.
7. Sign in using the admin credentials from `.env`.

Caddy obtains and renews HTTPS certificates automatically when DNS and ports are configured correctly.

## Install on Android

In Chrome:
1. Open your HTTPS admin domain.
2. Tap the three-dot menu.
3. Choose **Install app** or **Add to Home screen**.
4. Confirm.

My IPTV will appear like an app icon and open in a standalone window. Admin actions still require an internet connection.

## Important production hardening

This is a deployment scaffold for the MVP, not a final security certification. Before exposing it to the public internet, add login rate limiting, MFA, CSRF protection, security monitoring, tested backups, and preferably restrict the admin dashboard using a VPN or trusted access gateway. The current MVP uses SQLite; plan a PostgreSQL migration before significant multi-user or high-volume production use.

Only add streams that you have permission to use and redistribute. This platform does not bypass DRM, provider authentication, subscriptions, or geo-restrictions.

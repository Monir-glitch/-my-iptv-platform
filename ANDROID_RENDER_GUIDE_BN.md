# My IPTV — Android ফোন থেকে Free Hosting Setup

## আপনার কার্ড না থাকলেও কীভাবে শুরু করবেন

এই পরীক্ষামূলক সেটআপে:
- App Hosting: Render Free Web Service
- Database: Neon Free Postgres
- Admin access: Android Chrome
- Temporary app address: Render-এর দেওয়া `*.onrender.com` URL
- DuckDNS: `myiptvglobal.duckdns.org` আপনার অ্যাকাউন্টে থাকবে, কিন্তু এই Render setup-এ আপাতত ব্যবহার হবে না।

Render-এর Free Web Service-এ কার্ড ছাড়াই শুরু করা যায়। তবে ১৫ মিনিট কোনো ব্যবহার না থাকলে সার্ভিস sleep করে; পরেরবার খুলতে প্রায় ১ মিনিট লাগতে পারে। Free service-এর local file স্থায়ী নয়, তাই SQLite নয়—Neon Postgres ব্যবহার করা হয়েছে। Render-এর নিজস্ব Free Postgres ৩০ দিন পর expire করে, তাই সেটি বেছে নেবেন না।

Neon Free Plan-এ no-card signup পাওয়া যায়। Free quota: প্রতি project-এ ১ GB storage এবং ১০০ CU-hours/month; সীমা শেষ হলে compute পরবর্তী usage period পর্যন্ত বন্ধ হতে পারে। এটি test/hobby ব্যবহারের জন্য, guaranteed commercial production-এর জন্য নয়।

## ধাপ ১ — Neon Database তৈরি

1. Android Chrome-এ `https://neon.com/` খুলুন।
2. Google বা GitHub দিয়ে Free account তৈরি করুন। কার্ডের তথ্য দেবেন না।
3. `Create project` চাপুন।
4. Project name: `my-iptv` দিন।
5. Region হিসেবে Render-এ পরে যে কাছের region নেবেন, তার সঙ্গে মিল আছে এমন region বেছে নিন; Singapore দেখালে সেটি Bangladesh-এর জন্য কাছাকাছি পছন্দ হতে পারে।
6. Project তৈরি হলে `Connect` চাপুন।
7. Connection string-এ pooled connection বেছে নিন (host-এ `-pooler` লেখা থাকতে পারে)।
8. পুরো PostgreSQL connection string কপি করে নিজের কাছে নিরাপদে রাখুন। এটি password-এর মতো গোপন। Chat বা screenshot-এ পাঠাবেন না।

## ধাপ ২ — GitHub Repository তৈরি

Render GitHub থেকে source code নেয়।

1. `https://github.com/` খুলে account-এ sign in করুন।
2. `New repository` চাপুন।
3. Repository name: `my-iptv-platform` দিন।
4. Visibility: `Private` রাখুন।
5. Create repository চাপুন।
6. এই ZIP extract করা project folder-এর ভেতরের file/folder-গুলো repository root-এ upload করতে হবে। ZIP ফাইলটিকে একা upload করবেন না।
7. `.env`, database file, password, token বা private stream credential কখনো GitHub-এ upload করবেন না। `.gitignore` এ `.env` ও `data/` বাদ দেওয়া আছে।

Android browser থেকে folder upload অসুবিধা হলে আগে GitHub account/repository তৈরি করুন; এরপর আলাদা ধাপে Termux দিয়ে নিরাপদে upload করার নির্দেশনা নেওয়া যাবে।

## ধাপ ৩ — Render-এ Web Service তৈরি

1. `https://render.com/` খুলুন।
2. Free account তৈরি করুন এবং GitHub connect করুন।
3. Dashboard → `New` → `Web Service` নির্বাচন করুন।
4. `my-iptv-platform` private repository নির্বাচন করুন।
5. Runtime/Language: `Python 3` নির্বাচন করুন, Docker নয়।
6. Build Command লিখুন:

   `pip install -r requirements.txt`

7. Start Command লিখুন:

   `uvicorn app.main:app --host 0.0.0.0 --port $PORT`

8. Instance Type: `Free` নির্বাচন করুন।
9. Environment Variables-এ নিচেরগুলো যোগ করুন:

   - `ADMIN_USERNAME` = নিজের পছন্দের admin username
   - `ADMIN_PASSWORD` = শক্তিশালী, অনন্য password
   - `SESSION_SECRET` = কমপক্ষে ৬৪ অক্ষরের random secret
   - `DATABASE_URL` = Neon থেকে নেওয়া pooled PostgreSQL connection string
   - `COOKIE_SECURE` = `true`

10. Create Web Service / Deploy চাপুন। Build সফল হওয়া পর্যন্ত অপেক্ষা করুন।
11. Render একটি HTTPS address দেবে, যেমন `https://my-iptv-platform.onrender.com`। এই address-ই প্রথমে ব্যবহার করবেন।

## ধাপ ৪ — Android-এ অ্যাপের মতো Install

1. Chrome-এ Render HTTPS address খুলুন।
2. Chrome-এর তিন ডট মেনু চাপুন।
3. `Install app` অথবা `Add to Home screen` নির্বাচন করুন।
4. এখন My IPTV ফোনের Home Screen থেকে খোলা যাবে।

## গুরুত্বপূর্ণ সীমাবদ্ধতা ও নিরাপত্তা

- Render Free সার্ভার ১৫ মিনিট নিষ্ক্রিয় থাকলে sleep করে; ২৪/৭ সবসময় সচল থাকে না।
- Render Free filesystem ephemeral; hosted SQLite ব্যবহার করবেন না। Neon Postgres-এ database রাখুন।
- Free quota অতিক্রম করলে service/database সীমিত বা স্থগিত হতে পারে। কোনো unexpected paid usage এড়াতে Billing/Usage page দেখুন এবং payment method যোগ করবেন না।
- DuckDNS-এর `myiptvglobal.duckdns.org` এখনই Render-এ point করবেন না। Render-এর নিজস্ব `onrender.com` URL ব্যবহার করুন। DuckDNS পরে উপযুক্ত স্থায়ী IP/custom DNS hosting হলে বিবেচনা করা যাবে।
- Admin password, Neon connection string, DuckDNS token বা অন্য secret কাউকে দেবেন না।
- শুধু সেই Live TV stream যোগ করবেন যেগুলোর access এবং redistribution-এর স্পষ্ট অনুমতি আপনার আছে। এই software DRM, subscription, login বা geo-restriction bypass করে না।
- বাণিজ্যিক বা ২৪/৭ নির্ভরযোগ্য ব্যবহারের আগে paid always-on hosting, backup, MFA, rate limiting, monitoring এবং security review দরকার।

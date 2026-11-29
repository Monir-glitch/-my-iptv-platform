#!/usr/bin/env bash
set -e
if [ ! -d .venv ]; then python3 -m venv .venv; fi
source .venv/bin/activate
pip install -r requirements.txt
if [ ! -f .env ]; then cp .env.example .env; echo "Created .env. Edit ADMIN_PASSWORD and SESSION_SECRET, then run this script again."; exit 0; fi
uvicorn app.main:app --host 127.0.0.1 --port 8000

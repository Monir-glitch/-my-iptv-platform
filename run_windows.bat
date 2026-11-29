@echo off
if not exist .venv py -m venv .venv
call .venv\Scripts\activate
pip install -r requirements.txt
if not exist .env (
  copy .env.example .env >nul
  echo Created .env. Edit ADMIN_PASSWORD and SESSION_SECRET, then run this file again.
  pause
  exit /b 0
)
uvicorn app.main:app --host 127.0.0.1 --port 8000

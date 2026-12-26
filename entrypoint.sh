#!/bin/sh
set -eu

mkdir -p /app/.streamlit /app/data

# Safely build .streamlit/secrets.toml from Vercel Environment Variables at startup
# so real OAuth secrets are never committed to Git or baked into the Docker image.
python - <<'PY'
import json
import os
from pathlib import Path

client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
client_secret = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
cookie_secret = os.getenv("AUTH_COOKIE_SECRET", "").strip()
redirect_uri = os.getenv("AUTH_REDIRECT_URI", "").strip()

if not redirect_uri:
    vercel_url = os.getenv("VERCEL_PROJECT_PRODUCTION_URL", "").strip() or os.getenv("VERCEL_URL", "").strip()
    if vercel_url:
        host = vercel_url.replace("https://", "").replace("http://", "").rstrip("/")
        redirect_uri = f"https://{host}/oauth2callback"

if client_id and client_secret and cookie_secret and redirect_uri:
    metadata_url = "https://accounts.google.com/.well-known/openid-configuration"
    content = (
        "[auth]\n"
        f"redirect_uri = {json.dumps(redirect_uri)}\n"
        f"cookie_secret = {json.dumps(cookie_secret)}\n\n"
        "[auth.google]\n"
        f"client_id = {json.dumps(client_id)}\n"
        f"client_secret = {json.dumps(client_secret)}\n"
        f"server_metadata_url = {json.dumps(metadata_url)}\n"
    )
    Path("/app/.streamlit/secrets.toml").write_text(content, encoding="utf-8")
    print("Configured .streamlit/secrets.toml from environment variables.")
else:
    print("Google OAuth env vars incomplete; login page will display setup instructions.")
PY

APP_PORT="${PORT:-80}"
echo "Starting Streamlit on port ${APP_PORT}..."
exec streamlit run app.py \
  --server.port="${APP_PORT}" \
  --server.address="0.0.0.0" \
  --server.headless=true \
  --server.enableCORS=false

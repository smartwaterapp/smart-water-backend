#!/bin/sh
set -e

# Start internal Baileys WhatsApp Gateway on port 3001
PORT=3001 AUTH_DIR=/app/wa_gateway/auth_info node /app/wa_gateway/server.js &

# Start FastAPI backend on Render's $PORT
exec uvicorn main:app --host 0.0.0.0 --port "${PORT:-8000}"

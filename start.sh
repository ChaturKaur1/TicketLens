#!/bin/bash
# TicketLens startup script for PS Portal
set -e

echo "Starting TicketLens..."

# Install dependencies if needed
cd /app
pip install --no-cache-dir -r backend/requirements.txt

# Start the app
export PORT=${PORT:-5100}
export PROXY_PREFIX=${PROXY_PREFIX:-/proxy/5100}

echo "Running on port $PORT"
python backend/app.py

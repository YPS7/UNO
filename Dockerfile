FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UNO_HOST=0.0.0.0 \
    UNO_PORT=8787 \
    SQLITE_PATH=/data/uno.db

WORKDIR /app

# Copy both backend and frontend so server.py serves the full PWA cleanly!
COPY backend/ ./backend/
COPY frontend/ ./frontend/

# Ensure fallback directory exists even before a Railway Volume is mounted
RUN mkdir -p /data /app/backend/sandbox_workspace

WORKDIR /app/backend

EXPOSE 8787

CMD ["python", "-m", "app.server"]

# Playwright's official image ships Chromium pre-installed, which avoids
# the biggest deployment headache (Chromium needs ~150 system libraries).
FROM mcr.microsoft.com/playwright/python:v1.49.0-jammy

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY render_core.py main.py ./
COPY static ./static

EXPOSE 8000

# Render/Fly/Railway all set $PORT; fall back to 8000 locally.
CMD uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}


# AI ESTATE AGENT - DOCKER DEPLOYMENT
# Python 3.12 lightweight Linux image

FROM python:3.12-slim

# Avoid unnecessary Python cache files
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PIP_NO_CACHE_DIR=1

# Application directory
WORKDIR /app

# Install Python dependencies first
COPY requirements.txt .

RUN python -m pip install \
    --no-cache-dir \
    -r requirements.txt

# Copy application code
COPY app/ ./app/

# Create an unprivileged Linux user
RUN groupadd --gid 10001 appuser \
    && useradd \
        --uid 10001 \
        --gid 10001 \
        --create-home \
        appuser \
    && mkdir -p /app/data \
    && chown -R appuser:appuser /app

# Run as non-root
USER appuser

EXPOSE 8000

# Container-level health check
HEALTHCHECK --interval=30s \
    --timeout=5s \
    --start-period=20s \
    --retries=3 \
    CMD python -c \
    "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" \
    || exit 1

# Start existing FastAPI application
CMD ["python", "-m", "uvicorn", \
     "app.api:app", \
     "--host", "0.0.0.0", \
     "--port", "8000", \
     "--workers", "1"]

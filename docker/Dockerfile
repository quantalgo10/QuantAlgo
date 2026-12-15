# ============================================
# QuantAlgo backend image (multi-stage)
# Used by: worker, option-chain-nse, local compose
# Build from repo root:
#   docker compose -f docker/docker-compose.yml build
# ============================================

# ---- STAGE 1: BUILDER ----
FROM python:3.11-slim AS builder

RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    g++ \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Lean prod deps — do NOT use the 600+ package dump in requirements.txt
COPY backend/requirements_prod.txt ./requirements.txt
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt


# ---- STAGE 2: RUNTIME ----
FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    HOST=0.0.0.0 \
    PORT=8000 \
    PYTHONPATH=/app:/app/src

RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    curl \
    && rm -rf /var/lib/apt/lists/* \
    && apt-get clean

COPY --from=builder /opt/venv /opt/venv

RUN useradd --create-home --shell /bin/bash appuser
WORKDIR /app

COPY --chown=appuser:appuser backend/ ./

USER appuser

# Default is the main API. Compose overrides command for option-chain (8081).
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD curl -f "http://127.0.0.1:${PORT:-8000}/health" || curl -f "http://127.0.0.1:8081/" || exit 1

EXPOSE 8000 8081

CMD ["uvicorn", "mcx:socket_app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]

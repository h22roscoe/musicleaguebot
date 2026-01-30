# syntax=docker/dockerfile:1
FROM python:3.11-slim

# Basic runtime hygiene
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install uv
RUN pip install --no-cache-dir uv

# Copy dependency manifests first (better layer caching)
COPY pyproject.toml uv.lock ./

# Install deps
RUN uv sync --frozen --no-dev

# Copy the rest of the app
COPY . .

# Start the app (socket mode)
CMD ["uv", "run", "python", "-m", "src.app"]
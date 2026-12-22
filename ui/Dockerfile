FROM python:3.11-slim

# Set working directory
WORKDIR /app

# Install system dependencies including git
RUN apt-get update && apt-get install -y \
    gcc \
    git \
    curl \
    docker.io \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements first for better caching
COPY ui/requirements.txt /app/ui/requirements.txt
RUN pip install --no-cache-dir -r ui/requirements.txt

# Postgres backend deps (psycopg) -- lazy-imported and never used while
# WALKSCAPE_DB_BACKEND=sqlite (the default), so this is zero behavior change for
# the SQLite containers. Baked in so a Postgres cutover only needs an env flip
# and a container recreate -- no image rebuild at cutover time.
COPY requirements-postgres.txt /app/requirements-postgres.txt
RUN pip install --no-cache-dir -r requirements-postgres.txt

# Copy the entire project (needed for util imports)
COPY . /app/

# Create cache directories
RUN mkdir -p /app/util/cache && \
    chmod -R 755 /app/util/cache

# Expose port 6969
EXPOSE 6969

# Set environment variables
ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/app

# Bake git commit info at build time
ARG GIT_COMMIT_DATE=""
ARG GIT_COMMIT_HASH=""
ARG GIT_COMMIT_RELATIVE=""
ENV GIT_COMMIT_DATE=$GIT_COMMIT_DATE
ENV GIT_COMMIT_HASH=$GIT_COMMIT_HASH
ENV GIT_COMMIT_RELATIVE=$GIT_COMMIT_RELATIVE

# Run the FastAPI app with uvicorn. Shell form so WALKSCAPE_UVICORN_WORKERS
# (default 1) can scale workers; >1 needs the in-process SSE state (see
# _optimization_events) made cross-worker first, so it defaults to 1.
CMD ["sh", "-c", "uvicorn ui.app:app --host 0.0.0.0 --port 6969 --workers ${WALKSCAPE_UVICORN_WORKERS:-1}"]

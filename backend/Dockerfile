# syntax=docker/dockerfile:1

# The app image: the FastAPI host, the agents and the built React app.
# Build it from the repository root:
#
#   docker build -f backend/Dockerfile -t fullbook-app .
#
# It builds on arm64 and amd64. Nothing in it is specific to either.

# ---- Stage 1: build the React app ------------------------------------------
# The output is static files, so this stage runs on the build machine's own
# architecture even when the image is built for another one.
FROM --platform=$BUILDPLATFORM node:22-alpine AS web

WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# ---- Stage 2: the Python runtime -------------------------------------------
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# The app runs as this user, not as root. It gets a home directory because
# some libraries expect one they can write to.
RUN groupadd --system --gid 10001 fullbook \
    && useradd --system --uid 10001 --gid fullbook --create-home fullbook

WORKDIR /app/backend

# Install the dependencies first, against an empty package, so that a change
# to the source code does not reinstall them. The install is in development
# mode: Python imports the source tree copied in below, so data files that sit
# beside the code (the policy rules, the SQL) are always the ones in the tree.
#
# constraints.txt pins every package, direct and indirect, so two builds of
# the same commit install the same versions. `make lock` writes it.
COPY backend/pyproject.toml backend/constraints.txt ./
RUN mkdir fullbook \
    && touch fullbook/__init__.py \
    && pip install -c constraints.txt -e .

COPY backend/fullbook ./fullbook
COPY --from=web /web/dist /app/web

# The app serves the built React app from this directory.
ENV WEB_DIR=/app/web

USER fullbook
EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=3s --start-period=60s --retries=6 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=2)"]

CMD ["uvicorn", "fullbook.api.main:app", "--host", "0.0.0.0", "--port", "8000"]

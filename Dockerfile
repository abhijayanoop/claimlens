FROM python:3.12-slim AS base
COPY --from=ghcr.io/astral-sh/uv:0.12.3 /uv /bin/
WORKDIR /app
COPY pyproject.toml uv.lock ./
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1

# The detector service, with torch. Its weights are mounted, not copied in.
FROM base AS detector
# Torch is large: the cache mount keeps its download out of the image and survives a failed build.
ENV UV_LINK_MODE=copy UV_HTTP_RETRIES=10
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --group detector --no-install-project
COPY src src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --group detector
RUN useradd --create-home claimlens
USER claimlens

# The React screens, built to static files that the API serves.
FROM node:24-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web .
RUN npm run build

# The API and the worker. Last, so it is what a plain build makes.
FROM base
RUN uv sync --frozen --no-dev --no-install-project
COPY src src
RUN uv sync --frozen --no-dev
COPY --from=web /web/dist web/dist
RUN useradd claimlens && mkdir /uploads && chown claimlens /uploads
USER claimlens

FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.12.3 /uv /bin/
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src src
RUN uv sync --frozen --no-dev
RUN useradd claimlens && mkdir /uploads && chown claimlens /uploads
USER claimlens
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1

FROM ghcr.io/astral-sh/uv:0.14.0 AS uv
FROM python:3.12-bookworm
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH"
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-build --no-cache
COPY backend/ backend/
COPY shared/ shared/
COPY tests/ tests/
COPY --chown=999:999 infrastructure/ infrastructure/
USER 999:999
RUN mkdir -p /var/tmp/vt/db /var/tmp/vt/broker /var/tmp/vt/writer /var/tmp/vt/reader /var/tmp/vt/api
CMD ["python", "-m", "backend.integrations.mqtt.consumer"]

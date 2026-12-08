FROM ghcr.io/astral-sh/uv:0.13.11@sha256:1ea230654c80de5037be1cee4885211349a1cbae3606d4d69c9bd975783759e1 AS uv
FROM python:3.11.18-slim-bookworm@sha256:ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d1

ENV PYTHONUNBUFFERED=1 PYTHONPATH=/app
WORKDIR /app/backend

COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    uv sync --frozen --no-dev --no-python-downloads --no-cache
COPY backend/*.py ./
COPY backend/migrations ./migrations
COPY contracts /app/contracts
COPY data_platform/projects /app/data_platform/projects
COPY benchmark/final_manifest.json /app/benchmark/final_manifest.json

USER 10001:10001
EXPOSE 8000
CMD ["/app/backend/.venv/bin/python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]

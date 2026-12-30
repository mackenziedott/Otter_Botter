FROM python:3.14-slim

WORKDIR /app

COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

RUN groupadd --system otter && useradd --system --gid otter --home /app otter \
    && mkdir -p /data && chown otter:otter /data

COPY --chown=otter:otter src/ src/
COPY --chown=otter:otter assets/ assets/

RUN uv sync --frozen --no-dev --no-editable && chown -R otter:otter /app/.venv

ENV PATH="/app/.venv/bin:$PATH"

USER otter

CMD ["python", "-m", "otter_bot"]

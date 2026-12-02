# =============================================================================
#  Pasarela de notificaciones (alertas MQTT → Telegram)
# =============================================================================

# --- Etapa 1: construir el entorno virtual con uv ---------------------------------
FROM python:3.12-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:0.9.17 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

# uv necesita el pyproject.toml de todos los miembros del workspace para validar uv.lock,
# aunque solo se instale uno
COPY uv.lock pyproject.toml ./
COPY common/pyproject.toml common/pyproject.toml
COPY maintenance/pyproject.toml maintenance/pyproject.toml
COPY notifier/pyproject.toml notifier/pyproject.toml
RUN uv sync --frozen --no-dev --package notifier --no-install-workspace

COPY common common
COPY notifier notifier
RUN uv sync --frozen --no-dev --package notifier --no-editable

# --- Etapa 2: imagen final, mínima y sin root ---------------------------------------
FROM python:3.12-slim

RUN useradd --create-home --uid 10001 notifier
WORKDIR /app

COPY --from=builder --chown=notifier /app/.venv /app/.venv

# usuarios.json no va en la imagen: tiene datos personales y se monta como volumen
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    USERS_FILE=/app/usuarios.json

USER notifier

CMD ["notifier"]
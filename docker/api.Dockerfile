# syntax=docker/dockerfile:1
# Image de l'API FastAPI et du worker (section 6.2). Les dépendances sont
# installées par uv (versions de uv.lock), pris dans sa propre étape ; l'image finale ne
# contient que l'environnement Python et le code, et tourne avec un utilisateur non root.
ARG PYTHON_IMAGE=python:3.11-slim-bookworm

FROM ghcr.io/astral-sh/uv:0.13.5 AS uv

FROM ${PYTHON_IMAGE}
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONPATH=/app/src:/app \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HF_HOME=/app/data/hf-cache \
    MPLCONFIGDIR=/tmp/matplotlib
RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin aegis
# uv est monté le temps de l'installation : ni uv ni son cache ne restent dans l'image, et les
# paquets sont écrits une seule fois (un `COPY --from=builder` les écrivait deux fois).
# Extra `serve` : servir v1 et v3 (ONNX), amorcer v1, dérive, données de démo ; sans torch.
COPY pyproject.toml uv.lock README.md /build/
RUN --mount=type=bind,from=uv,source=/uv,target=/usr/local/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    cd /build && UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    uv sync --frozen --no-dev --extra serve --no-install-project
WORKDIR /app
COPY alembic.ini params.yaml dvc.lock ./
COPY migrations/ migrations/
COPY src/ src/
COPY api/ api/
COPY scripts/ scripts/
COPY docker/api-entrypoint.sh /usr/local/bin/api-entrypoint
# Dossiers écrits à l'exécution (données de démo, amorçage du modèle) : à l'utilisateur aegis.
RUN mkdir -p data models reports && chown aegis:aegis data models reports \
 && chmod 0555 /usr/local/bin/api-entrypoint
ARG GIT_COMMIT=inconnu
ENV GIT_COMMIT=${GIT_COMMIT}
USER aegis
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=5 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/v1/health', timeout=4)"]
ENTRYPOINT ["api-entrypoint"]

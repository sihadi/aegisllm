# syntax=docker/dockerfile:1
# Interface Streamlit (section 6.2). Ne parle qu'à l'API : ni base de données, ni secret.
ARG PYTHON_IMAGE=python:3.11-slim-bookworm

FROM ghcr.io/astral-sh/uv:0.13.5 AS uv

FROM ${PYTHON_IMAGE}
ENV PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin aegis
# uv est monté le temps de l'installation : ni uv ni son cache ne restent dans l'image, et les
# paquets sont écrits une seule fois (un `COPY --from=builder` les écrivait deux fois).
COPY pyproject.toml uv.lock README.md /build/
RUN --mount=type=bind,from=uv,source=/uv,target=/usr/local/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    cd /build && UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    uv sync --frozen --no-dev --extra ui --no-install-project
WORKDIR /app
COPY .streamlit/ .streamlit/
COPY ui/ ui/
USER aegis
EXPOSE 8501
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=5 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8501/_stcore/health', timeout=4)"]
CMD ["streamlit", "run", "ui/streamlit_app.py", "--server.port=8501", "--server.address=0.0.0.0", \
     "--server.headless=true", "--server.enableCORS=true", "--server.enableXsrfProtection=true"]

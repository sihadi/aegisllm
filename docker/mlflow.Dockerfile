# Serveur de suivi MLflow (métadonnées PostgreSQL, artefacts MinIO).
FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN pip install mlflow==3.18.2 psycopg2-binary==2.9.10 boto3==1.43.117 \
 && useradd --create-home --uid 10001 mlflow
USER mlflow
WORKDIR /home/mlflow
EXPOSE 5000

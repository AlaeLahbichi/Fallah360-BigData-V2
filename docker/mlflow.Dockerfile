# Serveur MLflow : l'image officielle n'a ni psycopg (PostgreSQL) ni boto3 (MinIO).
# Même version que le client (requirements.txt), sinon le registre peut mal se comporter.
FROM python:3.11-slim
ARG MLFLOW_VERSION=3.18.0
RUN pip install --no-cache-dir "mlflow==${MLFLOW_VERSION}" "psycopg[binary]" boto3
EXPOSE 5000

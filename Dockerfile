# Image de l'API Fellah360 · HydroTwin : FastAPI + Uvicorn.
#   docker build -t fellah360-api:0.3 .
#   docker compose up -d --build api            (voir docker-compose.yml)
# Backend Spark (étape 9) : Java 21 + PySpark (Spark SQL sur Delta Lake, modèles MLlib du registre MLflow).
# Les connecteurs Delta / S3 / Kafka sont téléchargés au premier démarrage (Maven Central → ~/.ivy2).
FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends openjdk-21-jre-headless procps \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MLFLOW_ENABLE_ARTIFACTS_PROGRESS_BAR=false MLFLOW_DISABLE_AGENT_HINT=1

WORKDIR /app

# 1. Dépendances d'abord : elles changent rarement, cette couche reste en cache.
#    --no-deps : la liste est déjà complète et figée (pip-compile).
COPY requirements-api.txt .
RUN pip install --no-deps -r requirements-api.txt

# 2. Le code ensuite : il change souvent, seules ces couches sont reconstruites.
COPY params.yaml .
COPY src/ src/
COPY api/ api/

# Pas de root dans le conteneur
RUN useradd --create-home --uid 1000 api
USER api

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=180s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=4)"
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]

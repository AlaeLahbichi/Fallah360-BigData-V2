# Image de l'API de prévision Fellah360 (phase 6) : FastAPI + Uvicorn, sans Java ni H2O (scoreur H2O à part).
#   docker build -t fellah360-api:0.1 .
#   docker compose up -d --build api            (avec MLflow et le scoreur H2O ; voir docker-compose.yml)
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MLFLOW_ENABLE_ARTIFACTS_PROGRESS_BAR=false MLFLOW_DISABLE_AGENT_HINT=1 \
    API_DONNEES=/app/data/processed

# libgomp : calcul parallèle de LightGBM et XGBoost
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app

# 1. Dépendances d'abord : elles changent rarement, cette couche reste en cache.
#    --no-deps : la liste est déjà complète et figée (pip-compile) ; évite les paquets GPU de XGBoost sous Linux.
COPY requirements-api.txt .
RUN pip install --no-deps -r requirements-api.txt

# 2. Le code ensuite : il change souvent, seules ces couches sont reconstruites.
COPY src/ src/
COPY api/ api/

# Pas de root dans le conteneur
RUN useradd --create-home --uid 1000 api
USER api

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=90s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=4)"
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]

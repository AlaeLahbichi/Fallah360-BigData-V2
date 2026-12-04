# Scoreur H2O (phase 6) : Java + H2O, pour les champions H2O, À PART de l'image de l'API.
# L'export MOJO / POJO est payant depuis H2O 3.46.0.12 : on sert le modèle binaire H2O de l'entraînement.
# Debian bookworm : Java 17 (H2O 3.46 n'accepte pas les Java trop récents).
FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MLFLOW_ENABLE_ARTIFACTS_PROGRESS_BAR=false MLFLOW_DISABLE_AGENT_HINT=1 H2O_MEMOIRE=1G

RUN apt-get update && apt-get install -y --no-install-recommends openjdk-17-jre-headless \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app

COPY requirements-scoreur.txt .
RUN pip install --no-deps -r requirements-scoreur.txt

COPY api/__init__.py api/scoreur_h2o.py api/

RUN useradd --create-home --uid 1000 h2o
USER h2o

EXPOSE 8001
HEALTHCHECK --interval=15s --timeout=5s --start-period=120s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8001/health', timeout=4)"
CMD ["uvicorn", "api.scoreur_h2o:app", "--host", "0.0.0.0", "--port", "8001"]

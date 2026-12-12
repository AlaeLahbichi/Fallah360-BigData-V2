#!/bin/bash
# Lance toute la plateforme Fellah360 · HydroTwin (Big Data).
#
#   ./start.sh            mode local (Docker Compose), le plus léger :
#       1. Docker Desktop (démarré s'il est éteint)
#       2. Docker Compose : PostgreSQL, MinIO (lac bronze / silver / gold), MLflow (5000), Kafka (9094),
#          API backend Spark (8000), Node-RED (1880), Mailpit (8025)
#       3. Prefect : serveur (4200) + flows planifiés (collecte, producteur, gold, surveillance, maintenance,
#          réentraînement)
#       4. Spark Structured Streaming en continu (Kafka → bronze → silver → prévisions → alertes)
#       5. plateforme web de test (3000)
#       6. application mobile sur le téléphone branché en USB : reconstruite et réinstallée SEULEMENT si le code
#          mobile, ses dépendances ou les mots de passe de test ont changé ; sinon simplement relancée
#
#   ./start.sh --k8s      la plateforme dans le cluster Kubernetes kind « fellah360 » (étape 14) :
#       Kafka, MLflow, API Spark ×2, streaming, web, Prefect dans le cluster ; PostgreSQL, MinIO, Node-RED et
#       Mailpit restent dans Docker Compose. Ports : API 18000, web 13000, MLflow 15000, Prefect 4200, Kafka 19094.
#       (Les services Compose doublons — API, MLflow, Kafka — sont arrêtés : la mémoire de Docker ne suffit pas
#       pour les deux.)
#
# Options : --k8s, --sans-web, --sans-mobile, --sans-streaming
# Journaux : .run/*.log      Arrêter : ./stop.sh
set -uo pipefail
cd "$(dirname "$0")"

K8S=0; SANS_WEB=0; SANS_MOBILE=0; SANS_STREAMING=0
for arg in "$@"; do
  case "$arg" in
    --k8s) K8S=1 ;;
    --sans-web) SANS_WEB=1 ;;
    --sans-mobile) SANS_MOBILE=1 ;;
    --sans-streaming) SANS_STREAMING=1 ;;
    *) echo "Option inconnue : $arg (options : --k8s, --sans-web, --sans-mobile, --sans-streaming)" >&2; exit 2 ;;
  esac
done

ADB="$HOME/Library/Android/sdk/platform-tools/adb"
PAQUET_ANDROID="ma.fellah360.fellah360"
PY=".venv/bin/python"
RUN=".run"
mkdir -p "$RUN"

etape() { printf '\n== %s\n' "$1"; }

# Attend qu'une adresse réponde (n'importe quel code HTTP compte) : url, délai en secondes, libellé
attendre() {
  local url=$1 delai=$2 libelle=$3
  for _ in $(seq 1 "$delai"); do
    if curl -s -o /dev/null "$url"; then echo "$libelle prêt ($url)"; return 0; fi
    sleep 1
  done
  echo "$libelle ne répond pas après $delai s ($url)" >&2
  return 1
}

# Lance une commande en arrière-plan, détachée du terminal ; pid dans .run/<nom>.pid, journal dans .run/<nom>.log
lancer_fond() {
  local nom=$1; shift
  nohup "$@" > "$RUN/$nom.log" 2>&1 &
  echo $! > "$RUN/$nom.pid"
  echo "$nom lancé (pid $!, journal : $RUN/$nom.log)"
}

en_marche() { pgrep -f "$1" >/dev/null 2>&1; }
port_pris() { lsof -ti tcp:"$1" -sTCP:LISTEN >/dev/null 2>&1; }

telephone_branche() {
  [ -x "$ADB" ] && "$ADB" devices 2>/dev/null | awk 'NR > 1 && $2 == "device" { t = 1 } END { exit !t }'
}

# --- 0. prérequis ----------------------------------------------------------------------------------------------------
etape "Prérequis"
test -f .env || { echo ".env absent : cp .env.example .env, puis remplir les mots de passe" >&2; exit 1; }
test -x "$PY" || { echo ".venv absent : make setup" >&2; exit 1; }

etape "Docker Desktop"
if ! docker info >/dev/null 2>&1; then
  echo "Docker Desktop démarre…"
  open -a Docker
  for _ in $(seq 1 120); do docker info >/dev/null 2>&1 && break; sleep 1; done
fi
docker info >/dev/null 2>&1 || { echo "Docker ne répond pas : lancez Docker Desktop puis relancez ./start.sh" >&2; exit 1; }
echo "Docker prêt"

if [ "$K8S" -eq 0 ]; then
  # ================================================ mode local ====================================================
  if docker ps --format '{{.Names}}' | grep -qx fellah360-control-plane; then
    docker stop fellah360-control-plane >/dev/null && echo "cluster kind mis en pause (mode local : ports et mémoire libérés)"
  fi
  etape "Services Docker Compose (socle, API Spark, alertes)"
  make services || exit 1
  make docker-api || exit 1
  make alertes || exit 1
  attendre http://127.0.0.1:5000 90 "MLflow" || true
  attendre http://127.0.0.1:8000/health 300 "API" || exit 1
  PORT_API=8000
  PREFECT_ENV=()

  etape "Prefect (serveur local)"
  if curl -s -o /dev/null http://127.0.0.1:4200/api/health; then
    echo "Prefect déjà en marche"
  else
    lancer_fond prefect .venv/bin/prefect server start
    attendre http://127.0.0.1:4200/api/health 90 "Prefect" || exit 1
  fi

  etape "Spark Structured Streaming (continu)"
  if [ "$SANS_STREAMING" -eq 1 ]; then
    echo "ignoré (--sans-streaming)"
  elif en_marche "src.spark.streaming"; then
    echo "déjà en marche"
  else
    lancer_fond streaming env SPARK_DRIVER_MEMORY=3g "$PY" -m src.spark.streaming
  fi
else
  # ================================================ mode Kubernetes ===============================================
  etape "Services Docker Compose gardés hors du cluster (PostgreSQL, MinIO, Node-RED, Mailpit)"
  docker compose stop api mlflow kafka >/dev/null 2>&1 || true      # doublons du cluster
  pkill -f "src.spark.streaming" 2>/dev/null && echo "streaming local arrêté (le cluster a le sien)"
  # le cluster publie son propre Prefect sur le port 4200 : serveur local et flows arrêtés (relancés plus bas)
  pkill -f "src.flows.deploiements" 2>/dev/null && echo "flows locaux arrêtés"
  pkill -f "prefect server start" 2>/dev/null && echo "serveur Prefect local arrêté"
  for _ in $(seq 1 15); do lsof -ti tcp:4200 -sTCP:LISTEN >/dev/null 2>&1 || break; sleep 1; done
  docker compose up -d postgres minio minio-init || exit 1
  NODERED_KAFKA=host.docker.internal:19095 docker compose up -d --no-deps --force-recreate nodered mailpit || exit 1

  etape "Cluster Kubernetes (kind)"
  if kind get clusters 2>/dev/null | grep -qx fellah360; then
    docker start fellah360-control-plane >/dev/null 2>&1 || true
    echo "cluster « fellah360 » déjà créé : redémarré"
    for _ in $(seq 1 60); do kubectl --context kind-fellah360 get nodes >/dev/null 2>&1 && break; sleep 2; done
  else
    make k8s-cluster || exit 1
  fi
  make k8s-images || exit 1              # couches Docker en cache : rapide si rien n'a changé
  kubectl --context kind-fellah360 apply -f k8s/manifestes/00-base.yaml >/dev/null || exit 1
  make k8s-secret || exit 1
  make k8s-deployer || echo "déploiement incomplet (voir make k8s-statut)" >&2
  make k8s-statut || true
  attendre http://127.0.0.1:18000/health 600 "API (cluster)" || true
  attendre http://127.0.0.1:4200/api/health 180 "Prefect (cluster)" || exit 1
  PORT_API=18000
  # les flows du Mac parlent au Kafka et au MLflow du cluster ; checkpoints du streaming du cluster
  PREFECT_ENV=(KAFKA_BOOTSTRAP=localhost:19094 FLUX_CHECKPOINTS=k8s MLFLOW_TRACKING_URI=http://localhost:15000)
fi

# --- flows Prefect (communs aux deux modes) --------------------------------------------------------------------------
etape "Flows Prefect planifiés"
if en_marche "src.flows.deploiements"; then
  echo "déjà en marche"
else
  lancer_fond flows env "${PREFECT_ENV[@]+"${PREFECT_ENV[@]}"}" "$PY" -m src.flows.deploiements
fi

# --- web --------------------------------------------------------------------------------------------------------------
etape "Plateforme web"
if [ "$SANS_WEB" -eq 1 ]; then
  echo "ignorée (--sans-web)"
elif [ "$K8S" -eq 1 ]; then
  attendre http://127.0.0.1:13000/connexion 180 "Plateforme web (cluster)" || true
elif port_pris 3000; then
  echo "port 3000 déjà utilisé : la plateforme web tourne déjà"
else
  lancer_fond web make web-demo
  attendre http://localhost:3000 180 "Plateforme web" || echo "voir $RUN/web.log" >&2
fi

# --- mobile -----------------------------------------------------------------------------------------------------------
etape "Application mobile"
if [ "$SANS_MOBILE" -eq 1 ]; then
  echo "ignorée (--sans-mobile)"
elif telephone_branche; then
  # Empreinte : code et ressources mobiles, dépendances (pubspec), mots de passe de test. Inchangée et appli déjà
  # installée → ni reconstruction ni réinstallation, l'application est seulement relancée.
  EMPREINTE=$({
    find mobile/lib mobile/assets mobile/android/app/src -type f -print0 2>/dev/null | sort -z | xargs -0 shasum
    shasum mobile/pubspec.yaml mobile/pubspec.lock 2>/dev/null
    grep -E '^API_MDP_' .env | shasum
  } | shasum | cut -d' ' -f1)
  EMPREINTE_INSTALLEE=$(cat "$RUN/apk.empreinte" 2>/dev/null || true)
  INSTALLEE=$("$ADB" shell pm path "$PAQUET_ANDROID" 2>/dev/null | grep -c '^package:' || true)
  if [ "$EMPREINTE" = "$EMPREINTE_INSTALLEE" ] && [ "${INSTALLEE:-0}" -gt 0 ]; then
    echo "application déjà à jour sur le téléphone : pas de reconstruction ni de réinstallation"
  elif make mobile-test-apk; then
    echo "$EMPREINTE" > "$RUN/apk.empreinte"
    echo "nouveautés détectées : APK reconstruit et installé"
  else
    echo "échec de la construction ou de l'installation de l'APK (voir ci-dessus)" >&2
  fi
  # le téléphone appelle localhost:8000 : redirigé vers l'API du mode choisi (adb reverse, à refaire à chaque
  # branchement ; après make mobile-test-apk qui pose 8000 → 8000)
  "$ADB" reverse tcp:8000 tcp:"$PORT_API" >/dev/null && echo "téléphone : localhost:8000 → API du Mac (port $PORT_API)"
  "$ADB" shell monkey -p "$PAQUET_ANDROID" -c android.intent.category.LAUNCHER 1 >/dev/null 2>&1 \
    && echo "application lancée sur le téléphone"
else
  echo "aucun téléphone Android en USB (débogage USB activé ?) : application mobile ignorée"
fi

# --- résumé -----------------------------------------------------------------------------------------------------------
etape "Plateforme prête"
if [ "$K8S" -eq 0 ]; then
  cat <<'FIN'
  Plateforme web      http://localhost:3000
  API (backend Spark) http://localhost:8000/docs
  MLflow              http://localhost:5000
  Prefect             http://localhost:4200
  Node-RED            http://localhost:1880
  Mailpit (e-mails)   http://localhost:8025
  Journaux            .run/*.log
  Arrêter             ./stop.sh
FIN
else
  cat <<'FIN'
  Plateforme web      http://localhost:13000
  API (backend Spark) http://localhost:18000/docs
  MLflow              http://localhost:15000
  Prefect             http://localhost:4200
  Node-RED            http://localhost:1880
  Mailpit (e-mails)   http://localhost:8025
  État du cluster     make k8s-statut
  Arrêter             ./stop.sh
FIN
fi

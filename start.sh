#!/bin/bash
# Lance toute la plateforme Fellah360 · HydroTwin :
#   1. Docker Desktop (démarré s'il est éteint)
#   2. services Docker Compose : PostgreSQL, MinIO, MLflow, API (8000), scoreur H2O, Node-RED, ntfy, Mailpit
#   3. cluster Kubernetes local kind « fellah360 » : images, secret, manifestes (ports 18000, 13000, 15000, 4200)
#   4. plateforme web de test sur http://localhost:3000 (en arrière-plan, journal dans .run/web.log)
#   5. application mobile : APK de test reconstruit, réinstallé et relancé sur le téléphone branché en USB
#
# Usage : ./start.sh [--sans-k8s] [--sans-mobile]
set -uo pipefail
cd "$(dirname "$0")"

SANS_K8S=0
SANS_MOBILE=0
for arg in "$@"; do
  case "$arg" in
    --sans-k8s) SANS_K8S=1 ;;
    --sans-mobile) SANS_MOBILE=1 ;;
    *) echo "Option inconnue : $arg (options : --sans-k8s, --sans-mobile)" >&2; exit 2 ;;
  esac
done

ADB="$HOME/Library/Android/sdk/platform-tools/adb"
PAQUET_ANDROID="ma.fellah360.fellah360"
RUN_DIR=".run"
mkdir -p "$RUN_DIR"

etape() { printf '\n== %s\n' "$1"; }

# Attend qu'une adresse réponde (n'importe quel code HTTP compte) : url, délai en secondes, libellé
attendre() {
  local url=$1 delai=$2 libelle=$3
  for _ in $(seq 1 "$delai"); do
    if curl -s -o /dev/null "$url"; then
      echo "$libelle prêt ($url)"
      return 0
    fi
    sleep 1
  done
  echo "$libelle ne répond pas après $delai s ($url)" >&2
  return 1
}

telephone_branche() {
  "$ADB" devices 2>/dev/null | awk 'NR > 1 && $2 == "device" { trouve = 1 } END { exit !trouve }'
}

etape "Prérequis"
test -f .env || { echo ".env absent : cp .env.example .env, puis remplir les mots de passe" >&2; exit 1; }

etape "Docker Desktop"
if ! docker info >/dev/null 2>&1; then
  echo "Docker Desktop démarre…"
  open -a Docker
  for _ in $(seq 1 120); do
    docker info >/dev/null 2>&1 && break
    sleep 1
  done
fi
docker info >/dev/null 2>&1 || { echo "Docker ne répond pas : lancez Docker Desktop puis relancez ./start.sh" >&2; exit 1; }
echo "Docker prêt"

etape "Services Docker Compose"
make services || exit 1
make docker-api || exit 1
make alertes || exit 1
attendre http://127.0.0.1:5000 90 "MLflow" || true
attendre http://127.0.0.1:8000/docs 180 "API de prévision" || exit 1

if [ "$SANS_K8S" -eq 0 ]; then
  etape "Cluster Kubernetes (kind)"
  if kind get clusters 2>/dev/null | grep -qx fellah360; then
    docker start fellah360-control-plane >/dev/null 2>&1 || true
    echo "cluster « fellah360 » déjà créé"
  else
    make k8s-cluster || exit 1
  fi
  make k8s-images || exit 1
  # Le namespace « fellah360 » est défini dans 00-base.yaml : il doit exister avant le secret
  kubectl --context kind-fellah360 apply -f k8s/manifestes/00-base.yaml >/dev/null || exit 1
  make k8s-secret || exit 1
  make k8s-deployer || echo "déploiement Kubernetes incomplet (voir make k8s-statut)" >&2
  make k8s-statut || true
else
  etape "Cluster Kubernetes ignoré (--sans-k8s)"
fi

etape "Flows Prefect (planifications, surveillance, réentraînement)"
if [ "$SANS_K8S" -eq 1 ]; then
  echo "ignorés (--sans-k8s : Prefect tourne dans le cluster)"
elif attendre http://127.0.0.1:4200/api/health 180 "Prefect"; then
  if pgrep -f "src.flows.servir" >/dev/null; then
    echo "flows déjà en marche"
  else
    # make flows inscrit les 9 déploiements puis reste ouvert : lancé en arrière-plan, journal dans .run/flows.log
    (nohup make flows > "$RUN_DIR/flows.log" 2>&1 &)
    sleep 5
    echo "flows inscrits et en marche (journal : $RUN_DIR/flows.log)"
  fi
else
  echo "Prefect ne répond pas : make flows non lancé" >&2
fi

etape "Plateforme web (test)"
if lsof -ti tcp:3000 -sTCP:LISTEN >/dev/null 2>&1; then
  echo "port 3000 déjà utilisé : la plateforme web tourne peut-être déjà"
else
  # make web-demo lit les mots de passe de test dans .env ; le journal part dans .run/web.log
  (nohup make web-demo > "$RUN_DIR/web.log" 2>&1 &)
  attendre http://localhost:3000 180 "Plateforme web" || echo "voir $RUN_DIR/web.log" >&2
fi

etape "Application mobile"
if [ "$SANS_MOBILE" -eq 1 ]; then
  echo "ignorée (--sans-mobile)"
elif telephone_branche; then
  # Empreinte des sources mobiles et des mots de passe de test : si elle n'a pas changé depuis la dernière
  # installation et que l'application est déjà sur le téléphone, on ne reconstruit ni ne réinstalle rien.
  EMPREINTE=$({
    find mobile/lib mobile/assets mobile/android/app/src -type f -print0 2>/dev/null | sort -z | xargs -0 shasum
    grep -E '^API_MDP_' .env | shasum
  } | shasum | cut -d' ' -f1)
  EMPREINTE_INSTALLEE=$(cat "$RUN_DIR/apk.empreinte" 2>/dev/null || true)
  INSTALLEE=$("$ADB" shell pm path "$PAQUET_ANDROID" 2>/dev/null | grep -c '^package:' || true)
  # adb reverse ne survit pas à une déconnexion : on le remet dans tous les cas
  "$ADB" reverse tcp:8000 tcp:8000 >/dev/null
  "$ADB" reverse tcp:8090 tcp:8090 >/dev/null
  if [ "$EMPREINTE" = "$EMPREINTE_INSTALLEE" ] && [ "${INSTALLEE:-0}" -gt 0 ]; then
    echo "application déjà à jour sur le téléphone : pas de reconstruction ni de réinstallation"
  elif make mobile-test-apk; then
    echo "$EMPREINTE" > "$RUN_DIR/apk.empreinte"
    echo "APK reconstruit et installé"
  else
    echo "échec de la construction ou de l'installation de l'APK" >&2
  fi
  if [ "${INSTALLEE:-0}" -gt 0 ] || [ -f "$RUN_DIR/apk.empreinte" ]; then
    "$ADB" shell monkey -p "$PAQUET_ANDROID" -c android.intent.category.LAUNCHER 1 >/dev/null && echo "application lancée"
  fi
else
  echo "aucun téléphone Android en USB (débogage USB activé ?) : application mobile ignorée"
fi

etape "Plateforme prête"
cat <<'FIN'
  Plateforme web      http://localhost:3000
  API de prévision    http://localhost:8000/docs
  MLflow              http://localhost:5000
  Prefect             http://localhost:4200 (après make flows)
  Node-RED            http://localhost:1880
  Mailpit (e-mails)   http://localhost:8025
  Arrêter             ./stop.sh
FIN

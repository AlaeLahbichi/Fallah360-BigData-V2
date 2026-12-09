#!/bin/bash
# Arrête la plateforme Fellah360 · HydroTwin et libère ses ports, conteneurs et images.
# Ne touche pas aux autres conteneurs de la machine (ex. n8n, projetx).
#
# Usage : ./stop.sh [--purge]
#   --purge : supprime aussi les volumes (base PostgreSQL du registre MLflow, stockage MinIO).
#             Irréversible : sans cette option, les données sont conservées.
set -uo pipefail
cd "$(dirname "$0")"

PURGE=0
for arg in "$@"; do
  case "$arg" in
    --purge) PURGE=1 ;;
    *) echo "Option inconnue : $arg (option : --purge)" >&2; exit 2 ;;
  esac
done

ADB="$HOME/Library/Android/sdk/platform-tools/adb"
PAQUET_ANDROID="ma.fellah360.fellah360"
PORTS_PROJET="1880 3000 4200 5000 5433 8000 8001 8025 8090 9000 9001 13000 15000 18000"
# Images tirées par le projet (à garder alignées avec docker-compose.yml et k8s/manifestes)
IMAGES_TIERS="postgres:16 pgsty/minio:latest pgsty/mc:latest nodered/node-red:4.1 binwiederhier/ntfy:v2.14.0 axllent/mailpit:v1.27 prefecthq/prefect:3.9.6-python3.11"

etape() { printf '\n== %s\n' "$1"; }

# Ferme le processus qui écoute sur un port, sauf les processus Docker (qui se ferment avec leurs conteneurs)
liberer_port() {
  local port=$1 pid nom
  for pid in $(lsof -ti tcp:"$port" -sTCP:LISTEN 2>/dev/null); do
    nom=$(ps -o comm= -p "$pid" 2>/dev/null)
    case "$nom" in
      *docker*|*vpnkit*) continue ;;
    esac
    kill "$pid" 2>/dev/null && echo "port $port : processus « $nom » (pid $pid) arrêté"
  done
}

etape "Plateforme web et API locale"
liberer_port 3000
liberer_port 8001
liberer_port 8000
rm -f .run/web.pid

etape "Application mobile"
if "$ADB" devices 2>/dev/null | awk 'NR > 1 && $2 == "device" { trouve = 1 } END { exit !trouve }'; then
  "$ADB" shell am force-stop "$PAQUET_ANDROID" >/dev/null 2>&1 && echo "application arrêtée sur le téléphone"
  "$ADB" reverse --remove-all >/dev/null 2>&1 && echo "redirections adb supprimées"
else
  echo "aucun téléphone en USB : rien à arrêter côté mobile"
fi

etape "Flows Prefect"
if pkill -f "src.flows.servir" 2>/dev/null; then
  echo "flows Prefect arrêtés"
else
  echo "aucun flow Prefect en marche"
fi
pkill -f "make flows" 2>/dev/null || true

etape "Cluster Kubernetes (kind)"
if kind get clusters 2>/dev/null | grep -qx fellah360; then
  kind delete cluster --name fellah360 && echo "cluster « fellah360 » supprimé"
else
  echo "cluster « fellah360 » absent"
fi

etape "Services Docker Compose"
if [ "$PURGE" -eq 1 ]; then
  docker compose down --remove-orphans -v
else
  docker compose down --remove-orphans
fi

etape "Images du projet"
# Images construites par le projet
IMAGES_PROJET=$(docker images --format '{{.Repository}}:{{.Tag}}' 2>/dev/null | grep -E '^(fellah360-|projet_mlops-)' || true)
# Image de noeud du cluster kind, gardée si un autre cluster kind existe encore
IMAGES_KIND=""
if [ -z "$(kind get clusters 2>/dev/null)" ]; then
  IMAGES_KIND=$(docker images --format '{{.Repository}}:{{.Tag}}' 2>/dev/null | grep -E '^kindest/node:' || true)
fi
for img in $IMAGES_PROJET $IMAGES_TIERS $IMAGES_KIND; do
  # Sans -f : une image encore utilisée par un autre conteneur est gardée
  if docker image inspect "$img" >/dev/null 2>&1; then
    if docker rmi "$img" >/dev/null 2>&1; then
      echo "image supprimée : $img"
    else
      echo "image gardée (utilisée ailleurs) : $img"
    fi
  fi
done

etape "Ports libres"
restants=0
for port in $PORTS_PROJET; do
  if lsof -ti tcp:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
    echo "encore utilisé : port $port"
    restants=1
  fi
done
[ "$restants" -eq 0 ] && echo "tous les ports du projet sont libres"

etape "Plateforme arrêtée"
if [ "$PURGE" -eq 1 ]; then
  echo "volumes supprimés (--purge) : les données MLflow et MinIO sont effacées"
else
  echo "données conservées (volumes PostgreSQL et MinIO). Pour les effacer : ./stop.sh --purge"
fi

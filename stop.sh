#!/bin/bash
# Arrête toute la plateforme Fellah360 · HydroTwin et libère ses ports. Ne touche pas aux conteneurs des autres
# projets de la machine.
#
#   ./stop.sh              arrête tout : application mobile, web, Prefect (serveur + flows), streaming et calculs
#                          Spark, Docker Compose ; supprime les conteneurs, le cluster kind et les images Docker du
#                          projet (place disque). Le prochain ./start.sh retélécharge et reconstruit tout (plus long,
#                          connexion Internet nécessaire). Les données (volumes) et l'application installée sont gardées.
#   ./stop.sh --rapide     arrête seulement : cluster kind mis en pause, conteneurs et images gardés ; le prochain
#                          ./start.sh est rapide.
#   ./stop.sh --purge      comme ./stop.sh, et supprime aussi les volumes (registre MLflow, lac MinIO, Kafka).
#                          Irréversible.
set -uo pipefail
cd "$(dirname "$0")"

NETTOYER=1; PURGE=0
for arg in "$@"; do
  case "$arg" in
    --rapide) NETTOYER=0 ;;
    --nettoyer) NETTOYER=1 ;;                     # ancien nom : c'est maintenant le comportement par défaut
    --purge) PURGE=1; NETTOYER=1 ;;
    *) echo "Option inconnue : $arg (options : --rapide, --purge)" >&2; exit 2 ;;
  esac
done

ADB="$HOME/Library/Android/sdk/platform-tools/adb"
PAQUET_ANDROID="ma.fellah360.fellah360"
RUN=".run"
# Ports du projet : web 3000, API 8000, MLflow 5000, PostgreSQL 5433, MinIO 9000/9001, Kafka 9094, Node-RED 1880,
# Mailpit 8025, Prefect 4200, interfaces Spark 4040-4043, cluster kind 13000/15000/18000/19094/19095
PORTS_PROJET="1880 3000 4040 4041 4042 4043 4200 5000 5433 8000 8025 9000 9001 9094 13000 15000 18000 19094 19095"
IMAGES_TIERS="postgres:16 pgsty/minio:latest pgsty/mc:latest apache/kafka:4.3.2 nodered/node-red:4.1 axllent/mailpit:v1.27 prefecthq/prefect:3.9.6-python3.11"

etape() { printf '\n== %s\n' "$1"; }

# Arrête un processus du projet (motif de sa ligne de commande) : SIGTERM, puis SIGKILL après 10 s
arreter() {
  local motif=$1 libelle=$2
  if pgrep -f "$motif" >/dev/null 2>&1; then
    pkill -f "$motif" 2>/dev/null
    for _ in $(seq 1 10); do pgrep -f "$motif" >/dev/null 2>&1 || break; sleep 1; done
    pkill -9 -f "$motif" 2>/dev/null || true
    echo "$libelle arrêté"
  fi
}

# Ferme le processus qui écoute sur un port, sauf Docker (ses ports se ferment avec les conteneurs)
liberer_port() {
  local port=$1 pid nom
  for pid in $(lsof -ti tcp:"$port" -sTCP:LISTEN 2>/dev/null); do
    nom=$(ps -o comm= -p "$pid" 2>/dev/null)
    case "$nom" in *docker*|*vpnkit*|*com.docker*) continue ;; esac
    kill "$pid" 2>/dev/null && echo "port $port : processus « $nom » (pid $pid) arrêté"
  done
}

etape "Application mobile"
if [ -x "$ADB" ] && "$ADB" devices 2>/dev/null | awk 'NR > 1 && $2 == "device" { t = 1 } END { exit !t }'; then
  "$ADB" shell am force-stop "$PAQUET_ANDROID" >/dev/null 2>&1 && echo "application arrêtée sur le téléphone (reste installée)"
  "$ADB" reverse --remove-all >/dev/null 2>&1 && echo "redirections adb supprimées"
else
  echo "aucun téléphone en USB : rien à arrêter côté mobile"
fi

etape "Flows Prefect, streaming et calculs Spark"
arreter "src.flows.deploiements" "flows Prefect"
arreter "src.spark.streaming" "Spark Structured Streaming"
arreter "src.spark.entrainement" "entraînement MLlib"
arreter "src.spark.maintenance" "maintenance Delta"
arreter "src.spark.gold" "calcul gold"
arreter "src.stream.producteur" "producteur Kafka"
arreter "prefect server start" "serveur Prefect local"
arreter "flutter run" "flutter run"

etape "Plateforme web et API locale"
liberer_port 3000
liberer_port 8000
liberer_port 4200
for p in 4040 4041 4042 4043; do liberer_port "$p"; done
rm -f "$RUN"/*.pid

etape "Cluster Kubernetes (kind)"
if kind get clusters 2>/dev/null | grep -qx fellah360; then
  if [ "$NETTOYER" -eq 1 ]; then
    kind delete cluster --name fellah360 && echo "cluster « fellah360 » supprimé"
  else
    docker stop fellah360-control-plane >/dev/null 2>&1 && echo "cluster « fellah360 » mis en pause (./start.sh --k8s le relance)"
  fi
else
  echo "cluster « fellah360 » absent"
fi

etape "Services Docker Compose"
if [ "$PURGE" -eq 1 ]; then
  docker compose down --remove-orphans -v
else
  docker compose down --remove-orphans
fi

if [ "$NETTOYER" -eq 1 ]; then
  etape "Images du projet"
  IMAGES_PROJET=$(docker images --format '{{.Repository}}:{{.Tag}}' 2>/dev/null | grep -E '^(fellah360-|projet_mlops-)' || true)
  IMAGES_KIND=""
  [ -z "$(kind get clusters 2>/dev/null)" ] && \
    IMAGES_KIND=$(docker images --format '{{.Repository}}:{{.Tag}}' 2>/dev/null | grep -E '^kindest/node:' || true)
  for img in $IMAGES_PROJET $IMAGES_TIERS $IMAGES_KIND; do
    if docker image inspect "$img" >/dev/null 2>&1; then
      # sans -f : une image encore utilisée par un autre conteneur est gardée
      if docker rmi "$img" >/dev/null 2>&1; then echo "image supprimée : $img"; else echo "image gardée (utilisée ailleurs) : $img"; fi
    fi
  done
fi

etape "Ports libres"
restants=0
for port in $PORTS_PROJET; do
  if lsof -ti tcp:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
    echo "encore utilisé : port $port ($(lsof -ti tcp:"$port" -sTCP:LISTEN | head -1 | xargs ps -o comm= -p 2>/dev/null))"
    restants=1
  fi
done
[ "$restants" -eq 0 ] && echo "tous les ports du projet sont libres"

etape "Plateforme arrêtée"
if [ "$PURGE" -eq 1 ]; then
  echo "volumes supprimés (--purge) : registre MLflow, lac MinIO et Kafka effacés"
elif [ "$NETTOYER" -eq 1 ]; then
  echo "conteneurs, cluster et images supprimés ; données et application mobile conservées"
  echo "./start.sh retélécharge et reconstruit les images (connexion Internet, quelques minutes)"
else
  echo "données, images et application mobile conservées : ./start.sh relance tout rapidement"
fi

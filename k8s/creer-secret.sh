#!/bin/sh
# Phase 8 · Secret Kubernetes « fellah360-secrets » à partir de .env (jamais écrit dans Git ni affiché).
#   make k8s-secret      (à relancer après un changement de mot de passe dans .env)
# Seules les clés utiles au cluster sont copiées : API_* (jeton JWT, mots de passe des 3 rôles),
# POSTGRES_* et MINIO_ROOT_* (MLflow du cluster : base du registre et stockage des modèles).
set -eu
cd "$(dirname "$0")/.."
test -f .env || { echo ".env absent : cp .env.example .env" >&2; exit 1; }
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT
grep -E '^(API_JWT_SECRET|API_MDP_[A-Z]+|API_KEY_OPENROUTER|POSTGRES_(USER|PASSWORD|DB)|MINIO_ROOT_(USER|PASSWORD))=' .env > "$tmp"
kubectl --context kind-fellah360 -n fellah360 create secret generic fellah360-secrets \
  --from-env-file="$tmp" --dry-run=client -o yaml | kubectl --context kind-fellah360 apply -f - >/dev/null
echo "secret fellah360-secrets : $(wc -l < "$tmp" | tr -d ' ') clés (valeurs non affichées)"

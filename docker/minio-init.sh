#!/bin/sh
# Crée les buckets du projet (exécuté une fois par le service minio-init).
set -e
i=0
until mc alias set local http://minio:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null 2>&1; do
  i=$((i + 1)); [ "$i" -ge 30 ] && echo "MinIO ne répond pas" && exit 1
  sleep 2
done
# dvc : versions des données sources ; mlflow-artifacts : modèles MLlib et graphiques ;
# bronze / silver / gold : data lake (architecture médaillon) ; checkpoints : état du streaming Spark.
mc mb --ignore-existing local/dvc local/mlflow-artifacts local/bronze local/silver local/gold local/checkpoints

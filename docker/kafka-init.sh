#!/bin/bash
# Crée les topics Kafka du projet (exécuté une fois par le service kafka-init).
#   debits    une mesure de débit par station et par jour (rejouée par le producteur)
#   barrages  une réserve par barrage et par jour (rejouée par le producteur)
#   alertes   les situations à risque détectées par Spark Structured Streaming (lues par Node-RED)
#   socle     messages de vérification du socle (src/spark/verifier_socle.py)
set -e
K=/opt/kafka/bin/kafka-topics.sh
for topic in debits barrages alertes socle; do
  $K --bootstrap-server kafka:9092 --create --if-not-exists --topic "$topic" --partitions 3 --replication-factor 1
done
$K --bootstrap-server kafka:9092 --list

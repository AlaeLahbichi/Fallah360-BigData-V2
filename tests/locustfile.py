"""Test de charge de l'API (phase 6) : objectif p95 < 300 ms.

Chaque utilisateur virtuel se connecte (rôle agriculteur), puis demande des prévisions des 4 modèles, sur des clés
tirées au hasard dans les tables de facteurs (data/processed, donc des demandes qui existent), avec 0,5 à 2 s entre
deux demandes. Lancer (API en marche) :
    make charge          (50 utilisateurs, 1 minute ; résultats dans reports/latence/)
"""
from __future__ import annotations

import os
import random

import pandas as pd
from locust import HttpUser, between, task

D = os.getenv("API_DONNEES", "data/processed")


def cles(modele: str, colonnes: list[str], filtre=None) -> list[dict]:
    t = pd.read_parquet(f"{D}/{modele}_features.parquet")
    t = t[filtre(t)] if filtre else t
    t = t[colonnes]
    if "date" in colonnes:
        t = t.assign(date=pd.to_datetime(t.date).dt.strftime("%Y-%m-%d"))
    return t.to_dict(orient="records")


SAISONS = cles("m1", ["station", "saison", "date_decision"], lambda t: t.saison >= 2010)
DEBITS = cles("m2", ["station", "date"], lambda t: t.date >= "2000-01-01")
RENDEMENTS = cles("m3", ["produit", "saison"])
BARRAGES = cles("m4", ["barrage", "date"], lambda t: t.source == "reel")


class Agriculteur(HttpUser):
    wait_time = between(0.5, 2)

    def on_start(self):
        r = self.client.post("/token", json={"utilisateur": "agriculteur",
                                             "mot_de_passe": os.environ["API_MDP_AGRICULTEUR"]})
        self.client.headers["Authorization"] = f"Bearer {r.json()['access_token']}"

    def demander(self, chemin: str, cles_possibles: list[dict]):
        c = random.choice(cles_possibles)
        self.client.post(chemin, name=chemin, json={k: (int(v) if k == "saison" else v) for k, v in c.items()})

    @task(3)
    def saison(self):
        self.demander("/predict/saison", SAISONS)

    @task(3)
    def debit(self):
        self.demander("/predict/debit", DEBITS)

    @task(2)
    def rendement(self):
        self.demander("/predict/rendement", RENDEMENTS)

    @task(3)
    def barrages(self):
        self.demander("/predict/barrages", BARRAGES)

    @task(1)
    def alertes(self):
        self.client.get("/alertes", name="/alertes")

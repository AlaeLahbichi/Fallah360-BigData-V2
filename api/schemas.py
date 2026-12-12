"""Schémas Pydantic de l'API : ce qu'on accepte (demandes) et ce qu'on renvoie (réponses).

Une demande mal formée (station inconnue, date invalide, champ en trop ou manquant) est refusée AVANT d'atteindre
Spark : 422 avec le champ en cause. Les listes de valeurs suivent params.yaml (vérifié par tests/test_api.py).
Les réponses M2 et M4 fixent le contrat des clients web et mobile ; Spark les remplit (api/backend.py).
"""
from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

StationDebit = Literal["ait_melloul", "talaint"]
Barrage = Literal["abou_el_abbass_sebti", "lalla_takerkoust", "moulay_abderrahmane", "sidi_m_ben_slimane",
                  "yacoub_el_mansour"]
Role = Literal["agriculteur", "conseiller", "admin"]


class Demande(BaseModel):
    model_config = ConfigDict(extra="forbid")          # un champ inconnu est une erreur, pas un oubli silencieux


# --- authentification ------------------------------------------------------------------------------------------
class Connexion(Demande):
    utilisateur: str = Field(min_length=1, max_length=50, examples=["agriculteur"])
    mot_de_passe: str = Field(min_length=1, max_length=200)


class Jeton(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    role: Role
    expire_dans_s: int


# --- demandes de prévision -------------------------------------------------------------------------------------
class DemandeDebit(Demande):
    station: StationDebit = Field(examples=["ait_melloul"])
    date: dt.date = Field(description="Jour J : on prévoit le débit de J+1 (M2).", examples=["2014-11-28"])


class DemandeBarrage(Demande):
    barrage: Barrage = Field(examples=["lalla_takerkoust"])
    date: dt.date = Field(description="Jour J : on prévoit la réserve à J+7 (M4).", examples=["2026-10-10"])


class DemandeSerieDebit(Demande):
    station: StationDebit = Field(examples=["ait_melloul"])
    fin: dt.date = Field(description="Dernier jour J de la série.", examples=["2026-12-11"])
    jours: int = Field(14, ge=1, le=60, description="Nombre de jours J, en remontant depuis fin.")


class DemandeSerieBarrage(Demande):
    barrage: Barrage = Field(examples=["lalla_takerkoust"])
    fin: dt.date = Field(description="Dernier jour J de la série.", examples=["2026-12-11"])
    jours: int = Field(21, ge=1, le=60, description="Nombre de jours J, en remontant depuis fin.")


# --- réponses communes -----------------------------------------------------------------------------------------
class InfoModele(BaseModel):
    nom: str
    version: str
    outil: str = "spark-mllib"
    execution: str | None = Field(None, description="Identifiant de l'exécution MLflow qui a produit le modèle.")
    porte_qualite: str | None = Field(None, description="Résultat de la porte de qualité à la promotion.")


class ModeleCharge(InfoModele):
    service: str = Field("spark", description="Moteur qui sert le modèle.")
    charge_le: str
    metriques: dict[str, float] = Field(default_factory=dict, description="Métriques MLflow de l'exécution.")
    params: dict[str, str] = Field(default_factory=dict, description="Paramètres MLflow de l'exécution.")


# --- M2 · débit de J+1 et crue ---------------------------------------------------------------------------------
class QuantilesDebit(BaseModel):
    q10: float
    q50: float
    q90: float


class ObserveDebit(BaseModel):
    debit_m3s: float
    crue: Literal["oui", "non"]


class ReponseDebit(BaseModel):
    modele: InfoModele
    station: str
    date: dt.date
    date_prevue: dt.date
    crue_prevue: Literal["oui", "non"]
    probabilite_crue: float
    debit_m3s: QuantilesDebit = Field(description="Débit de J+1 : médiane et fourchette 10 %–90 %.")
    observe: ObserveDebit | None = None
    source: str | None = Field(None, description="Débit du jour J : reel (data.gov.ma) ou simule.")
    modele_crue: InfoModele | None = None


# --- M4 · réserve des barrages à J+7 ---------------------------------------------------------------------------
class Fourchette(BaseModel):
    bas: float
    haut: float


class ReponseBarrage(BaseModel):
    modele: InfoModele
    barrage: str
    groupe: str
    capacite_mm3: float
    date: dt.date
    date_prevue: dt.date
    reserve_j_mm3: float
    reserve_j7_mm3: float
    fourchette_mm3: Fourchette
    taux_remplissage_j7_pct: float
    reserve_j7_observee_mm3: float | None = None
    source: str | None = Field(None, description="Réserve du jour J : reel (data.gov.ma) ou simule.")


# --- alertes et flux (gold, écrits par Spark Structured Streaming) ----------------------------------------------
class Alerte(BaseModel):
    id: str | None = None
    type: Literal["crue", "reserve_basse", "baisse_rapide"]
    niveau: Literal["information", "vigilance", "critique"]
    modele: str
    message: str
    date: str | None = Field(None, description="Jour concerné (date prévue).")
    lieu: str | None = None
    nom_lieu: str | None = None
    date_prevue: str | None = None
    source: str | None = None
    valeur_prevue: float | None = None
    probabilite_crue: float | None = None
    taux_prevu_pct: float | None = None
    version_modele: str | None = None
    cree_le: str | None = None


class Prevision(BaseModel):
    modele: Literal["M2", "M4"]
    lieu: str
    date: str
    date_prevue: str
    source: str
    valeur_j: float | None = None
    valeur_prevue: float
    bas: float | None = None
    haut: float | None = None
    probabilite_crue: float | None = None
    crue_prevue: bool | None = None
    taux_prevu_pct: float | None = None
    capacite_mm3: float | None = None
    version_modele: str | None = None
    predit_le: str | None = None
    observe: float | None = Field(None, description="Valeur observée à la date prévue (si connue).")


class EtatFlux(BaseModel):
    actif: bool
    previsions: int
    mis_a_jour_le: str | None = None
    debut: str | None = None
    fin: str | None = None
    dernieres: list[Prevision] = []
    agregats_7j: list[dict] = []

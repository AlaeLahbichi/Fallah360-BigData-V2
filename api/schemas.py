"""Schémas Pydantic de l'API : ce qu'on accepte (demandes) et ce qu'on renvoie (réponses).

Une demande mal formée (station inconnue, date invalide, champ en trop ou manquant) est refusée AVANT d'atteindre
le modèle : 422 avec le champ en cause. Les listes de valeurs suivent params.yaml (vérifié par tests/test_api.py).
"""
from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

StationPluie = Literal["agadir", "ait_melloul", "talaint", "ybt"]
StationDebit = Literal["ait_melloul", "talaint"]
DateDecision = Literal["11-01", "12-01", "01-01", "02-01", "03-01"]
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
class DemandeSaison(Demande):
    station: StationPluie = Field(examples=["agadir"])
    saison: int = Field(ge=1967, le=2100, description="Année de début de la saison (septembre).", examples=[2022])
    date_decision: DateDecision = Field(description="Date de décision (mois-jour).", examples=["01-01"])


class DemandeDebit(Demande):
    station: StationDebit = Field(examples=["ait_melloul"])
    date: dt.date = Field(description="Jour J : on prévoit le débit de J+1.", examples=["2023-02-10"])


class DemandeRendement(Demande):
    produit: str = Field(min_length=1, max_length=80, examples=["Blé tendre"])
    saison: int = Field(ge=2010, le=2100, description="Année de début de la saison agricole.", examples=[2021])


class DemandeRendementEnCours(Demande):
    produit: str = Field(min_length=1, max_length=80, examples=["Blé tendre"])
    ecart_surface_pct: float | None = Field(None, ge=-100, le=300, examples=[0],
                                            description="Surface semée cette saison par rapport à d'habitude (%).")
    ecart_n_1: float | None = Field(None, ge=-100, le=100, examples=[None],
                                    description="Rendement de la saison passée par rapport à la moyenne (%), "
                                                "si connu.")


class DemandeSaisonEnCours(Demande):
    station: StationPluie = Field(examples=["agadir"])
    date_decision: DateDecision = Field(description="Date de décision de la saison 2026-2027 (mois-jour).",
                                        examples=["02-01"])


class DemandeBarrageEnCours(Demande):
    barrage: Barrage = Field(examples=["lalla_takerkoust"])
    mois: int = Field(ge=1, le=12, description="Mois de la saison 2026-2027 (9 = septembre 2026 … 8 = août 2027) : "
                                               "réserve prévue au dernier jour de ce mois.", examples=[3])


class DemandeBarrage(Demande):
    barrage: Barrage = Field(examples=["lalla_takerkoust"])
    date: dt.date = Field(description="Jour J : on prévoit la réserve à J+7.", examples=["2026-10-10"])


# --- réponses --------------------------------------------------------------------------------------------------
class InfoModele(BaseModel):
    nom: str
    version: str
    outil: str
    execution: str | None = None
    porte_qualite: str | None = None


class ProbabilitesSaison(BaseModel):
    seche: float
    normale: float
    humide: float


class FacteurPourquoi(BaseModel):
    nom: str
    libelle: str
    valeur: float | str | None = None
    contribution: float = Field(description="effet sur la prévision (points, points de % ou Mm³) ; > 0 = vers le haut")


class Pourquoi(BaseModel):
    """Les 3 variables qui ont le plus pesé sur cette prévision (SHAP approché), en une phrase."""
    phrase: str
    valeur_moyenne: float
    valeur_prevue: float
    unite: str
    facteurs: list[FacteurPourquoi]
    methode: str


class ReponseSaison(BaseModel):
    modele: InfoModele
    pourquoi: Pourquoi | None = None
    station: str
    saison: int
    date_decision: str
    classe_prevue: Literal["seche", "normale", "humide"]
    probabilites: ProbabilitesSaison
    classe_observee: str | None = Field(None, description="Connue pour les saisons passées.")


class QuantilesDebit(BaseModel):
    q10: float
    q50: float
    q90: float


class ObserveDebit(BaseModel):
    debit_m3s: float
    crue: str


class ReponseDebit(BaseModel):
    modele: InfoModele
    pourquoi: Pourquoi | None = None
    station: str
    date: dt.date
    date_prevue: dt.date
    crue_prevue: Literal["oui", "non"]
    probabilite_crue: float
    debit_m3s: QuantilesDebit = Field(description="Débit de J+1 : médiane et fourchette 10 %–90 %.")
    observe: ObserveDebit | None = None


class Fourchette(BaseModel):
    bas: float
    haut: float


class ObserveRendement(BaseModel):
    ecart_rendement_pct: float
    rendement_t_ha: float | None = None


class ReponseRendement(BaseModel):
    modele: InfoModele
    pourquoi: Pourquoi | None = None
    produit: str
    filiere: str
    type_culture: str
    saison: int
    ecart_rendement_pct: float = Field(description="Écart prévu au rendement moyen du produit (points de %).")
    fourchette_pct: Fourchette
    observe: ObserveRendement | None = None


class PeriodePluie(BaseModel):
    observe_mm: float | None = Field(None, description="Pluie NASA POWER déjà tombée sur la période.")
    part_observee: float = Field(description="Part des jours de la période déjà observés (0 à 1).")
    normale_mm: float = Field(description="Pluie d'une saison normale sur toute la période (médiane).")


class ClimatEnCours(BaseModel):
    source: str
    observe_jusqu_au: dt.date | None = None
    pluie_observee_mm: float | None = None
    pluie_normale_a_date_mm: float
    periodes: dict[Literal["automne", "hiver", "printemps"], PeriodePluie]


class ScenarioRendement(BaseModel):
    scenario: Literal["seche", "normale", "humide"]
    pluie_saison_mm: float = Field(description="Pluie NASA de septembre à mai retenue (observée + scénario).")
    ecart_rendement_pct: float
    fourchette_pct: Fourchette
    rendement_t_ha: float | None = None


class HypothesesRendement(BaseModel):
    ecart_surface_pct: float
    ecart_n_1: float | None = None


class ReponseRendementEnCours(BaseModel):
    modele: InfoModele
    pourquoi: Pourquoi | None = None
    produit: str
    filiere: str
    type_culture: str
    saison: int = Field(description="Saison en cours (année de début, septembre).")
    date: dt.date
    derniere_saison_connue: int
    rendement_moyen_t_ha: float | None = None
    hypotheses: HypothesesRendement
    climat: ClimatEnCours
    scenarios: list[ScenarioRendement]
    avertissement: str


class ReponseBarrage(BaseModel):
    modele: InfoModele
    pourquoi: Pourquoi | None = None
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


# --- saison 2026-2027 à un mois choisi (M1, M4) : observé jusqu'à hier, puis années analogues -------------------
Scenario = Literal["observe", "seche", "normale", "humide"]


class ClimatProjection(BaseModel):
    source: str
    observe_jusqu_au: dt.date | None = Field(None, description="Dernier jour de météo observée utilisé.")
    pluie_observee_mm: float | None = Field(None, description="Pluie NASA POWER du 1er septembre à ce jour.")
    pluie_normale_a_date_mm: float | None = Field(None, description="Pluie NASA moyenne à la même date "
                                                                    "(saisons d'entraînement).")


class EtalonnageM1(BaseModel):
    facteur_sol_nasa: float = Field(description="Pluie au sol ÷ pluie NASA (saisons d'entraînement).")
    seuil_jour_pluie_nasa_mm: float = Field(description="Seuil NASA qui redonne le nombre de jours de pluie au sol.")


class ScenarioSaison(BaseModel):
    scenario: Scenario
    annee_analogue: int | None = Field(None, description="Saison passée qui complète les jours à venir.")
    cumul_nasa_mm: float = Field(description="Pluie NASA du 1er septembre à la veille de la date de décision.")
    classe_prevue: Literal["seche", "normale", "humide"]
    probabilites: ProbabilitesSaison


class ReponseSaisonEnCours(BaseModel):
    modele: InfoModele
    pourquoi: Pourquoi | None = None
    station: str
    saison: int
    date_decision: str
    date: dt.date = Field(description="Jour de la demande.")
    etat: Literal["observe", "projection"]
    climat: ClimatProjection
    etalonnage: EtalonnageM1
    scenarios: list[ScenarioSaison]
    avertissement: str


class PointReserve(BaseModel):
    date: dt.date
    reserve_mm3: float


class ScenarioBarrage(BaseModel):
    scenario: Scenario
    annee_analogue: int | None = None
    pluie_mm: float | None = Field(None, description="Pluie NASA au barrage après la dernière réserve réelle.")
    reserve_mm3: float
    fourchette_mm3: Fourchette
    taux_remplissage_pct: float
    trajectoire: list[PointReserve] = Field(description="Réserve de 7 en 7 jours jusqu'à la date cible.")


class ReponseBarrageEnCours(BaseModel):
    modele: InfoModele
    barrage: str
    groupe: str
    capacite_mm3: float
    saison: int
    mois: int
    date_cible: dt.date
    date: dt.date = Field(description="Jour de la demande.")
    etat: Literal["observe", "projection"]
    derniere_reserve: PointReserve = Field(description="Dernière réserve réelle publiée (data.gov.ma).")
    climat: ClimatProjection
    scenarios: list[ScenarioBarrage]
    avertissement: str


class Alerte(BaseModel):
    type: Literal["secheresse", "crue", "reserve_basse", "porte_qualite"]
    niveau: Literal["info", "attention", "alerte"]
    modele: str
    message: str
    date: str | None = None


class ModeleCharge(InfoModele):
    service: str = Field(description="« python » (dans l'API) ou « scoreur H2O » (conteneur à part).")
    charge_le: str


# --- explicabilité (SHAP, admin) --------------------------------------------------------------------------------
class CibleExpliquee(BaseModel):
    nom: str
    libelle: str
    unite: str = Field(description="« pts » = points de pourcentage, « % », « Mm³ »")


class VariableShap(BaseModel):
    nom: str
    libelle: str
    importance: float = Field(description="moyenne de |SHAP| sur le jeu de test, dans l'unité de la cible")
    part_pct: float = Field(description="part de l'importance totale")
    sens: Literal["hausse", "baisse", "variable", "categorie"] = Field(
        description="hausse : une valeur haute fait monter la prévision ; baisse : la fait baisser")


class ContributionShap(BaseModel):
    nom: str
    libelle: str
    valeur: str | float | None = None
    contribution: float


class ExempleShap(BaseModel):
    description: str
    valeur_moyenne: float
    valeur_prevue: float
    contributions: list[ContributionShap]


class Explication(BaseModel):
    modele: InfoModele
    disponible: bool
    cible: CibleExpliquee | None = None
    methode: str | None = None
    n: int | None = None
    date: str | None = None
    valeur_moyenne: float | None = None
    variables: list[VariableShap] = []
    exemple: ExempleShap | None = None
    avertissement: str | None = None
    message: str | None = None

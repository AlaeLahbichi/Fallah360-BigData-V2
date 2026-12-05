"""Ce que fait l'API derrière chaque point d'accès : charger les champions, retrouver les facteurs, prévoir.

- Les modèles : le @champion de chaque modèle dans le registre MLflow, chargé UNE fois au démarrage (et sur
  POST /modeles/recharger après une promotion). Les champions H2O sont servis par le scoreur H2O
  (api/scoreur_h2o.py) ; les autres tournent dans l'API.
- Les facteurs : les tables data/processed/m*_features.parquet (DVC). La demande donne une clé (station + date,
  produit + saison…) ; l'API retrouve la ligne de facteurs calculée par le pipeline, exactement comme à
  l'entraînement. Clé absente → `Introuvable` (422 avec un message clair).
"""
from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

log = logging.getLogger("api")
NOMS = {"saison": "m1_saison", "debit": "m2_debit", "rendement": "m3_rendement", "barrages": "m4_barrages"}


class Introuvable(Exception):
    """La demande est bien formée, mais aucune donnée ne correspond (date hors période, produit inconnu…)."""


class Indisponible(Exception):
    """Le modèle ou les données n'ont pas pu être chargés au démarrage (503)."""


def _f(v, n: int = 4) -> float | None:
    return None if v is None or pd.isna(v) else round(float(v), n)


@dataclass
class ModeleServi:
    nom: str
    version: str
    outil: str
    execution: str | None
    porte_qualite: str | None
    enveloppe: object
    explication: dict | None = None          # SHAP du champion (src/evaluate/explication.py), si calculé
    charge_le: str = field(default_factory=lambda: dt.datetime.now(dt.UTC).strftime("%Y-%m-%d %H:%M UTC"))

    def info(self) -> dict:
        return {"nom": self.nom, "version": self.version, "outil": self.outil, "execution": self.execution,
                "porte_qualite": self.porte_qualite}

    def predire(self, X: pd.DataFrame) -> pd.DataFrame:
        return self.enveloppe.predict(None, X)


def charger_champion(nom: str, alias: str = "champion") -> ModeleServi:
    """Version @alias du registre → enveloppe MLflow prête à prédire (sans démarrer H2O dans l'API)."""
    import cloudpickle
    import mlflow
    import yaml
    from mlflow import MlflowClient

    mv = MlflowClient().get_model_version_by_alias(nom, alias)
    source = f"models:/{nom}/{mv.version}"
    dossier = Path(mlflow.artifacts.download_artifacts(source))
    conf = yaml.safe_load((dossier / "MLmodel").read_text())["flavors"]["python_function"]
    enveloppe = cloudpickle.loads((dossier / conf["python_model"]).read_bytes())
    artefacts = {k: str(dossier / v["path"]) for k, v in conf.get("artifacts", {}).items()}
    enveloppe.load_context(SimpleNamespace(artifacts=artefacts, source=source))
    log.info("champion chargé : %s v%s (%s)", nom, mv.version, mv.tags.get("execution"))
    return ModeleServi(nom, str(mv.version), mv.tags.get("outil", "?"), mv.tags.get("execution"),
                       mv.tags.get("porte_qualite"), enveloppe, lire_explication(mv.run_id))


def lire_explication(run_id: str) -> dict | None:
    """SHAP enregistré avec la version champion (dossier « explication » de son exécution) ; absent → None."""
    import json

    import mlflow

    try:
        return json.loads(mlflow.artifacts.load_text(f"runs:/{run_id}/explication/explication.json"))
    except Exception as e:  # noqa: BLE001  (pas encore calculé pour cette version : la page le dit)
        log.info("pas d'explication SHAP pour l'exécution %s (%s)", run_id, type(e).__name__)
        return None


class Donnees:
    """Tables de facteurs (une ligne = une clé de prévision)."""

    def __init__(self, m1: pd.DataFrame, m2: pd.DataFrame, m3: pd.DataFrame, m4: pd.DataFrame):
        self.m1 = m1.assign(saison=m1.saison.astype(int), date_decision=m1.date_decision.astype(str))
        self.m2 = m2.assign(date=pd.to_datetime(m2.date).dt.date)
        self.m3 = m3.assign(saison=m3.saison.astype(int), _cle=m3.produit.astype(str).str.casefold())
        reel = m4[m4.source.astype(str) == "reel"] if "source" in m4 else m4
        self.m4 = reel.assign(date=pd.to_datetime(reel.date).dt.date)

    @classmethod
    def lire(cls, dossier: str | Path) -> Donnees:
        d = Path(dossier)
        return cls(*(pd.read_parquet(d / f"m{i}_features.parquet") for i in range(1, 5)))

    @staticmethod
    def _une(lignes: pd.DataFrame, message: str) -> pd.DataFrame:
        if lignes.empty:
            raise Introuvable(message)
        return lignes.iloc[[0]]

    def saison(self, station: str, saison: int, date_decision: str) -> pd.DataFrame:
        t = self.m1
        r = t[(t.station.astype(str) == station) & (t.saison == saison) & (t.date_decision == date_decision)]
        s = t[t.station.astype(str) == station].saison
        return self._une(r, f"aucune donnée pour {station}, saison {saison} ({date_decision}) : saisons "
                            f"{s.min()} à {s.max()}")

    def debit(self, station: str, date: dt.date) -> pd.DataFrame:
        t = self.m2[self.m2.station.astype(str) == station]
        return self._une(t[t.date == date], f"aucune donnée pour {station} le {date} : données du "
                                            f"{t.date.min()} au {t.date.max()}")

    def rendement(self, produit: str, saison: int) -> pd.DataFrame:
        t = self.m3[self.m3._cle == produit.strip().casefold()]
        if t.empty:
            raise Introuvable(f"produit inconnu : « {produit} » (liste : GET /stations)")
        return self._une(t[t.saison == saison], f"aucune donnée pour {produit}, saison {saison} : saisons "
                                                f"{t.saison.min()} à {t.saison.max()}")

    def produit(self, produit: str) -> pd.DataFrame:
        """Toutes les saisons connues d'un produit (pour la saison en cours)."""
        t = self.m3[self.m3._cle == produit.strip().casefold()]
        if t.empty:
            raise Introuvable(f"produit inconnu : « {produit} » (liste : GET /stations)")
        return t

    def barrage(self, barrage: str, date: dt.date) -> pd.DataFrame:
        t = self.m4[self.m4.barrage.astype(str) == barrage]
        return self._une(t[t.date == date], f"aucune donnée réelle pour {barrage} le {date} : données du "
                                            f"{t.date.min()} au {t.date.max()}")

    def catalogue(self) -> dict:
        def periode(t: pd.DataFrame, cle: str, col: str) -> dict:
            g = t.groupby(t[cle].astype(str))[col].agg(["min", "max"])
            return {k: {"debut": str(r["min"]), "fin": str(r["max"])} for k, r in g.iterrows()}

        return {
            "saison": {"stations": periode(self.m1, "station", "saison"),
                       "dates_decision": sorted(self.m1.date_decision.unique().tolist(), key=lambda d: (d < "09", d))},
            "debit": {"stations": periode(self.m2, "station", "date")},
            "rendement": {"saisons": {"debut": int(self.m3.saison.min()), "fin": int(self.m3.saison.max())},
                          "produits": sorted(self.m3.produit.astype(str).unique().tolist())},
            "barrages": {"barrages": periode(self.m4, "barrage", "date")},
        }


# --- une prévision par modèle ----------------------------------------------------------------------------------
def prevoir_saison(m: ModeleServi, x: pd.DataFrame) -> dict:
    p = m.predire(x).iloc[0]
    r = x.iloc[0]
    observee = r.get("classe")
    return {"modele": m.info(), "station": str(r.station), "saison": int(r.saison),
            "date_decision": str(r.date_decision), "classe_prevue": str(p.classe),
            "probabilites": {c: _f(p[f"p_{c}"]) for c in ("seche", "normale", "humide")},
            "classe_observee": None if pd.isna(observee) else str(observee)}


def prevoir_debit(m: ModeleServi, x: pd.DataFrame) -> dict:
    p = m.predire(x).iloc[0]
    r = x.iloc[0]
    observe = None
    if pd.notna(r.get("debit_j1")):
        observe = {"debit_m3s": _f(r.debit_j1, 3), "crue": str(r.crue)}
    return {"modele": m.info(), "station": str(r.station), "date": r.date, "date_prevue": r.date + dt.timedelta(1),
            "crue_prevue": str(p.crue), "probabilite_crue": _f(p.p_crue),
            "debit_m3s": {"q10": _f(p.debit_q10, 3), "q50": _f(p.debit_q50, 3), "q90": _f(p.debit_q90, 3)},
            "observe": observe}


def prevoir_rendement(m: ModeleServi, x: pd.DataFrame) -> dict:
    p = m.predire(x).iloc[0]
    r = x.iloc[0]
    observe = None
    if pd.notna(r.get("ecart_rendement_pct")):
        observe = {"ecart_rendement_pct": _f(r.ecart_rendement_pct, 2), "rendement_t_ha": _f(r.get("rendement_t_ha"))}
    return {"modele": m.info(), "produit": str(r.produit), "filiere": str(r.filiere),
            "type_culture": str(r.type_culture), "saison": int(r.saison),
            "ecart_rendement_pct": _f(p.ecart_rendement_pct, 2),
            "fourchette_pct": {"bas": _f(p.ecart_bas, 2), "haut": _f(p.ecart_haut, 2)}, "observe": observe}


def prevoir_rendement_en_cours(m: ModeleServi, d: Donnees, produit: str, aujourdhui: dt.date,
                               ecart_surface_pct: float | None = None, ecart_n_1: float | None = None) -> dict:
    """Saison en cours : les trois scénarios (sèche, normale, humide) pour le reste de la saison."""
    from api import saison_en_cours as sc

    lignes = d.produit(produit)
    saison = sc.saison_courante(aujourdhui)
    climat = sc.climat_du_jour(d.m3, saison, aujourdhui)
    obs = climat.pop("_serie")
    moyen = sc.rendement_moyen(lignes)
    scenarios, normale = [], None
    for nom in sc.SCENARIOS:
        x, pluie = sc.facteurs(d.m3, lignes, saison, nom, obs, ecart_surface_pct, ecart_n_1)
        normale = x if nom == "normale" or normale is None else normale
        p = m.predire(x).iloc[0]
        ecart = _f(p.ecart_rendement_pct, 2)
        scenarios.append({"scenario": nom, "pluie_saison_mm": round(pluie, 1), "ecart_rendement_pct": ecart,
                          "fourchette_pct": {"bas": _f(p.ecart_bas, 2), "haut": _f(p.ecart_haut, 2)},
                          "rendement_t_ha": None if moyen is None else round(moyen * (1 + ecart / 100), 3)})
    r = lignes.iloc[0]
    return {"modele": m.info(), "produit": str(r.produit), "filiere": str(r.filiere),
            "type_culture": str(r.type_culture), "saison": saison, "date": aujourdhui,
            "derniere_saison_connue": int(lignes.saison.max()), "rendement_moyen_t_ha": moyen,
            "hypotheses": {"ecart_surface_pct": 0.0 if ecart_surface_pct is None else ecart_surface_pct,
                           "ecart_n_1": ecart_n_1},
            "climat": climat, "scenarios": scenarios, "_ligne": normale,
            "avertissement": "Prévision anticipée : la pluie déjà tombée est observée, le reste de la saison suit le "
                             "scénario. Le modèle est calibré pour une prévision fin mai ; plus tôt, l'incertitude "
                             "réelle est plus large que la fourchette."}


def prevoir_saison_en_cours(m: ModeleServi, d: Donnees, station: str, date_decision: str,
                            aujourdhui: dt.date) -> dict:
    """Saison 2026-2027 à une date de décision : observé jusqu'à hier, années analogues pour la suite."""
    from api import projection as pj

    r = pj.lignes_m1(d.m1, station, date_decision, aujourdhui)
    p = m.predire(r["lignes"])
    scenarios = [{"scenario": nom, "annee_analogue": r["analogues"][nom], "cumul_nasa_mm": _f(x.cumul_nasa_mm, 1),
                  "classe_prevue": str(q.classe),
                  "probabilites": {c: _f(q[f"p_{c}"]) for c in ("seche", "normale", "humide")}}
                 for nom, (_, x), (_, q) in zip(r["scenarios"], r["lignes"].iterrows(), p.iterrows())]
    etat = "observe" if r["scenarios"] == ["observe"] else "projection"
    i = r["scenarios"].index("normale") if "normale" in r["scenarios"] else 0
    return {"modele": m.info(), "_ligne": r["lignes"].iloc[[i]], "station": station, "saison": pj.SAISON, "date_decision": date_decision,
            "date": aujourdhui, "etat": etat, "climat": r["climat"], "etalonnage": r["etalonnage"],
            "scenarios": scenarios,
            "avertissement": "Pluie au sol estimée à partir du satellite NASA POWER (les pluviomètres ne sont pas "
                             "publiés en direct). " + ("Les jours encore à venir sont repris d'une saison passée "
                                                      "sèche, normale ou humide." if etat == "projection" else "")}


def prevoir_barrage_en_cours(m: ModeleServi, d: Donnees, barrage: str, mois: int, aujourdhui: dt.date) -> dict:
    """Réserve d'un barrage à la fin d'un mois de la saison 2026-2027 : M4 enchaîné de 7 en 7 jours."""
    from api import projection as pj

    cible = pj.fin_du_mois(pj.SAISON, mois)
    r = pj.projeter_m4(m.predire, d.m4, barrage, cible, aujourdhui)
    etat = "observe" if cible <= r["derniere_reserve"]["date"] else "projection"
    pas = max(0, -(-(cible - r["derniere_reserve"]["date"]).days // pj.HORIZON_J))
    return {"modele": m.info(), **r, "saison": pj.SAISON, "mois": mois, "date": aujourdhui, "etat": etat,
            "avertissement": "Réserve réelle publiée par data.gov.ma." if etat == "observe" else
            f"Prévision enchaînée : {pas} pas de 7 jours depuis la dernière réserve publiée "
            f"({r['derniere_reserve']['date']}), sans reprendre l'élan prévu d'un pas au suivant. Chaque pas ajoute son "
            "erreur ; le modèle a appris sur un réservoir simulé."
            + (" Les jours à venir reprennent le climat d'une saison passée sèche, normale ou humide."
               if len(r["scenarios"]) > 1 else " Météo observée jusqu'au dernier pas.")}


def prevoir_barrage(m: ModeleServi, x: pd.DataFrame) -> dict:
    p = m.predire(x).iloc[0]
    r = x.iloc[0]
    cap = float(r.capacite_mm3)
    return {"modele": m.info(), "barrage": str(r.barrage), "groupe": str(r.groupe), "capacite_mm3": _f(cap, 2),
            "date": r.date, "date_prevue": r.date + dt.timedelta(7), "reserve_j_mm3": _f(r.reserve_j, 3),
            "reserve_j7_mm3": _f(p.reserve_j7, 3),
            "fourchette_mm3": {"bas": _f(p.reserve_bas, 3), "haut": _f(p.reserve_haut, 3)},
            "taux_remplissage_j7_pct": _f(100 * p.reserve_j7 / cap, 1),
            "reserve_j7_observee_mm3": _f(r.get("reserve_j7"), 3)}


# --- alertes ---------------------------------------------------------------------------------------------------
def alertes(modeles: dict[str, ModeleServi], d: Donnees | None, seuil_reserve: float = 0.2) -> list[dict]:
    """Alertes sur les DERNIÈRES données de chaque série, et état de la porte de qualité des champions."""
    out = []
    for m in modeles.values():
        if (m.porte_qualite or "").startswith("échec"):
            out.append({"type": "porte_qualite", "niveau": "info", "modele": m.nom,
                        "message": f"{m.nom} v{m.version} reste champion mais ne passe pas la porte de qualité "
                                   f"({m.porte_qualite.removeprefix('échec : ')})"})
    if d is None:
        return out
    if "saison" in modeles:
        t = d.m1.assign(_ordre=d.m1.date_decision.map(lambda s: (s < "09", s)))
        der = t.sort_values(["saison", "_ordre"]).groupby(t.station.astype(str)).tail(1)
        for (_, r), (_, p) in zip(der.iterrows(), modeles["saison"].predire(der).iterrows()):
            if p.classe == "seche":
                out.append({"type": "secheresse", "niveau": "alerte", "modele": modeles["saison"].nom,
                            "date": f"saison {r.saison}, {r.date_decision}",
                            "message": f"{r.station} : saison sèche prévue (probabilité {p.p_seche:.0%})"})
    if "debit" in modeles:
        der = d.m2.sort_values("date").groupby(d.m2.station.astype(str)).tail(1)
        for (_, r), (_, p) in zip(der.iterrows(), modeles["debit"].predire(der).iterrows()):
            if p.crue == "oui":
                out.append({"type": "crue", "niveau": "alerte", "modele": modeles["debit"].nom,
                            "date": str(r.date + dt.timedelta(1)),
                            "message": f"{r.station} : crue prévue demain (probabilité {p.p_crue:.0%})"})
    if "barrages" in modeles:
        der = d.m4.sort_values("date").groupby(d.m4.barrage.astype(str)).tail(1)
        for (_, r), (_, p) in zip(der.iterrows(), modeles["barrages"].predire(der).iterrows()):
            taux = p.reserve_j7 / r.capacite_mm3
            if taux < seuil_reserve:
                out.append({"type": "reserve_basse", "niveau": "attention", "modele": modeles["barrages"].nom,
                            "date": str(r.date + dt.timedelta(7)),
                            "message": f"{r.barrage} : réserve prévue à {taux:.0%} de la capacité dans 7 jours "
                                       f"({p.reserve_j7:.1f} Mm³)"})
    return out

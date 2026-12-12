"""Backend Spark de l'API (étape 9) : une SparkSession lit les tables Delta de gold (Spark SQL) et sert les modèles
MLlib @champion du registre MLflow.

  /predict/debit      gold/features_m2 (station, jour J) → M2 (même code que le flux : src/spark/prevision.py)
  /predict/barrages   gold/features_m4 (barrage, jour J ; mesure réelle si elle existe, sinon simulée) → M4
  /predict/*/serie    les mêmes prévisions sur N jours, en un seul calcul (graphiques de l'appli mobile)
  /alertes            gold/alertes (écrites par le flux, étape 8)
  /flux               dernières prévisions du flux (gold/predictions) et agrégats sur 7 jours (silver)
  /previsions         série prévue / observée d'un lieu (graphiques)
  /agregats/<table>   agrégats décisionnels de gold (crues par saison, débits mensuels, barrages par saison)
  /modeles            modèles servis + leurs métriques MLflow

La session et les modèles sont créés UNE fois, au démarrage de l'API (BackendSpark.demarrer).
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import threading
import time
from typing import Any

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from api import service
from src.spark import prevision
from src.spark.gold import destination
from src.spark.session import chemin

log = logging.getLogger("api.backend")
AGREGATS = ("crues_annuelles", "debits_mensuels", "barrages_saisons")
MEMO_S = float(os.getenv("PREVISIONS_MEMO_S", "600"))


def _iso(x: Any) -> Any:
    return x.isoformat() if isinstance(x, (dt.date, dt.datetime)) else x


def _lignes(df: DataFrame) -> list[dict]:
    return [{k: _iso(v) for k, v in r.asDict().items()} for r in df.collect()]


class BackendSpark:
    def __init__(self, params: dict = prevision.PARAMS):
        self.params = params
        self.spark = None
        self.modeles: dict[str, prevision.Modele] = {}
        self._catalogue: dict | None = None
        self._metriques: dict[str, dict] = {}
        self._verrou = threading.Lock()
        self._memo: dict[tuple, tuple] = {}
        self._app = None

    # --- démarrage -------------------------------------------------------------------------------------------------
    def demarrer(self, app) -> None:
        from src.spark.session import session
        debut = time.time()
        self.spark = session("fellah360-api")
        try:
            self.modeles = prevision.charger_modeles(self.params)
        except Exception as e:  # noqa: BLE001 — MLflow injoignable : l'API démarre quand même, en mode dégradé
            log.error("modèles indisponibles : %s", e)
            self.modeles = {}
        self._metriques = self._lire_metriques()
        app.state.modeles = self.modeles
        app.state.backend = self
        self._app = app
        log.info("backend Spark prêt en %.1f s (%d modèles)", time.time() - debut, len(self.modeles))

    def actualiser(self) -> None:
        """Prend le nouveau champion s'il a changé (vérifié au plus toutes les MODELES_VERIF_S secondes)."""
        avant = {c: m.version for c, m in self.modeles.items()}
        try:
            self.modeles = prevision.charger_modeles(self.params)   # même dictionnaire, modifié sur place
            if self._app is not None:
                self._app.state.modeles = self.modeles
        except Exception as e:  # noqa: BLE001
            log.warning("actualisation des modèles impossible : %s", e)
            return
        if {c: m.version for c, m in self.modeles.items()} != avant:
            self._metriques = self._lire_metriques()
            log.info("modèles actualisés : %s", {c: m.version for c, m in self.modeles.items()})

    def _lire_metriques(self) -> dict[str, dict]:
        from mlflow.tracking import MlflowClient
        sortie = {}
        for cle, m in self.modeles.items():
            try:
                run = MlflowClient().get_run(m.run_id)
                sortie[cle] = {"metriques": run.data.metrics, "params": run.data.params}
            except Exception as e:  # noqa: BLE001 — métriques facultatives
                log.warning("métriques MLflow de %s indisponibles : %s", m.nom, e)
        return sortie

    def _exiger(self, *cles: str) -> None:
        if self.spark is None:
            raise service.Indisponible("backend Spark non démarré")
        self.actualiser()
        manquants = [self.params["mlflow"]["modeles"][c] for c in cles if c not in self.modeles]
        if manquants:
            raise service.Indisponible(f"pas de modèle @champion pour : {', '.join(manquants)} (make entrainer)")

    def _gold(self, cle: str) -> DataFrame:
        return self.spark.read.format("delta").load(destination(self.params, cle))

    def _table(self, couche: str, table: str) -> DataFrame | None:
        from delta.tables import DeltaTable
        c = chemin(couche, table)
        return self.spark.read.format("delta").load(c) if DeltaTable.isDeltaTable(self.spark, c) else None

    def info(self, cle: str) -> dict:
        m = self.modeles[cle]
        return {"nom": m.nom, "version": m.version, "outil": "spark-mllib", "execution": m.run_id,
                "porte_qualite": m.tags.get("porte_qualite")}

    # --- référentiel --------------------------------------------------------------------------------------------------
    def catalogue(self) -> dict:
        if self.spark is None:
            raise service.Indisponible("backend Spark non démarré")
        with self._verrou:
            if self._catalogue is None:
                periode = lambda df, col: {r[col]: {"debut": str(r.debut), "fin": str(r.fin)} for r in
                                           df.groupBy(col).agg(F.min("date").alias("debut"),
                                                               F.max("date").alias("fin")).orderBy(col).collect()}
                self._catalogue = {
                    "debit": {"stations": periode(self._gold("features_m2"), "station"),
                              "seuil_crue_m3s": self.params["m2"]["seuil_crue_m3s"]},
                    "barrages": {"barrages": periode(self._gold("features_m4"), "barrage"),
                                 "horizon_j": self.params["m4"]["horizon_j"]},
                }
            return self._catalogue

    # --- prévisions à la demande ----------------------------------------------------------------------------------------
    # Un seul calcul Spark par plage de dates (un jour pour /predict/*, 14 à 21 jours pour les séries des graphiques).
    # Chaque réponse est gardée MEMO_S secondes, par version de modèle : l'accueil de l'appli et l'écran Eau
    # redemandent les mêmes jours, qui sont alors servis sans Spark.
    def _versions(self, cle: str) -> tuple:
        return tuple(self.modeles[c].version for c in (("debit", "crue") if cle == "debit" else ("barrages",)))

    def _memo_lire(self, cle: str, lieu: str, date: Any) -> dict | None:
        e = self._memo.get((cle, lieu, str(date)))
        if e and e[0] == self._versions(cle) and time.time() - e[1] < MEMO_S:
            return e[2]
        return None

    def _memo_ecrire(self, cle: str, lieu: str, reponses: list[dict]) -> list[dict]:
        if len(self._memo) > 5000:
            self._memo.clear()
        v, t = self._versions(cle), time.time()
        for r in reponses:
            self._memo[(cle, lieu, str(r["date"]))] = (v, t, r)
        return reponses

    def _debits(self, station: str, debut: dt.date, fin: dt.date) -> list[dict]:
        f = self._gold("features_m2").where((F.col("station") == station) & F.col("date").between(debut, fin))
        p = prevision.predire_m2(f, self.modeles, self.params)
        if p is None:
            return []
        lignes = (p.join(f.select("date", "source", "debit_j1", "crue_j1"), ["date", "source"])
                  .orderBy("date").collect())
        sortie = [{"modele": self.info("debit"), "station": station, "date": _iso(r.date),
                   "date_prevue": _iso(r.date_prevue), "source": r.source,
                   "crue_prevue": "oui" if r.crue_prevue else "non",
                   "probabilite_crue": round(r.probabilite_crue, 4),
                   "debit_m3s": {"q10": round(r.bas, 3), "q50": round(r.valeur_prevue, 3), "q90": round(r.haut, 3)},
                   "observe": None if r.debit_j1 is None else
                   {"debit_m3s": r.debit_j1, "crue": "oui" if r.crue_j1 else "non"},
                   "modele_crue": self.info("crue")} for r in lignes]
        return self._memo_ecrire("debit", station, sortie)

    def _barrages(self, barrage: str, debut: dt.date, fin: dt.date) -> list[dict]:
        from pyspark.sql.window import Window
        f = self._gold("features_m4").where((F.col("barrage") == barrage) & F.col("date").between(debut, fin))
        reel_dabord = Window.partitionBy("date").orderBy(F.col("source") == "simule")   # le réel d'abord
        f = f.withColumn("_n", F.row_number().over(reel_dabord)).where("_n = 1").drop("_n")
        p = prevision.predire_m4(f, self.modeles, self.params)
        if p is None:
            return []
        lignes = (p.join(f.select("date", "source", "groupe", "reserve_j7"), ["date", "source"])
                  .orderBy("date").collect())
        sortie = [{"modele": self.info("barrages"), "barrage": barrage, "groupe": r.groupe,
                   "capacite_mm3": r.capacite_mm3, "date": _iso(r.date), "date_prevue": _iso(r.date_prevue),
                   "source": r.source, "reserve_j_mm3": round(r.valeur_j, 3),
                   "reserve_j7_mm3": round(r.valeur_prevue, 3),
                   "fourchette_mm3": {"bas": round(r.bas, 3), "haut": round(r.haut, 3)},
                   "taux_remplissage_j7_pct": round(r.taux_prevu_pct, 1),
                   "reserve_j7_observee_mm3": r.reserve_j7} for r in lignes]
        return self._memo_ecrire("barrages", barrage, sortie)

    def predire_debit(self, d) -> dict:
        self._exiger("debit", "crue")
        if (r := self._memo_lire("debit", d.station, d.date)) is not None:
            return r
        if r := self._debits(d.station, d.date, d.date):
            return r[0]
        f = self._gold("features_m2").where((F.col("station") == d.station) & (F.col("date") == F.lit(d.date)))
        if f.isEmpty():
            p = self.catalogue()["debit"]["stations"].get(d.station, {})
            raise service.Introuvable(f"pas de mesure à {d.station} le {d.date} "
                                      f"(période disponible : {p.get('debut')} → {p.get('fin')})")
        raise service.Introuvable(f"facteurs incomplets le {d.date} (débits des jours précédents manquants)")

    def predire_barrage(self, d) -> dict:
        self._exiger("barrages")
        if (r := self._memo_lire("barrages", d.barrage, d.date)) is not None:
            return r
        if r := self._barrages(d.barrage, d.date, d.date):
            return r[0]
        f = self._gold("features_m4").where((F.col("barrage") == d.barrage) & (F.col("date") == F.lit(d.date)))
        if f.isEmpty():
            p = self.catalogue()["barrages"]["barrages"].get(d.barrage, {})
            raise service.Introuvable(f"pas de réserve pour {d.barrage} le {d.date} "
                                      f"(période disponible : {p.get('debut')} → {p.get('fin')})")
        raise service.Introuvable(f"facteurs incomplets le {d.date} (réserves des 7 jours précédents manquantes)")

    def _serie(self, cle: str, lieu: str, fin: dt.date, jours: int, calcul) -> list[dict]:
        dates = [fin - dt.timedelta(days=i) for i in range(jours - 1, -1, -1)]
        gardees = [self._memo_lire(cle, lieu, j) for j in dates]
        if all(g is not None for g in gardees):
            return gardees
        return calcul(lieu, dates[0], fin)          # jours sans facteurs complets : absents de la série

    def serie_debit(self, d) -> list[dict]:
        self._exiger("debit", "crue")
        return self._serie("debit", d.station, d.fin, d.jours, self._debits)

    def serie_barrage(self, d) -> list[dict]:
        self._exiger("barrages")
        return self._serie("barrages", d.barrage, d.fin, d.jours, self._barrages)

    # --- résultats du flux ------------------------------------------------------------------------------------------------
    def alertes(self, limite: int = 50, niveau: str | None = None) -> list[dict]:
        df = self._table("gold", self.params["gold"]["tables"]["alertes"])
        if df is None:
            return []
        if niveau:
            df = df.where(F.col("niveau") == niveau)
        df = df.orderBy(F.col("date_prevue").desc(), F.col("cree_le").desc()).limit(limite)
        return [{**a, "date": a["date_prevue"]} for a in _lignes(df.drop("date"))]

    def flux(self) -> dict:
        pred = self._table("gold", self.params["gold"]["tables"]["predictions"])
        if pred is None:
            return {"actif": False, "previsions": 0, "dernieres": [], "agregats_7j": []}
        from pyspark.sql.window import Window
        w = Window.partitionBy("modele", "lieu").orderBy(F.col("date").desc(), F.col("source"))
        dernieres = pred.withColumn("_n", F.row_number().over(w)).where("_n = 1").drop("_n").orderBy("modele", "lieu")
        resume = pred.agg(F.count("*").alias("n"), F.max("predit_le").alias("maj"), F.min("date").alias("debut"),
                          F.max("date").alias("fin")).first()
        agregats = []
        for table, mesure in (("agregats_debits_7j", "debit_moyen_m3s"), ("agregats_barrages_7j", "reserve_fin_mm3")):
            a = self._table("silver", table)
            if a is not None:
                wa = Window.partitionBy("lieu").orderBy(F.col("debut").desc())
                agregats += [{**x, "table": table, "mesure": mesure} for x in _lignes(
                    a.where(F.col("nb_jours") == 7).withColumn("_n", F.row_number().over(wa))
                    .where("_n = 1").drop("_n", "mesures").orderBy("lieu"))]
        return {"actif": True, "previsions": resume.n, "mis_a_jour_le": _iso(resume.maj), "debut": _iso(resume.debut),
                "fin": _iso(resume.fin), "dernieres": _lignes(dernieres), "agregats_7j": agregats}

    def previsions(self, modele: str, lieu: str, limite: int = 120) -> list[dict]:
        pred = self._table("gold", self.params["gold"]["tables"]["predictions"])
        if pred is None:
            return []
        p = pred.where((F.col("modele") == modele) & (F.col("lieu") == lieu)) \
            .orderBy(F.col("date").desc()).limit(limite)
        if modele == "M2":
            obs = self._gold("features_m2").select(F.col("station").alias("lieu"), "date",
                                                   F.col("debit_j1").alias("observe"))
            p = p.join(obs, ["lieu", "date"], "left")
        else:
            obs = self._gold("features_m4").select(F.col("barrage").alias("lieu"), "date", "source",
                                                   F.col("reserve_j7").alias("observe"))
            p = p.join(obs, ["lieu", "date", "source"], "left")
        return _lignes(p.orderBy("date"))

    def agregats(self, table: str, lieu: str | None = None) -> list[dict]:
        if table not in AGREGATS:
            raise service.Introuvable(f"table inconnue : {table} (attendu : {', '.join(AGREGATS)})")
        df = self._gold(table)
        col = "barrage" if table == "barrages_saisons" else "station"
        if lieu:
            df = df.where(F.col(col) == lieu)
        tri = [col, "saison"] if table == "crues_annuelles" else [col, "annee"]
        return _lignes(df.orderBy(*tri))

    def metriques(self) -> dict[str, dict]:
        return self._metriques

    # --- outils de l'assistant ----------------------------------------------------------------------------------------
    def outils(self) -> dict:
        return {"crue": self.predire_debit, "barrage_j7": self.predire_barrage,
                "alertes": lambda _d: self.alertes(limite=10)}

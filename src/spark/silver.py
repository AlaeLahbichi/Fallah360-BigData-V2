"""Étape 3 : base historique bronze → silver (Delta Lake, MinIO), avec Spark.

Spark lit les fichiers bruts du bronze (Excel data.gov.ma, CSV NASA POWER), les met au propre et les FUSIONNE en
quatre tables Delta. Une même grandeur a toujours une seule colonne, avec le même nom dans toutes les tables ;
d'où vient la valeur est dit par une colonne à part, jamais par une deuxième colonne.

  silver/lieux     lieu, nom, type, bassin, latitude, longitude, altitude_m, capacite_mm3
  silver/meteo     lieu, date, pluie_mm, origine_pluie, temperature_c, temperature_max_c, temperature_min_c,
                   humidite_pct, vent_ms, rayonnement_mj_m2, et0_mm, meteo_reconstituee, source
  silver/debits    lieu, date, debit_m3s, crue, qualite, source
  silver/barrages  lieu, date, reserve_mm3, taux_remplissage_pct, source

Fusions :
  - pluie au sol (data.gov.ma, colonne « valeur » des grilles) et pluie NASA (PRECTOTCORR) → pluie_mm.
    Ordre : mesure au sol ; sinon NASA recalée sur l'échelle du pluviomètre de Y.B. Tachfine (facteur par mois) ;
    sinon, pour les barrages avant 1981, pluie de Y.B. Tachfine transposée (rapport des normales NASA).
    origine_pluie = sol | nasa_recalee | ybt_transposee.
  - T2M, T2M_MAX, T2M_MIN, RH2M, WS2M, ALLSKY_SFC_SW_DWN (NASA) → noms explicites ; avant 1981 (et les jours que la
    NASA n'a pas encore publiés) : normales 1981-2010 du même jour, meteo_reconstituee = vrai.
  - « station » (débits, pluie), nom de barrage (fichiers du Tensift), nom de fichier NASA → lieu.
  - réserve et taux de remplissage réels (août-novembre 2026) et simulés (1970-2026) → mêmes colonnes,
    source = reel | simule.
Simulations (une tâche Spark par lieu, applyInPandas) : débits après la dernière mesure (modèle pluie → débit),
barrages de 1970 à aujourd'hui (bilan d'eau, src/spark/hydrologie.py).

Sorties de contrôle : reports/silver/resume.json et reports/figures/m4_simule_vs_reel_2026.png.
Usage : python -m src.spark.silver [--params params.yaml]
"""
from __future__ import annotations

import argparse
import json
import logging
import time
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.window import Window

from src.features.et0 import et0_fao56
from src.parse.barrages import SituationIllisible, lire_situation
from src.parse.grilles import GrilleIllisible, est_synthese, lire_grille
from src.spark import hydrologie as h
from src.spark.session import RACINE, cacher, chemin, session

log = logging.getLogger("silver")
RAPPORTS = RACINE / "reports"
JEU_BARRAGES = "situation-journaliere-des-barrages-dans-le-bassin-du-tensift"

SCHEMA_GRILLE = "variable string, lieu string, date date, valeur double, qualite string, fichier string"
SCHEMA_SITUATION = "nom string, date date, reserve_mm3 double, taux_remplissage_pct double, capacite_mm3 double"
SCHEMA_ET0 = "lieu string, date date, et0_mm double"
SCHEMA_DEBITS_SIMULES = ("lieu string, date date, debit_m3s double, nse_validation double, "
                         "derniere_mesure date, coefficients string")
SCHEMA_BARRAGES_SIMULES = ("lieu string, date date, reserve_mm3 double, taux_remplissage_pct double, "
                           "apport_mm3_par_mm double, prelevement_base_mm3_j double, remplissage_cible_pct double")
COLONNES_NASA = ["PRECTOTCORR", "T2M", "T2M_MAX", "T2M_MIN", "RH2M", "WS2M", "ALLSKY_SFC_SW_DWN"]


# --- lecture du bronze ------------------------------------------------------------------------------------------
def lire_fichiers(spark: SparkSession, dossier: str) -> DataFrame:
    """Les fichiers Excel d'un dossier du bronze, en binaire : path, content, jeu."""
    return (spark.read.format("binaryFile").option("pathGlobFilter", "*.xlsx")
            .option("recursiveFileLookup", "true").load(chemin("bronze", dossier))
            .withColumn("jeu", F.regexp_extract("path", r"datagov/([^/]+)/[^/]+$", 1)))


def lire_grilles(spark: SparkSession, params: dict) -> DataFrame:
    """Pluie et débits journaliers des grilles « jour × mois » : une ligne par lieu, variable et date."""
    jeux = {jeu: (variable, lieu) for variable, conf in params["parse"]["series"].items()
            for lieu, jeu in conf["stations"].items()}

    def analyser(lots):
        for lot in lots:
            lignes = []
            for _, f in lot.iterrows():
                nom = f.path.rsplit("/", 1)[-1]
                if f.jeu not in jeux or est_synthese(nom):
                    continue
                variable, lieu = jeux[f.jeu]
                try:
                    g = lire_grille(bytes(f.content), nom)
                except GrilleIllisible as e:
                    print(f"ignoré {nom} : {e}")
                    continue
                lignes.append(g.jours.assign(variable=variable, lieu=lieu, fichier=nom, date=g.jours.date.dt.date))
            if lignes:
                yield pd.concat(lignes)[["variable", "lieu", "date", "valeur", "qualite", "fichier"]]

    brut = lire_fichiers(spark, "datagov").where(F.col("jeu").isin(list(jeux))).mapInPandas(analyser, SCHEMA_GRILLE)
    # même lieu et même jour dans deux fichiers : on garde la mesure, puis la trace, puis le manquant
    rang = F.when(F.col("qualite") == "mesure", 0).when(F.col("qualite") == "trace", 1).otherwise(2)
    w = Window.partitionBy("variable", "lieu", "date").orderBy(rang, "fichier")
    return brut.withColumn("_n", F.row_number().over(w)).where("_n = 1").drop("_n")


def lire_barrages_reels(spark: SparkSession, params: dict) -> DataFrame:
    """Réserves publiées des barrages du Tensift : lieu, date, reserve_mm3, taux_remplissage_pct, capacite_mm3."""
    noms = params["silver"]["barrages"]["noms"]

    def analyser(lots):
        for lot in lots:
            for _, f in lot.iterrows():
                try:
                    yield lire_situation(bytes(f.content), f.path.rsplit("/", 1)[-1])
                except SituationIllisible as e:
                    print(f"ignoré {f.path} : {e}")

    situations = lire_fichiers(spark, f"datagov/{JEU_BARRAGES}").mapInPandas(analyser, SCHEMA_SITUATION)
    correspondance = spark.createDataFrame(list(noms.items()), "nom string, lieu string")
    return (situations.join(F.broadcast(correspondance), "nom").drop("nom")
            .dropDuplicates(["lieu", "date"]))


def lire_nasa(spark: SparkSession) -> DataFrame:
    """Météo NASA POWER des 9 lieux (deux dossiers du bronze), lieu = nom du fichier."""
    schema = "date date, " + ", ".join(f"{c} double" for c in COLONNES_NASA)
    dossiers = [chemin("bronze", "nasa_power"), chemin("bronze", "nasa_power_tensift")]
    return (spark.read.option("header", True).option("pathGlobFilter", "*.csv").schema(schema).csv(dossiers)
            .withColumn("lieu", F.regexp_extract(F.col("_metadata.file_path"), r"/([^/]+)\.csv$", 1)))


# --- silver/lieux, silver/meteo ------------------------------------------------------------------------------------
def table_lieux(spark: SparkSession, params: dict, reels: DataFrame) -> DataFrame:
    coords = {**params["nasa_power"]["stations"], **params["nasa_power_tensift"]["stations"]}
    lignes = [(lieu, c["nom"], c["type"], c["bassin"], float(coords[lieu]["lat"]), float(coords[lieu]["lon"]),
               float(c["altitude_m"])) for lieu, c in params["silver"]["lieux"].items()]
    lieux = spark.createDataFrame(lignes, "lieu string, nom string, type string, bassin string, latitude double, "
                                          "longitude double, altitude_m double")
    capacites = reels.groupBy("lieu").agg(F.max("capacite_mm3").alias("capacite_mm3"))
    return lieux.join(capacites, "lieu", "left")


def table_meteo(spark: SparkSession, params: dict, grilles: DataFrame, nasa: DataFrame, lieux: DataFrame) -> tuple:
    conf = params["silver"]
    principale = conf["pluie_principale"]
    clim_debut, clim_fin = conf["climatologie"]

    spark.sql(f"SELECT explode(sequence(DATE'{conf['debut']}', DATE'{conf['fin']}', INTERVAL 1 DAY)) AS date") \
        .createOrReplaceTempView("calendrier")
    lieux.createOrReplaceTempView("lieux")
    nasa.createOrReplaceTempView("nasa")
    grilles.where("variable = 'pluie' AND qualite <> 'manquante'").createOrReplaceTempView("pluie_sol")

    # facteur de recalage par mois : cumul au sol / cumul NASA au pluviomètre principal, jours communs
    facteurs = spark.sql(f"""
        SELECT month(s.date) AS mois,
               least(greatest(sum(s.valeur) / nullif(sum(n.PRECTOTCORR), 0), 0.2), 5.0) AS facteur
        FROM pluie_sol s JOIN nasa n ON n.lieu = s.lieu AND n.date = s.date
        WHERE s.lieu = '{principale}' AND n.PRECTOTCORR IS NOT NULL
        GROUP BY month(s.date)""")
    facteurs.createOrReplaceTempView("facteurs")

    # normales 1981-2010 par lieu et jour de l'année, et rapport de pluie lieu / pluviomètre principal par mois
    spark.sql(f"""
        SELECT lieu, date_format(date, 'MM-dd') AS jour,
               avg(T2M) AS norm_t, avg(T2M_MAX) AS norm_tmax, avg(T2M_MIN) AS norm_tmin, avg(RH2M) AS norm_rh,
               avg(WS2M) AS norm_ws
        FROM nasa WHERE date BETWEEN DATE'{clim_debut}' AND DATE'{clim_fin}'
        GROUP BY lieu, date_format(date, 'MM-dd')""").createOrReplaceTempView("normales")
    spark.sql(f"""
        SELECT n.lieu, month(n.date) AS mois, sum(n.PRECTOTCORR) / nullif(sum(p.PRECTOTCORR), 0) AS rapport
        FROM nasa n JOIN nasa p ON p.lieu = '{principale}' AND p.date = n.date
        WHERE n.date BETWEEN DATE'{clim_debut}' AND DATE'{clim_fin}'
        GROUP BY n.lieu, month(n.date)""").createOrReplaceTempView("rapports")

    meteo = spark.sql(f"""
        WITH base AS (
          SELECT l.lieu, c.date, l.type, s.valeur AS pluie_sol, n.PRECTOTCORR AS pluie_nasa, f.facteur,
                 y.valeur AS pluie_principale, r.rapport,
                 n.T2M, n.T2M_MAX, n.T2M_MIN, n.RH2M, n.WS2M, n.ALLSKY_SFC_SW_DWN,
                 z.norm_t, z.norm_tmax, z.norm_tmin, z.norm_rh, z.norm_ws
          FROM calendrier c CROSS JOIN lieux l
          LEFT JOIN pluie_sol s ON s.lieu = l.lieu AND s.date = c.date
          LEFT JOIN nasa n ON n.lieu = l.lieu AND n.date = c.date
          LEFT JOIN facteurs f ON f.mois = month(c.date)
          LEFT JOIN pluie_sol y ON y.lieu = '{principale}' AND y.date = c.date
          LEFT JOIN rapports r ON r.lieu = l.lieu AND r.mois = month(c.date)
          LEFT JOIN normales z ON z.lieu = l.lieu AND z.jour = date_format(c.date, 'MM-dd'))
        SELECT lieu, date,
               round(CASE WHEN pluie_sol IS NOT NULL THEN pluie_sol
                          WHEN pluie_nasa IS NOT NULL THEN pluie_nasa * facteur
                          WHEN type = 'barrage' THEN pluie_principale * rapport END, 2) AS pluie_mm,
               CASE WHEN pluie_sol IS NOT NULL THEN 'sol'
                    WHEN pluie_nasa IS NOT NULL THEN 'nasa_recalee'
                    WHEN type = 'barrage' AND pluie_principale IS NOT NULL THEN 'ybt_transposee' END AS origine_pluie,
               round(coalesce(T2M, norm_t), 2) AS temperature_c,
               round(coalesce(T2M_MAX, norm_tmax), 2) AS temperature_max_c,
               round(coalesce(T2M_MIN, norm_tmin), 2) AS temperature_min_c,
               round(coalesce(RH2M, norm_rh), 2) AS humidite_pct,
               round(coalesce(WS2M, norm_ws), 2) AS vent_ms,
               ALLSKY_SFC_SW_DWN AS rayonnement_mj_m2,
               T2M IS NULL AS meteo_reconstituee
        FROM base""")

    # ET0 FAO-56 : une tâche par lieu (latitude et altitude propres à chaque lieu)
    infos = {r.lieu: (r.latitude, r.altitude_m) for r in lieux.collect()}

    def et0_lieu(pdf: pd.DataFrame) -> pd.DataFrame:
        lat, alt = infos[pdf.lieu.iloc[0]]
        m = pdf.set_index(pd.to_datetime(pdf.date)).rename(columns={
            "temperature_c": "T2M", "temperature_max_c": "T2M_MAX", "temperature_min_c": "T2M_MIN",
            "humidite_pct": "RH2M", "vent_ms": "WS2M", "rayonnement_mj_m2": "ALLSKY_SFC_SW_DWN"})
        return pd.DataFrame({"lieu": pdf.lieu.to_numpy(), "date": pdf.date.to_numpy(),
                             "et0_mm": et0_fao56(m, lat, alt).round(2).to_numpy()})

    et0 = meteo.groupBy("lieu").applyInPandas(et0_lieu, SCHEMA_ET0)
    meteo = (meteo.join(et0, ["lieu", "date"])
             .withColumn("source", F.when(F.col("meteo_reconstituee") | (F.col("origine_pluie") == "ybt_transposee"),
                                          "simule").otherwise("reel")))
    colonnes = ["lieu", "date", "pluie_mm", "origine_pluie", "temperature_c", "temperature_max_c", "temperature_min_c",
                "humidite_pct", "vent_ms", "rayonnement_mj_m2", "et0_mm", "meteo_reconstituee", "source"]
    return meteo.select(*colonnes), facteurs


# --- silver/debits -------------------------------------------------------------------------------------------------
def table_debits(spark: SparkSession, params: dict, grilles: DataFrame, meteo: DataFrame) -> tuple:
    conf = params["silver"]
    seuil, fin = conf["debits"]["seuil_crue_m3s"], conf["fin"]
    n_valid = conf["debits"]["validation_saisons"]
    reels = (grilles.where("variable = 'debit' AND qualite <> 'manquante'")
             .select("lieu", "date", F.col("valeur").alias("debit_m3s"), "qualite"))
    pluie = meteo.where(F.col("lieu") == conf["pluie_principale"]).select("date", "pluie_mm")
    entree = (reels.select("lieu").distinct().crossJoin(pluie)
              .join(reels.select("lieu", "date", "debit_m3s"), ["lieu", "date"], "left"))

    def simuler(pdf: pd.DataFrame) -> pd.DataFrame:
        pdf = pdf.assign(date=pd.to_datetime(pdf.date)).set_index("date").sort_index()
        debit, p = pdf.debit_m3s, pdf.pluie_mm
        derniere = debit.last_valid_index()
        # contrôle honnête : on apprend sans les dernières saisons, on les déroule sans voir leurs débits
        saison = derniere.year - (derniere.month < 9)          # saison hydrologique de la dernière mesure
        coupure = pd.Timestamp(year=saison - n_valid + 1, month=9, day=1)
        coef_v = h.ajuster_debit(debit[:coupure - pd.Timedelta(days=1)], p[:coupure - pd.Timedelta(days=1)])
        avant = debit[:coupure - pd.Timedelta(days=1)].dropna()
        valid = h.derouler_debit(coef_v, p[coupure:derniere], float(avant.iloc[-1]))
        score = h.nse(debit[coupure:derniere], valid)
        # modèle final sur tout le réel, déroulé du lendemain de la dernière mesure à aujourd'hui
        coef = h.ajuster_debit(debit[:derniere], p[:derniere])
        futur = p[derniere + pd.Timedelta(days=1):pd.Timestamp(fin)]
        sim = h.derouler_debit(coef, futur, float(debit[derniere]))
        return pd.DataFrame({"lieu": pdf.lieu.iloc[0], "date": sim.index.date, "debit_m3s": sim.round(3).to_numpy(),
                             "nse_validation": round(score, 3), "derniere_mesure": derniere.date(),
                             "coefficients": json.dumps(dict(zip(h.NOMS_DEBIT, np.round(coef, 4).tolist())))})

    simules = entree.groupBy("lieu").applyInPandas(simuler, SCHEMA_DEBITS_SIMULES).transform(cacher)
    debits = (reels.withColumn("source", F.lit("reel"))
              .unionByName(simules.select("lieu", "date", "debit_m3s", F.lit("simulee").alias("qualite"),
                                          F.lit("simule").alias("source")))
              .withColumn("crue", F.col("debit_m3s") >= seuil)
              .select("lieu", "date", "debit_m3s", "crue", "qualite", "source"))
    controle = simules.select("lieu", "nse_validation", "derniere_mesure", "coefficients").distinct()
    return debits, controle


# --- silver/barrages ----------------------------------------------------------------------------------------------
def table_barrages(spark: SparkSession, params: dict, reels: DataFrame, meteo: DataFrame, lieux: DataFrame) -> tuple:
    conf = params["silver"]["barrages"]
    entree = (meteo.join(lieux.where("type = 'barrage'").select("lieu", "capacite_mm3"), "lieu")
              .select("lieu", "date", "pluie_mm", "et0_mm", "capacite_mm3")
              .join(reels.select("lieu", "date", "reserve_mm3"), ["lieu", "date"], "left"))
    graines = {lieu: conf["graine"] + i for i, lieu in enumerate(conf["noms"].values())}

    def simuler(pdf: pd.DataFrame) -> pd.DataFrame:
        lieu = pdf.lieu.iloc[0]
        pdf = pdf.assign(date=pd.to_datetime(pdf.date)).sort_values("date").reset_index(drop=True)
        cap = float(pdf.capacite_mm3.iloc[0])
        dates = pd.DatetimeIndex(pdf.date)
        pluie, et0, mois = pdf.pluie_mm.to_numpy(float), pdf.et0_mm.to_numpy(float), dates.month.to_numpy()
        reel = pdf.dropna(subset=["reserve_mm3"])[["date", "reserve_mm3"]]
        bruit = h.bruit_gestion(len(pdf), conf["bruit_prelevements"], conf["persistance_bruit"], graines[lieu])
        prelevement = h.caler_prelevements(reel, pdf.set_index("date")[["pluie_mm", "et0_mm"]], cap, conf)
        cible = float(reel.reserve_mm3.mean() / cap)
        apport = h.caler_apports(pluie, et0, mois, dates, cap, conf, prelevement, bruit, cible)
        reserve = h.simuler_reserve(pluie, et0, mois, cap, conf, apport, prelevement, bruit)
        return pd.DataFrame({"lieu": lieu, "date": dates.date, "reserve_mm3": reserve.round(3),
                             "taux_remplissage_pct": (100 * reserve / cap).round(2),
                             "apport_mm3_par_mm": round(apport, 5), "prelevement_base_mm3_j": round(prelevement, 5),
                             "remplissage_cible_pct": round(100 * cible, 2)})

    simules = entree.groupBy("lieu").applyInPandas(simuler, SCHEMA_BARRAGES_SIMULES).transform(cacher)
    colonnes = ["lieu", "date", "reserve_mm3", "taux_remplissage_pct", "source"]
    barrages = (reels.withColumn("source", F.lit("reel")).select(*colonnes)
                .unionByName(simules.withColumn("source", F.lit("simule")).select(*colonnes)))
    calage = simules.select("lieu", "apport_mm3_par_mm", "prelevement_base_mm3_j", "remplissage_cible_pct").distinct()
    return barrages, calage


# --- écriture et contrôles --------------------------------------------------------------------------------------------
def ecrire(df: DataFrame, table: str, partition: str | None = "lieu") -> str:
    ecriture = df.write.format("delta").mode("overwrite").option("overwriteSchema", "true")
    if partition:
        ecriture = ecriture.partitionBy(partition)
    ecriture.save(chemin("silver", table))
    return chemin("silver", table)


def graphique_m4(spark: SparkSession, params: dict) -> dict:
    """Réserve simulée et réserve réelle de chaque barrage, d'août 2026 à aujourd'hui, et écarts sur les jours réels."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    df = (spark.read.format("delta").load(chemin("silver", "barrages"))
          .where(F.col("date") >= "2026-08-01").toPandas())
    noms = {v: k for k, v in params["silver"]["barrages"]["noms"].items()}
    noms.update({lieu: c["nom"] for lieu, c in params["silver"]["lieux"].items()})
    lieux = sorted(df.lieu.unique())
    fig, axes = plt.subplots(len(lieux), 1, figsize=(11, 2.6 * len(lieux)), sharex=True)
    ecarts = {}
    for ax, lieu in zip(np.atleast_1d(axes), lieux):
        d = df[df.lieu == lieu].pivot_table(index="date", columns="source", values="reserve_mm3").sort_index()
        ax.plot(d.index, d["simule"], color="#1684b8", lw=2, label="simulé (bilan d'eau)")
        ax.plot(d.index, d["reel"], color="#216744", lw=2, marker="o", ms=2.5, label="réel (data.gov.ma)")
        ax.set_title(noms.get(lieu, lieu), fontsize=10, loc="left")
        ax.set_ylabel("Mm³")
        ax.grid(alpha=0.25)
        commun = d.dropna(subset=["reel", "simule"])
        ecarts[lieu] = {"jours": len(commun),
                        "mae_mm3": round(float((commun.simule - commun.reel).abs().mean()), 3),
                        "biais_mm3": round(float((commun.simule - commun.reel).mean()), 3),
                        "reel_moyen_mm3": round(float(commun.reel.mean()), 3),
                        "correlation_variations": round(float(commun.simule.diff().corr(commun.reel.diff())), 3)}
    np.atleast_1d(axes)[0].legend(loc="upper right", fontsize=8)
    fig.suptitle("M4 · réserve des barrages du Tensift : simulé contre réel (août → décembre 2026)", fontsize=12)
    fig.tight_layout()
    sortie = RAPPORTS / "figures" / "m4_simule_vs_reel_2026.png"
    sortie.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(sortie, dpi=130)
    plt.close(fig)
    return ecarts


def construire(params: dict) -> dict:
    debut = time.time()
    spark = session("fellah360-silver")
    grilles = lire_grilles(spark, params).transform(cacher)
    reels = lire_barrages_reels(spark, params).transform(cacher)
    nasa = lire_nasa(spark).transform(cacher)

    lieux = table_lieux(spark, params, reels).transform(cacher)
    ecrire(lieux, "lieux", partition=None)
    meteo, facteurs = table_meteo(spark, params, grilles, nasa, lieux)
    ecrire(meteo, "meteo")
    meteo = spark.read.format("delta").load(chemin("silver", "meteo")).transform(cacher)     # relue : calcul fait une fois

    debits, controle_debits = table_debits(spark, params, grilles, meteo)
    ecrire(debits, "debits")
    barrages, calage = table_barrages(spark, params, reels, meteo, lieux)
    ecrire(barrages, "barrages")

    def resume(table: str, *colonnes: str) -> list[dict]:
        t = spark.read.format("delta").load(chemin("silver", table))
        return [r.asDict() for r in t.groupBy(*colonnes).agg(
            F.count("*").alias("lignes"), F.min("date").cast("string").alias("debut"),
            F.max("date").cast("string").alias("fin")).orderBy(*colonnes).collect()]

    rapport = {
        "duree_s": None,
        "tables": {t: chemin("silver", t) for t in ("lieux", "meteo", "debits", "barrages")},
        "meteo": resume("meteo", "lieu", "source"),
        "origine_pluie": resume("meteo", "origine_pluie"),
        "debits": resume("debits", "lieu", "source"),
        "barrages": resume("barrages", "lieu", "source"),
        "recalage_pluie": {int(r.mois): round(float(r.facteur), 3) for r in facteurs.collect()},
        "modele_pluie_debit": [{**r.asDict(), "derniere_mesure": str(r.derniere_mesure),
                                "coefficients": json.loads(r.coefficients)} for r in controle_debits.collect()],
        "calage_barrages": [r.asDict() for r in calage.collect()],
        "m4_simule_vs_reel_2026": graphique_m4(spark, params),
    }
    rapport["duree_s"] = round(time.time() - debut, 1)
    sortie = RAPPORTS / "silver" / "resume.json"
    sortie.parent.mkdir(parents=True, exist_ok=True)
    sortie.write_text(json.dumps(rapport, ensure_ascii=False, indent=2, default=str))
    log.info("silver écrit en %.0f s : %s", rapport["duree_s"], sortie)
    return rapport


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--params", default="params.yaml")
    construire(yaml.safe_load(Path(ap.parse_args().params).read_text()))


if __name__ == "__main__":
    main()

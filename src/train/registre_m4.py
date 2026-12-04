"""Registre MLflow de M4 (« m4_barrages ») : le meilleur modèle de chaque outil devient une version, le meilleur
de tous est PROPOSÉ comme champion
(les alias sont posés par src/train/promote.py, après la porte de qualité).

Règles (les mêmes que M1 à M3, avec la métrique de M4) :
- on ne regarde que les exécutions complètes (pas le mode développement) du cycle en cours, la plus récente
  de chaque réglage ;
- meilleur d'un outil = MAE (Mm³) la plus basse sur la VALIDATION (septembre 2026 réel), puis RMSE ;
- la référence « réserve inchangée » (cahier des charges) est inscrite aussi : c'est le repli ;
- @champion = la meilleure version qui bat « réserve inchangée » sur la validation (MAE strictement plus basse) ;
  @challenger = la suivante. Le test ne sert qu'à rendre compte (étiquette bat_reference_test).
Les exécutions Orange n'ont pas de modèle MLflow (modèle Orange .pkcls) : elles sont comparées, pas inscrites.

Sorties : reports/metrics/m4_comparaison.csv, reports/metrics/m4_registre.json
Usage   : python -m src.train.registre_m4
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import pandas as pd
import yaml

from src.train.registre import executions

log = logging.getLogger("registre_m4")
MODELE = "m4_barrages"
OUTILS_INSCRITS = ["reference", "flaml", "h2o", "ebm"]


def cle_selection(df: pd.DataFrame) -> pd.DataFrame:
    return df.sort_values(["mae_validation", "rmse_validation"])


def inscrire(client, r, cycle: int, ref_test: float) -> str:
    import mlflow

    try:
        client.get_registered_model(MODELE)
    except Exception:  # noqa: BLE001
        client.create_registered_model(MODELE, description=(
            "Fellah360 · M4 réserve des 5 barrages du Tensift à J+7 (Mm³), avec fourchette conforme. Appris sur "
            "un réservoir simulé, choisi sur septembre 2026 réel. Une version par outil et par cycle."))
    for v in client.search_model_versions(f"name = '{MODELE}'"):
        if v.run_id == r.run_id:
            return v.version
    mv = mlflow.register_model(f"runs:/{r.run_id}/modele", MODELE)
    etiquettes = {"outil": r.tag_outil, "execution": r.execution, "cycle": str(cycle),
                  "donnees_dvc": r.get("tag_donnees_dvc", ""),
                  "mae_validation": f"{r.mae_validation:.3f}", "mae_test": f"{r.mae_test:.3f}",
                  "mae_test_grand": f"{r.get('mae_test_grand', float('nan')):.3f}",
                  "mae_test_petit": f"{r.get('mae_test_petit', float('nan')):.3f}",
                  "couverture_intervalle_test": f"{r.couverture_intervalle_test:.2f}",
                  "bat_reference_test": "oui" if r.mae_test < ref_test else "non"}
    for k, v in etiquettes.items():
        client.set_model_version_tag(MODELE, mv.version, k, v)
    return mv.version


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("mlflow").setLevel(logging.WARNING)
    from mlflow import MlflowClient

    conf = yaml.safe_load(Path("params.yaml").read_text())["m4"]
    cycle = conf["entrainement"]["cycle"]
    client = MlflowClient()

    df = executions(client, "m4_barrages", cycle)
    if df.empty:
        raise SystemExit("Aucune exécution complète de M4 : lancer d'abord make m4")
    out = Path("reports/metrics")
    out.mkdir(parents=True, exist_ok=True)
    colonnes = ["execution", "tag_outil", "param_meilleur_algorithme", "mae_validation", "rmse_validation",
                "r2_variation_validation", "mae_test", "rmse_test", "r2_variation_test", "mae_pct_capacite_test",
                "mae_test_grand", "mae_test_petit", "couverture_intervalle_test", "largeur_intervalle_test",
                "duree_entrainement_s", "run_id"]
    cle_selection(df)[[c for c in colonnes if c in df]].round(4).to_csv(out / "m4_comparaison.csv", index=False)

    ref = df[df.execution == "reference-inchangee"].iloc[0]
    inscrits = df[df.tag_outil.isin(OUTILS_INSCRITS) & (df.get("tag_modele_journalise") == "oui")]
    inscrits = inscrits[(inscrits.tag_outil != "reference") | (inscrits.param_regle == "inchangee")]
    versions = {}
    for _, r in cle_selection(inscrits).groupby("tag_outil").head(1).iterrows():
        versions[r.tag_outil] = {"version": inscrire(client, r, cycle, ref.mae_test), "execution": r.execution,
                                 "ligne": r}
        log.info("%-10s → %s v%s (%s, MAE val %.3f)", r.tag_outil, MODELE, versions[r.tag_outil]["version"],
                 r.execution, r.mae_validation)

    candidats = [v for o, v in versions.items()
                 if o != "reference" and v["ligne"].mae_validation < ref.mae_validation]
    candidats.sort(key=lambda v: (v["ligne"].mae_validation, v["ligne"].rmse_validation))
    if not candidats:
        champion, challenger = versions["reference"], None
        log.warning("Aucun modèle ne bat « réserve inchangée » sur la validation : @champion = la référence")
    else:
        champion = candidats[0]
        challenger = candidats[1] if len(candidats) > 1 else versions["reference"]
    # les alias @champion / @challenger ne sont posés que par src/train/promote.py (porte de qualité)

    c = champion["ligne"]
    resume = {"cycle": cycle,
              "reference": {"execution": ref.execution, "mae_validation": round(ref.mae_validation, 3),
                            "mae_test": round(ref.mae_test, 3)},
              "versions": {o: {"version": v["version"], "execution": v["execution"]} for o, v in versions.items()},
              "champion": {"version": champion["version"], "execution": champion["execution"],
                           "mae_validation": round(c.mae_validation, 3), "mae_test": round(c.mae_test, 3),
                           "bat_reference_test": bool(c.mae_test < ref.mae_test)},
              "challenger": ({"version": challenger["version"], "execution": challenger["execution"]}
                             if challenger else None)}
    (out / "m4_registre.json").write_text(json.dumps(resume, indent=2, ensure_ascii=False))
    log.info("@champion = %s v%s (%s) : MAE val %.3f / test %.3f Mm³ (réserve inchangée %.3f / %.3f)", MODELE,
             champion["version"], champion["execution"], c.mae_validation, c.mae_test, ref.mae_validation,
             ref.mae_test)


if __name__ == "__main__":
    main()

"""Registre MLflow de M2 (« m2_debit ») : le meilleur modèle de chaque outil devient une version, le meilleur
de tous est PROPOSÉ comme champion (les alias sont posés par src/train/promote.py, après la porte de qualité).

Règles (les mêmes que M1, avec la métrique de M2) :
- on ne regarde que les exécutions complètes (pas le mode développement) du cycle en cours, la plus récente
  de chaque réglage ;
- meilleur d'un outil = PR-AUC « crue » la plus haute sur la VALIDATION (puis F1 « crue ») ;
- la référence « persistance » (demain = aujourd'hui) est inscrite aussi : c'est le repli ;
- @champion = la meilleure version qui bat la persistance sur la validation (PR-AUC strictement plus haute) ;
  @challenger = la suivante. Le test ne sert qu'à rendre compte (étiquette bat_reference_test).
Les exécutions Orange n'ont pas de modèle MLflow (modèle Orange .pkcls) : elles sont comparées, pas inscrites.

Sorties : reports/metrics/m2_comparaison.csv, reports/metrics/m2_registre.json
Usage   : python -m src.train.registre_m2
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import pandas as pd
import yaml

from src.train.registre import executions

log = logging.getLogger("registre_m2")
MODELE = "m2_debit"
OUTILS_INSCRITS = ["reference", "flaml", "h2o", "ebm"]


def cle_selection(df: pd.DataFrame) -> pd.DataFrame:
    return df.sort_values(["pr_auc_crue_validation", "f1_crue_validation"], ascending=False)


def inscrire(client, r, cycle: int, ref_test: float) -> str:
    import mlflow

    try:
        client.get_registered_model(MODELE)
    except Exception:  # noqa: BLE001
        client.create_registered_model(MODELE, description=(
            "Fellah360 · M2 pluie → débit : crue de J+1 (débit ≥ 10 m³/s) et débit en quantiles. "
            "Une version par outil et par cycle."))
    for v in client.search_model_versions(f"name = '{MODELE}'"):
        if v.run_id == r.run_id:
            return v.version
    mv = mlflow.register_model(f"runs:/{r.run_id}/modele", MODELE)
    etiquettes = {"outil": r.tag_outil, "execution": r.execution, "cycle": str(cycle),
                  "donnees_dvc": r.get("tag_donnees_dvc", ""),
                  "pr_auc_crue_validation": f"{r.pr_auc_crue_validation:.3f}",
                  "pr_auc_crue_test": f"{r.pr_auc_crue_test:.3f}",
                  "rappel_crue_test": f"{r.rappel_crue_test:.3f}",
                  "precision_crue_test": f"{r.precision_crue_test:.3f}",
                  "seuil_decision": f"{r.seuil_decision:.3f}",
                  "bat_reference_test": "oui" if r.pr_auc_crue_test > ref_test else "non"}
    for k, v in etiquettes.items():
        client.set_model_version_tag(MODELE, mv.version, k, v)
    return mv.version


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("mlflow").setLevel(logging.WARNING)
    from mlflow import MlflowClient

    conf = yaml.safe_load(Path("params.yaml").read_text())["m2"]
    cycle = conf["entrainement"]["cycle"]
    client = MlflowClient()

    df = executions(client, "m2_debit", cycle)
    if df.empty:
        raise SystemExit("Aucune exécution complète de M2 : lancer d'abord make m2")
    out = Path("reports/metrics")
    out.mkdir(parents=True, exist_ok=True)
    colonnes = ["execution", "tag_outil", "param_meilleur_algorithme", "pr_auc_crue_validation", "f1_crue_validation",
                "pr_auc_crue_test", "rappel_crue_test", "precision_crue_test", "f1_crue_test",
                "fausses_alertes_test", "seuil_decision", "couverture_q10_q90_test", "duree_entrainement_s",
                "run_id"]
    cle_selection(df)[[c for c in colonnes if c in df]].round(4).to_csv(out / "m2_comparaison.csv", index=False)

    ref = df[df.execution == "reference-persistance"].iloc[0]
    inscrits = df[df.tag_outil.isin(OUTILS_INSCRITS) & (df.get("tag_modele_journalise") == "oui")]
    inscrits = inscrits[(inscrits.tag_outil != "reference") | (inscrits.param_regle == "persistance")]
    versions = {}
    for _, r in cle_selection(inscrits).groupby("tag_outil").head(1).iterrows():
        versions[r.tag_outil] = {"version": inscrire(client, r, cycle, ref.pr_auc_crue_test),
                                 "execution": r.execution, "ligne": r}
        log.info("%-10s → %s v%s (%s, PR-AUC val %.3f)", r.tag_outil, MODELE, versions[r.tag_outil]["version"],
                 r.execution, r.pr_auc_crue_validation)

    candidats = [v for o, v in versions.items()
                 if o != "reference" and v["ligne"].pr_auc_crue_validation > ref.pr_auc_crue_validation]
    candidats.sort(key=lambda v: (-v["ligne"].pr_auc_crue_validation, -v["ligne"].f1_crue_validation))
    if not candidats:
        champion, challenger = versions["reference"], None
        log.warning("Aucun modèle ne bat la persistance sur la validation : @champion = la référence")
    else:
        champion = candidats[0]
        challenger = candidats[1] if len(candidats) > 1 else versions["reference"]
    # les alias @champion / @challenger ne sont posés que par src/train/promote.py (porte de qualité)

    c = champion["ligne"]
    resume = {"cycle": cycle,
              "reference": {"execution": ref.execution, "pr_auc_crue_validation": round(ref.pr_auc_crue_validation, 4),
                            "pr_auc_crue_test": round(ref.pr_auc_crue_test, 4)},
              "versions": {o: {"version": v["version"], "execution": v["execution"]} for o, v in versions.items()},
              "champion": {"version": champion["version"], "execution": champion["execution"],
                           "pr_auc_crue_validation": round(c.pr_auc_crue_validation, 4),
                           "pr_auc_crue_test": round(c.pr_auc_crue_test, 4),
                           "bat_reference_test": bool(c.pr_auc_crue_test > ref.pr_auc_crue_test)},
              "challenger": ({"version": challenger["version"], "execution": challenger["execution"]}
                             if challenger else None)}
    (out / "m2_registre.json").write_text(json.dumps(resume, indent=2, ensure_ascii=False))
    log.info("@champion = %s v%s (%s) : PR-AUC crue val %.3f / test %.3f (persistance %.3f / %.3f)", MODELE,
             champion["version"], champion["execution"], c.pr_auc_crue_validation, c.pr_auc_crue_test,
             ref.pr_auc_crue_validation, ref.pr_auc_crue_test)


if __name__ == "__main__":
    main()

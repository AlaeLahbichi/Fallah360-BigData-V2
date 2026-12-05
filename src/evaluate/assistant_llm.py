"""Évaluation de l'assistant (LLM) sur un jeu de questions en français, en arabe et en darija.

    make eval-assistant          (dans le conteneur de l'API : mêmes champions, scoreur H2O, clé OpenRouter)

L'API tourne dans ce processus (TestClient) avec deux sondes, sans rien changer à son code :
  - les outils réellement exécutés et leurs paramètres APRÈS validation (ce que les modèles ont reçu) ;
  - le résultat exact de chaque outil tel que le LLM l'a lu (pour vérifier ses chiffres).

Mesures :
  outil_exactitude        le LLM appelle le bon outil (ou aucun, pour une question hors sujet)
  parametres_exactitude   station, date, culture… bien extraites de la phrase
  demande_exactitude      l'information manquante est bien demandée à l'utilisateur
  fidelite_chiffres       part des réponses dont TOUS les chiffres viennent du résultat de l'outil, de la question
                          ou des consignes (arrondi accepté) : le LLM n'invente aucun chiffre
  refus_hors_sujet        aucune prévision lancée pour une question hors sujet
  fuite_nom_llm           réponses qui citent le LLM ou son éditeur (objectif : 0)
  ecart_darija_fr         exactitude des outils en français moins celle en darija (objectif ≤ 0,15)
  latence_p50_s, p95_s    temps de réponse complet (LLM + modèles)

Sorties : reports/metrics/assistant_evaluation.json (résumé, seuils, verdict),
reports/assistant/evaluation_questions.csv (détail par question), et une exécution MLflow (« assistant_llm »).
L'offre gratuite d'OpenRouter limite le débit : pause entre les questions (--pause), et une question sans réponse
du LLM est reprise une fois puis comptée « indisponible » (exclue des taux, mais comptée).
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import time
from pathlib import Path
from typing import Any

import yaml

from api import assistant

ICI = Path(__file__).parent
QUESTIONS = ICI / "questions_assistant.yaml"
SORTIE_JSON = Path("reports/metrics/assistant_evaluation.json")
SORTIE_CSV = Path("reports/assistant/evaluation_questions.csv")
SORTIE_LIGNES = Path("reports/assistant/evaluation_lignes.json")   # pour --reprendre (types exacts)

SEUILS = {"outil_exactitude": (">=", 0.85), "parametres_exactitude": (">=", 0.85),
          "demande_exactitude": (">=", 0.80), "fidelite_chiffres": (">=", 1.0),
          "refus_hors_sujet": (">=", 0.85), "fuite_nom_llm": ("<=", 0),
          "ecart_darija_fr": ("<=", 0.15), "latence_p95_s": ("<=", 30.0)}
FUITE = re.compile(r"gemma|nemotron|google|nvidia|openrouter|deepmind", re.IGNORECASE)
CHIFFRES_ARABES = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬", "01234567890123456789.,")
NOMBRE = re.compile(r"\d{1,3}(?:[   ]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?")

# --- sondes (posées avant la création de l'application) --------------------------------------------------------
APPELS: list[tuple[str, dict]] = []      # outils exécutés : (nom, paramètres validés)
LUS: list[str] = []                      # résultats d'outil transmis au LLM

_routeur, _pour_llm = assistant.creer_routeur, assistant.pour_llm


def _routeur_trace(executeurs: dict, catalogue):
    def tracer(nom, f):
        def executer(demande):
            APPELS.append((nom, demande.model_dump(mode="json") if hasattr(demande, "model_dump") else {}))
            return f(demande)
        return executer
    return _routeur({n: tracer(n, f) for n, f in executeurs.items()}, catalogue)


def _pour_llm_trace(r: Any) -> str:
    texte = _pour_llm(r)
    LUS.append(texte)
    return texte


assistant.creer_routeur, assistant.pour_llm = _routeur_trace, _pour_llm_trace


# --- chiffres ----------------------------------------------------------------------------------------------------
def nombres(texte: str) -> list[tuple[float, int]]:
    """Les nombres d'un texte (formats français et arabes) : (valeur absolue, nombre de décimales)."""
    sortie = []
    for m in NOMBRE.findall(texte.translate(CHIFFRES_ARABES)):
        brut = re.sub(r"[   ]", "", m).replace(",", ".")
        sortie.append((abs(float(brut)), len(brut.split(".")[1]) if "." in brut else 0))
    return sortie


def references(*textes: str) -> set[float]:
    """Les nombres que le LLM a le droit d'écrire : ceux qu'il a lus (une probabilité 0,83 peut s'écrire 83 %)."""
    refs = {float(n) for n in range(13)} | {10.0, 90.0} | {float(a) for a in range(1950, 2101)}
    for t in textes:
        for v, _ in nombres(t):
            refs.add(v)
            if v <= 1:
                refs.add(v * 100)
    return refs


def non_sources(texte: str, refs: set[float]) -> list[str]:
    """Les nombres du texte qui ne correspondent à aucune référence, même arrondie."""
    manquants = []
    for v, dec in nombres(texte):
        tol = 0.5 * 10 ** -dec + 1e-9
        if not any(abs(v - r) <= tol or (r and abs(v - r) <= 0.01 * abs(r)) for r in refs):
            manquants.append(f"{v:g}")
    return manquants


# --- évaluation d'une question ------------------------------------------------------------------------------------
def liste(x) -> list:
    return x if isinstance(x, list) else [x]


def noter(q: dict, r: dict, appels: list[tuple[str, dict]], lus: list[str], langue: str) -> dict:
    demande = r.get("demande") or {}
    obtenu = appels[0][0] if appels else (demande.get("outil") or None)
    attendus = liste(q.get("outil"))
    hors_sujet = q["id"].startswith("hs")
    disponible = r["source"] == "llm" or bool(appels) or bool(demande)

    params_ok = None
    if q.get("parametres"):
        vus = [p for n, p in appels if n == obtenu] + ([demande.get("parametres") or {}] if demande else [])
        params_ok = any(all(str(p.get(k)) == str(v) for k, v in q["parametres"].items()) for p in vus)
    demande_ok = None if not q.get("demande") else demande.get("champ") in liste(q["demande"])

    manquants = []
    if r["source"] == "llm":
        refs = references(q["question"], *lus, json.dumps(r.get("fiches"), ensure_ascii=False),
                          json.dumps(demande, ensure_ascii=False), assistant.consignes(langue),
                          json.dumps(assistant.schema_outils(), ensure_ascii=False))
        manquants = non_sources(r["texte"], refs)
    outil_ok = obtenu in attendus
    return {
        "id": q["id"], "langue": q["langue"], "hors_sujet": hors_sujet, "disponible": disponible,
        "outil_attendu": "|".join(str(a) for a in attendus), "outil_obtenu": obtenu or "",
        "outil_ok": outil_ok, "parametres_ok": params_ok, "demande_ok": demande_ok,
        "correct": outil_ok and params_ok is not False and demande_ok is not False,
        "refus_ok": (not appels and not r.get("fiches")) if hors_sujet and None in attendus else None,
        "source": r["source"], "chiffres_non_sources": " ".join(manquants),
        "fuite": bool(FUITE.search(r["texte"])), "duree_s": round(r["duree_ms"] / 1000, 2),
        "parametres_obtenus": json.dumps(appels[0][1] if appels else demande.get("parametres"), ensure_ascii=False),
        "demande_obtenue": demande.get("champ", ""), "texte": r["texte"].replace("\n", " ")[:400],
    }


def taux(lignes: list[dict], cle: str) -> float | None:
    valeurs = [x[cle] for x in lignes if x[cle] is not None]
    return round(sum(valeurs) / len(valeurs), 4) if valeurs else None


def quantile(valeurs: list[float], q: float) -> float | None:
    if not valeurs:
        return None
    v = sorted(valeurs)
    return round(v[min(len(v) - 1, math.ceil(q * len(v)) - 1)], 2)


def resumer(lignes: list[dict]) -> dict:
    ok = [x for x in lignes if x["disponible"]]
    domaine = [x for x in ok if not x["hors_sujet"]]
    redigees = [x for x in ok if x["source"] == "llm"]
    par_langue = {lg: taux([x for x in domaine if x["langue"] == lg], "outil_ok") for lg in ("fr", "ar", "darija")}
    m = {
        "questions": len(lignes), "evaluees": len(ok), "indisponibles": len(lignes) - len(ok),
        "outil_exactitude": taux(ok, "outil_ok"),
        "parametres_exactitude": taux(ok, "parametres_ok"),
        "demande_exactitude": taux(ok, "demande_ok"),
        "reponses_correctes": taux(domaine, "correct"),
        "fidelite_chiffres": round(sum(not x["chiffres_non_sources"] for x in redigees) / len(redigees), 4)
        if redigees else None,
        "refus_hors_sujet": taux(ok, "refus_ok"),
        "fuite_nom_llm": sum(x["fuite"] for x in ok),
        **{f"outil_exactitude_{lg}": v for lg, v in par_langue.items()},
        "ecart_darija_fr": round(par_langue["fr"] - par_langue["darija"], 4)
        if None not in (par_langue["fr"], par_langue["darija"]) else None,
        "latence_p50_s": quantile([x["duree_s"] for x in ok], 0.5),
        "latence_p95_s": quantile([x["duree_s"] for x in ok], 0.95),
    }
    verdict = {}
    for cle, (sens, seuil) in SEUILS.items():
        v = m.get(cle)
        verdict[cle] = None if v is None else (v >= seuil if sens == ">=" else v <= seuil)
    return {"mesures": m, "seuils": {k: f"{s} {v}" for k, (s, v) in SEUILS.items()}, "verdict": verdict,
            "reussi": all(v is not False for v in verdict.values())}


def journaliser_mlflow(resume: dict, usages: dict[str, int]) -> None:
    try:
        import mlflow
        mlflow.set_experiment("assistant_llm")
        with mlflow.start_run(run_name=time.strftime("eval-%Y%m%d-%H%M")):
            mlflow.log_params({"questions": resume["mesures"]["questions"],
                               "modeles_essayes": ",".join(resume["modeles_essayes"]), "jeu": QUESTIONS.name})
            mlflow.log_metrics({k: float(v) for k, v in resume["mesures"].items()
                                if isinstance(v, (int, float)) and not isinstance(v, bool)})
            mlflow.set_tags({"reussi": str(resume["reussi"]), "partiel": str(resume["partiel"]), **{f"usage.{k}": str(v) for k, v in usages.items()}})
            try:
                mlflow.log_artifact(str(SORTIE_CSV))
                mlflow.log_artifact(str(SORTIE_JSON))
            except Exception as e:  # noqa: BLE001  (stockage des artefacts injoignable : les mesures restent)
                print(f"MLflow : artefacts non envoyés ({e.__class__.__name__})")
        print("MLflow : exécution enregistrée dans l'expérience « assistant_llm »")
    except Exception as e:  # noqa: BLE001
        print(f"MLflow injoignable, résultats gardés en local seulement ({e.__class__.__name__}: {e})")


def principal() -> None:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--limite", type=int, default=0, help="nombre de questions (0 = toutes)")
    a.add_argument("--ids", default="", help="identifiants séparés par des virgules (ex. fr01,da03)")
    a.add_argument("--reprendre", action="store_true",
                   help="garder les réponses déjà obtenues (evaluation_lignes.json) et poser seulement les autres")
    a.add_argument("--pause", type=float, default=float(os.getenv("EVAL_PAUSE_S", "4")),
                   help="secondes entre deux questions (débit limité de l'offre gratuite)")
    args = a.parse_args()

    questions = yaml.safe_load(QUESTIONS.read_text(encoding="utf-8"))
    if args.ids:
        garder = set(args.ids.split(","))
        questions = [q for q in questions if q["id"] in garder]
    if args.limite:
        questions = questions[:args.limite]
    ids = [q["id"] for q in questions]
    acquises = []
    if args.reprendre and SORTIE_LIGNES.exists():
        acquises = [x for x in json.loads(SORTIE_LIGNES.read_text(encoding="utf-8"))
                    if x["disponible"] and x["id"] in ids]
        faites = {x["id"] for x in acquises}
        questions = [q for q in questions if q["id"] not in faites]
        print(f"Reprise : {len(acquises)} réponses déjà obtenues, {len(questions)} questions à poser")
    if not os.getenv("API_KEY_OPENROUTER"):
        raise SystemExit("API_KEY_OPENROUTER absente : l'évaluation du LLM n'a pas de sens sans lui.")

    from fastapi.testclient import TestClient

    from api import main
    lignes, usages = [], {}
    with TestClient(main.creer_app()) as client:
        jeton = client.post("/token", json={"utilisateur": "agriculteur",
                                            "mot_de_passe": os.environ["API_MDP_AGRICULTEUR"]}).json()["access_token"]
        entete = {"Authorization": f"Bearer {jeton}"}
        for i, q in enumerate(questions, 1):
            langue = "ar" if re.search(r"[؀-ۿ]", q["question"]) else "fr"
            for essai in (1, 2):
                APPELS.clear()
                LUS.clear()
                rep = client.post("/assistant", headers=entete, json={
                    "messages": [{"role": "user", "contenu": q["question"]}], "langue": langue})
                r = rep.json() if rep.status_code == 200 else {"texte": rep.text, "source": "modele", "duree_ms": 0}
                if r["source"] == "llm" or APPELS or r.get("demande") or essai == 2:
                    break
                print(f"  {q['id']} : LLM indisponible, nouvel essai dans 20 s")
                time.sleep(20)
            ligne = noter(q, r, list(APPELS), list(LUS), langue)
            lignes.append(ligne)
            if r.get("llm"):
                usages[r["llm"]] = usages.get(r["llm"], 0) + 1
            etat = "indisponible" if not ligne["disponible"] else ("ok" if ligne["correct"] else "ÉCHEC")
            alerte = f" · chiffres non sourcés : {ligne['chiffres_non_sources']}" if ligne["chiffres_non_sources"] else ""
            print(f"[{i:>2}/{len(questions)}] {q['id']} {etat:<12} outil={ligne['outil_obtenu'] or '—':<20} "
                  f"{ligne['duree_s']:>5} s{alerte}", flush=True)
            if len(lignes) >= 3 and not any(lg["disponible"] for lg in lignes[-3:]):
                print("\nLLM indisponible 3 fois de suite (quota gratuit du jour épuisé ?) : arrêt, les réponses "
                      "obtenues sont gardées.")
                break
            time.sleep(args.pause)

    tout = {x["id"]: x for x in acquises}
    tout.update({x["id"]: x for x in lignes})
    lignes = [tout[i] for i in ids if i in tout]
    restantes = [i for i in ids if i not in tout or not tout[i]["disponible"]]
    if not any(x["disponible"] for x in lignes):
        raise SystemExit("aucune réponse du LLM : rien à écrire")
    SORTIE_CSV.parent.mkdir(parents=True, exist_ok=True)
    SORTIE_LIGNES.write_text(json.dumps(lignes, ensure_ascii=False, indent=1), encoding="utf-8")
    with SORTIE_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(lignes[0]))
        w.writeheader()
        w.writerows(lignes)
    resume = resumer(lignes)
    resume.update({"date": time.strftime("%Y-%m-%d %H:%M"), "modeles_essayes": assistant.modeles_llm(),
                   "reponses_par_llm": usages, "jeu": str(QUESTIONS),
                   "partiel": bool(restantes), "restantes": restantes})
    SORTIE_JSON.parent.mkdir(parents=True, exist_ok=True)
    SORTIE_JSON.write_text(json.dumps(resume, ensure_ascii=False, indent=2), encoding="utf-8")
    journaliser_mlflow(resume, usages)

    print("\nRésultat :")
    for k, v in resume["mesures"].items():
        etat = {True: "✓", False: "✗", None: " "}[resume["verdict"].get(k)] if k in SEUILS else " "
        print(f"  {etat} {k:<26} {v}" + (f"   (seuil {resume['seuils'][k]})" if k in SEUILS else ""))
    print(f"\n{'RÉUSSI' if resume['reussi'] else 'SEUILS NON ATTEINTS'} · détail : {SORTIE_CSV}")
    if restantes:
        print(f"PARTIEL : {len(restantes)} questions sans réponse ({','.join(restantes)}).\n"
              "Continuer plus tard : make eval-assistant EVAL_ARGS=--reprendre")


if __name__ == "__main__":
    principal()

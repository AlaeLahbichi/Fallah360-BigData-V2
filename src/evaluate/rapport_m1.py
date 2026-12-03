"""Rapport de comparaison de M1 : toutes les exécutions, toutes les plateformes, sur une seule page HTML.

Contenu : tableau de toutes les exécutions (références, Orange, FLAML, H2O, EBM, M0), deux graphiques
(rappel/précision « sèche » en test ; rappel par date de décision), puis le détail de chaque plateforme :
les 12 algorithmes d'Orange, les essais de FLAML, le classement interne de H2O, les facteurs d'EBM,
le contrôle du climat simulé par M0, et le registre (@champion, @challenger).

Sortie : reports/m1_comparaison.html (s'ouvre dans un navigateur, sans connexion)
Usage  : python -m src.evaluate.rapport_m1
"""
from __future__ import annotations

import base64
import html
import json
import logging
from datetime import datetime
from pathlib import Path

import pandas as pd
import yaml

from src.train.registre import cle_selection, executions

log = logging.getLogger("rapport")
SORTIE = Path("reports/m1_comparaison.html")
PLATEFORMES = ["reference", "orange", "flaml", "h2o", "ebm", "statistique"]
NOM = {"reference": "Références", "orange": "Orange", "flaml": "FLAML", "h2o": "H2O", "ebm": "EBM",
       "statistique": "M0 (générateur)"}
DATES = ["11-01", "12-01", "01-01", "02-01", "03-01"]
NOM_DATE = {"11-01": "1er nov.", "12-01": "1er déc.", "01-01": "1er janv.", "02-01": "1er févr.", "03-01": "1er mars"}

CSS = """
.viz-root{color-scheme:light;--surface-1:#fff;--surface-2:#f6f6f4;--text-primary:#191919;--text-secondary:#666;
 --grid:#e4e4e0;--series-1:#257de0;--series-2:#f47230;--series-3:#00b894;--series-4:#f2a600;--series-5:#ee7fac;
 --series-6:#008a17;--ok:#008a17;--ko:#ec4647}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;
 --surface-1:#191919;--surface-2:#232323;--text-primary:#efefef;--text-secondary:#9c9c9c;--grid:#333;
 --series-1:#338ced;--series-2:#e76624;--series-3:#00a888;--series-4:#d28e05;--series-5:#e24d8b;--series-6:#0aac23;
 --ok:#0aac23;--ko:#eb6263}}
body{margin:0;font:14px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}
.viz-root{background:var(--surface-1);color:var(--text-primary);padding:28px 36px;max-width:1180px;margin:auto}
h1{font-size:24px;margin:0 0 4px}h2{font-size:18px;margin:36px 0 8px;border-bottom:1px solid var(--grid);padding-bottom:4px}
h3{font-size:15px;margin:20px 0 6px}.sec{color:var(--text-secondary)}
table{border-collapse:collapse;width:100%;margin:8px 0 4px;font-variant-numeric:tabular-nums}
th,td{padding:5px 8px;border-bottom:1px solid var(--grid);text-align:right;white-space:nowrap}
th:first-child,td:first-child,td.g,th.g{text-align:left}th{color:var(--text-secondary);font-weight:600;font-size:12px}
tr.top td{font-weight:650}.badge{display:inline-block;padding:1px 7px;border-radius:9px;font-size:12px;
 background:var(--surface-2);border:1px solid var(--grid)}
.ok::before{content:"✓ ";color:var(--ok)}.ko::before{content:"✗ ";color:var(--ko)}
.cartes{display:flex;gap:14px;flex-wrap:wrap;margin:14px 0}.carte{background:var(--surface-2);border-radius:10px;
 padding:12px 16px;min-width:170px}.carte b{display:block;font-size:22px}.legende{display:flex;gap:16px;
 color:var(--text-secondary);font-size:13px;margin:4px 0;flex-wrap:wrap}.legende i{display:inline-block;width:12px;
 height:12px;border-radius:3px;margin-right:6px;vertical-align:-1px}svg text{fill:var(--text-secondary);font-size:11px}
svg .val{fill:var(--text-primary)}details{margin:6px 0}summary{cursor:pointer;color:var(--text-secondary)}
img{max-width:100%;border-radius:8px}
"""


def f(x, n=2) -> str:
    return "—" if x is None or pd.isna(x) else f"{x:.{n}f}".replace(".", ",")


def tableau(df: pd.DataFrame, gauche: tuple = (), lignes_fortes: set | None = None) -> str:
    tete = "".join(f'<th class="{"g" if c in gauche else ""}">{html.escape(str(c))}</th>' for c in df.columns)
    corps = []
    for i, r in df.iterrows():
        classe = ' class="top"' if lignes_fortes and i in lignes_fortes else ""
        cel = "".join(f'<td class="{"g" if c in gauche else ""}">{v}</td>' for c, v in r.items())
        corps.append(f"<tr{classe}>{cel}</tr>")
    return f"<table><thead><tr>{tete}</tr></thead><tbody>{''.join(corps)}</tbody></table>"


# ---------------------------------------------------------------- graphiques (SVG, infobulles au survol)

def barres(df: pd.DataFrame, objectif: dict) -> str:
    """Barres horizontales groupées : rappel et précision « sèche » en test, par exécution."""
    h_ligne, gauche, largeur = 34, 230, 640
    hauteur = h_ligne * len(df) + 40

    def x(v):
        return gauche + v * largeur

    parts = [(f'<svg viewBox="0 0 {gauche + largeur + 60} {hauteur}" width="100%" role="img" '
              f'aria-label="Rappel et précision sèche en test par exécution">')]
    for t in [0, 0.25, 0.5, 0.75, 1]:
        parts.append(f'<line x1="{x(t)}" x2="{x(t)}" y1="0" y2="{hauteur - 30}" stroke="var(--grid)"/>'
                     f'<text x="{x(t)}" y="{hauteur - 14}" text-anchor="middle">{f(t)}</text>')
    for i, (_, r) in enumerate(df.iterrows()):
        y = i * h_ligne + 6
        parts.append(f'<text x="{gauche - 8}" y="{y + 15}" text-anchor="end" class="val">'
                     f'{html.escape(r.execution)}</text>')
        for k, (col, serie, nom) in enumerate([("rappel_seche_test", 1, "rappel"),
                                               ("precision_seche_test", 2, "précision")]):
            v = r[col]
            w = max(v * largeur, 1)
            parts.append(f'<rect x="{gauche}" y="{y + k * 12}" width="{w:.1f}" height="10" rx="2" '
                         f'fill="var(--series-{serie})"><title>{html.escape(r.execution)} : {nom} sèche (test) '
                         f'= {f(v)}</title></rect>')
    for v, nom in [(objectif["rappel_seche_min"], "objectif rappel"),
                   (objectif["precision_seche_min"], "objectif précision")]:
        parts.append(f'<line x1="{x(v)}" x2="{x(v)}" y1="0" y2="{hauteur - 30}" stroke="var(--text-primary)" '
                     f'stroke-dasharray="4 4" stroke-width="1"><title>{nom} : {f(v)}</title></line>')
    parts.append("</svg>")
    leg = ('<div class="legende"><span><i style="background:var(--series-1)"></i>rappel « sèche » (test)</span>'
           '<span><i style="background:var(--series-2)"></i>précision « sèche » (test)</span>'
           f'<span>- - - objectifs : rappel ≥ {f(objectif["rappel_seche_min"])}, précision ≥ '
           f'{f(objectif["precision_seche_min"])}</span></div>')
    return leg + "".join(parts)


def courbes(series: dict[str, dict[str, float]]) -> str:
    """Rappel « sèche » (test) par date de décision, une courbe par plateforme (meilleure exécution)."""
    larg, haut, g, b = 640, 260, 50, 40

    def x(i):
        return g + i * (larg - g - 130) / (len(DATES) - 1)

    def y(v):
        return 10 + (1 - v) * (haut - b - 10)

    parts = [(f'<svg viewBox="0 0 {larg} {haut}" width="100%" style="max-width:820px" role="img" '
              f'aria-label="Rappel sèche par date de décision">')]
    for t in [0, 0.25, 0.5, 0.75, 1]:
        parts.append(f'<line x1="{g}" x2="{larg - 130}" y1="{y(t)}" y2="{y(t)}" stroke="var(--grid)"/>'
                     f'<text x="{g - 8}" y="{y(t) + 4}" text-anchor="end">{f(t)}</text>')
    for i, d in enumerate(DATES):
        parts.append(f'<text x="{x(i)}" y="{haut - 14}" text-anchor="middle">{NOM_DATE[d]}</text>')
    for k, (nom, valeurs) in enumerate(series.items(), start=1):
        presentes = [d for d in DATES if pd.notna(valeurs.get(d))]
        pts = [(x(DATES.index(d)), y(valeurs[d])) for d in presentes]
        if not pts:
            continue
        chemin = " ".join(f"{a:.1f},{c:.1f}" for a, c in pts)
        parts.append(f'<polyline points="{chemin}" fill="none" stroke="var(--series-{k})" stroke-width="2"/>')
        for (a, c), d in zip(pts, presentes):
            parts.append(f'<circle cx="{a:.1f}" cy="{c:.1f}" r="4.5" fill="var(--series-{k})" '
                         f'stroke="var(--surface-1)" stroke-width="2"><title>{html.escape(nom)} · {NOM_DATE[d]} : '
                         f'rappel {f(valeurs[d])}</title></circle>')
    parts.append("</svg>")
    leg = "".join(f'<span><i style="background:var(--series-{k})"></i>{html.escape(n)}</span>'
                  for k, n in enumerate(series, start=1))
    tab = pd.DataFrame({"plateforme": list(series)} | {NOM_DATE[d]: [f(v.get(d)) for v in series.values()]
                                                       for d in DATES})
    return (f'<div class="legende">{leg}</div>' + "".join(parts)
            + f"<details><summary>Tableau des valeurs</summary>{tableau(tab, gauche=('plateforme',))}</details>")


# ---------------------------------------------------------------- détail par plateforme

def artefact(run_id: str, chemin: str) -> Path | None:
    import mlflow

    try:
        return Path(mlflow.artifacts.download_artifacts(run_id=run_id, artifact_path=chemin))
    except Exception:  # noqa: BLE001
        return None


def lignes_execution(df: pd.DataFrame, colonnes_extra: dict | None = None) -> pd.DataFrame:
    out = pd.DataFrame({"exécution": df.execution})
    for k, v in (colonnes_extra or {}).items():
        out[k] = df[v].fillna("—") if v in df else "—"
    out["rappel val."] = df.rappel_seche_validation.map(f)
    out["précision val."] = df.precision_seche_validation.map(f)
    out["rappel test"] = df.rappel_seche_test.map(f)
    out["précision test"] = df.precision_seche_test.map(f)
    out["F1 test"] = df.f1_macro_test.map(f)
    if "duree_entrainement_s" in df:
        out["durée (s)"] = df.duree_entrainement_s.map(lambda v: f(v, 0))
    return out.reset_index(drop=True)


def section_orange() -> str:
    p = Path("reports/orange/m1_orange.json")
    if not p.exists():
        return "<p class='sec'>Pas de résultats Orange (make orange-m1).</p>"
    o = json.loads(p.read_text())
    a = pd.DataFrame(o["algorithmes"])
    a = a.assign(_ok=a.precision_seche_validation >= 0.5).sort_values(
        ["_ok", "rappel_seche_validation", "f1_macro_validation"], ascending=False).reset_index(drop=True)
    t = pd.DataFrame({"algorithme Orange [équivalent AutoML]": a.algorithme.map(html.escape),
                      "rappel val.": a.rappel_seche_validation.map(f),
                      "précision val.": a.precision_seche_validation.map(f),
                      "rappel test": a.rappel_seche_test.map(f), "précision test": a.precision_seche_test.map(f),
                      "F1 test": a.f1_macro_test.map(f)})
    fort = set(a.index[a.algorithme == o["meilleur"]])
    return (f"<p>Orange {o['version_orange']} · les mêmes familles d'algorithmes que FLAML et H2O · choisi sur la "
            f"validation : <b>{html.escape(o['meilleur'])}</b> (ligne en gras).</p>"
            + tableau(t, gauche=("algorithme Orange [équivalent AutoML]",), lignes_fortes=fort))


def section_flaml(df: pd.DataFrame) -> str:
    morceaux = [tableau(lignes_execution(df, {"budget (s)": "param_budget_s", "meilleur algorithme":
                                              "param_meilleur_algorithme", "F1 CV": "param_f1_macro_cv"}),
                        gauche=("exécution", "meilleur algorithme"))]
    for _, r in df.iterrows():
        chemin = artefact(r.run_id, "details/flaml.log")
        if not chemin:
            continue
        essais = [json.loads(x) for x in chemin.read_text().splitlines() if x.startswith("{")]
        essais = pd.DataFrame([e for e in essais if "learner" in e])
        if essais.empty:
            continue
        par_algo = (essais.groupby("learner").agg(essais=("learner", "size"),
                                                  meilleure_perte=("validation_loss", "min"))
                    .sort_values("meilleure_perte").reset_index())
        t = pd.DataFrame({"algorithme": par_algo.learner, "améliorations": par_algo.essais,
                          "meilleur F1 CV": (1 - par_algo.meilleure_perte).map(f)})
        morceaux.append(f"<details><summary>{html.escape(r.execution)} : {len(essais)} améliorations successives "
                        f"retenues par FLAML, par algorithme</summary>{tableau(t, gauche=('algorithme',))}</details>")
    return "".join(morceaux)


def section_h2o(df: pd.DataFrame) -> str:
    morceaux = [tableau(lignes_execution(df, {"budget (s)": "param_budget_s", "modèles essayés": "param_n_modeles",
                                              "meilleur algorithme": "param_meilleur_algorithme"}),
                        gauche=("exécution", "meilleur algorithme"))]
    for _, r in df.iterrows():
        chemin = artefact(r.run_id, "details/h2o_classement.csv")
        if not chemin:
            continue
        lb = pd.read_csv(chemin).head(10)
        t = pd.DataFrame({"modèle H2O": lb.model_id,
                          "erreur moyenne par classe (CV)": lb.mean_per_class_error.map(lambda v: f(v, 3)),
                          "logloss (CV)": lb.logloss.map(lambda v: f(v, 3))})
        morceaux.append(f"<details><summary>{html.escape(r.execution)} : classement interne H2O (10 premiers sur "
                        f"{r.get('param_n_modeles', '?')})</summary>{tableau(t, gauche=('modèle H2O',))}</details>")
    return "".join(morceaux)


def section_ebm(df: pd.DataFrame) -> str:
    morceaux = [tableau(lignes_execution(df, {"interactions": "param_interactions"}), gauche=("exécution",))]
    for _, r in df.iterrows():
        chemin = artefact(r.run_id, "details/ebm_importances.csv")
        if chemin:
            imp = pd.read_csv(chemin).head(8)
            t = pd.DataFrame({"facteur (ou paire)": imp.terme, "importance": imp.importance.map(lambda v: f(v, 3))})
            morceaux.append(f"<details><summary>{html.escape(r.execution)} : facteurs les plus utilisés</summary>"
                            f"{tableau(t, gauche=('facteur (ou paire)',))}</details>")
    return "".join(morceaux)


def section_m0(m0: pd.DataFrame) -> str:
    p = Path("reports/metrics/m0.json")
    if not p.exists() or m0.empty:
        return "<p class='sec'>M0 pas encore lancé (make m0).</p>"
    climat = pd.DataFrame(json.loads(p.read_text())["climat"])
    t = pd.DataFrame({"station": climat.station, "saisons": climat.saisons, "n": climat.n_observees,
                      "cumul moyen observé (mm)": climat.cumul_moyen_observe.map(lambda v: f(v, 0)),
                      "cumul moyen simulé (mm)": climat.cumul_moyen_simule.map(lambda v: f(v, 0)),
                      "écart-type observé": climat.ecart_type_observe.map(lambda v: f(v, 0)),
                      "écart-type simulé": climat.ecart_type_simule.map(lambda v: f(v, 0)),
                      "jours de pluie obs. / sim.": [f"{f(a, 1)} / {f(b, 1)}" for a, b in
                                                     zip(climat.jours_pluie_observes, climat.jours_pluie_simules)],
                      "dans l'intervalle 90 %": climat.couverture_90.map(lambda v: f"{v:.0%}")})
    img = artefact(m0.iloc[-1].run_id, "saisons_simulees_vs_observees.png")
    image = (f'<img alt="Saisons simulées et observées" src="data:image/png;base64,'
             f'{base64.b64encode(img.read_bytes()).decode()}">' if img else "")
    return ("<p>Chaîne de Markov (pluie oui/non) + loi gamma (quantité), par station et par mois, apprise sur les "
            "saisons ≤ 2015 ; 1 000 saisons simulées.</p>"
            + tableau(lignes_execution(m0), gauche=("exécution",))
            + "<h3>Le climat simulé ressemble-t-il au vrai ?</h3>" + tableau(t, gauche=("station", "saisons"))
            + image)


# ---------------------------------------------------------------- page

def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("mlflow").setLevel(logging.WARNING)
    from mlflow import MlflowClient

    params = yaml.safe_load(Path("params.yaml").read_text())
    conf = params["m1"]
    cycle = conf["entrainement"]["cycle"]
    client = MlflowClient()
    df = executions(client, "m1_saison", cycle)
    m0 = executions(client, "m0_generateur", cycle)
    if df.empty:
        raise SystemExit("Aucune exécution complète de M1 : lancer d'abord make m1")
    tout = cle_selection(pd.concat([df, m0], ignore_index=True)).reset_index(drop=True)
    chemin_reg = Path("reports/metrics/m1_registre.json")
    registre = json.loads(chemin_reg.read_text()) if chemin_reg.exists() else {}
    champ = registre.get("champion", {})
    challenger = registre.get("challenger") or {}
    inscrits = [v["execution"] for v in registre.get("versions", {}).values()]
    obj = conf["objectif"]

    def atteint(a, b):
        return a >= obj["rappel_seche_min"] and b >= obj["precision_seche_min"]

    algo = tout["param_meilleur_algorithme"] if "param_meilleur_algorithme" in tout else pd.Series("—", tout.index)
    synthese = pd.DataFrame({
        "exécution": tout.execution.map(html.escape), "plateforme": tout.tag_outil.map(NOM),
        "algorithme retenu": algo.fillna("—").map(lambda s: html.escape(str(s))),
        "rappel val.": tout.rappel_seche_validation.map(f), "précision val.": tout.precision_seche_validation.map(f),
        "rappel test": tout.rappel_seche_test.map(f), "précision test": tout.precision_seche_test.map(f),
        "F1 test": tout.f1_macro_test.map(f),
        "objectif (test)": ['<span class="ok">atteint</span>' if atteint(a, b) else '<span class="ko">non</span>'
                            for a, b in zip(tout.rappel_seche_test, tout.precision_seche_test)],
        "registre": ["<span class='badge'>@champion</span>" if e == champ.get("execution")
                     else "<span class='badge'>@challenger</span>" if e == challenger.get("execution")
                     else "version" if e in inscrits else "" for e in tout.execution],
    })
    fortes = set(tout.index[tout.execution == champ.get("execution")])

    meilleurs = tout.groupby("tag_outil").head(1)
    series = {}
    for o in PLATEFORMES:
        r = meilleurs[meilleurs.tag_outil == o]
        if not r.empty:
            r = r.iloc[0]
            series[f"{NOM[o]} ({r.execution})"] = {d: r.get(f"rappel_seche_test_{d}") for d in DATES}

    par = {o: df[df.tag_outil == o].sort_values("execution") for o in PLATEFORMES}
    cartes = ""
    ch = tout[tout.execution == champ.get("execution")]
    if not ch.empty:
        c = ch.iloc[0]
        cartes = (f'<div class="cartes"><div class="carte">@champion<b>{html.escape(c.execution)}</b>'
                  f'm1_saison v{champ["version"]}</div><div class="carte">rappel « sèche » (test)'
                  f'<b>{f(c.rappel_seche_test)}</b>objectif ≥ {f(obj["rappel_seche_min"])}</div>'
                  f'<div class="carte">précision « sèche » (test)<b>{f(c.precision_seche_test)}</b>objectif ≥ '
                  f'{f(obj["precision_seche_min"])}</div><div class="carte">exécutions comparées<b>{len(tout)}</b>'
                  f'{len(df)} M1 + M0</div></div>')
    empreinte = str(tout.get("tag_donnees_dvc", pd.Series(["?"])).dropna().iloc[0])[:12]

    page = f"""<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Fellah360 · M1 · comparaison des plateformes</title><style>{CSS}</style></head><body><div class="viz-root">
<h1>M1 · la saison sera-t-elle sèche ? Comparaison des plateformes</h1>
<p class="sec">Cycle {cycle} · généré le {datetime.now():%d/%m/%Y %H:%M} · données DVC {html.escape(empreinte)} ·
entraînement saisons ≤ 2015 (350 lignes), validation 2016-2019 (40), test 2020-2023 (40) · stations Agadir et
Y.B. Tachfine · 5 dates de décision par saison.</p>
{cartes}
<p>Choix du meilleur : sur la <b>validation</b> (précision « sèche » ≥ 0,50, puis rappel « sèche », puis F1).
Le <b>test</b> sert seulement à rendre compte. Petits échantillons : 15 lignes sèches en validation (3 saisons),
25 en test (5 saisons) ; une saison de plus ou de moins change le rappel de 0,20 en validation.</p>

<h2>1 · Toutes les exécutions</h2>
{tableau(synthese, gauche=("exécution", "plateforme", "algorithme retenu", "objectif (test)", "registre"),
         lignes_fortes=fortes)}

<h2>2 · Rappel et précision « sèche » en test</h2>
{barres(tout, obj)}

<h2>3 · Rappel « sèche » selon la date de décision</h2>
<p class="sec">Meilleure exécution de chaque plateforme (choisie sur la validation), scores en test.
Plus la date est tardive, plus une part de la saison est déjà connue.</p>
{courbes(series)}

<h2>4 · Références</h2>{tableau(lignes_execution(par["reference"]), gauche=("exécution",))}
<h2>5 · Orange : les algorithmes de FLAML et H2O</h2>{section_orange()}
<h2>6 · FLAML</h2>{section_flaml(par["flaml"])}
<h2>7 · H2O AutoML</h2>{section_h2o(par["h2o"])}
<h2>8 · EBM (modèle explicable)</h2>{section_ebm(par["ebm"])}
<h2>9 · M0 · générateur de pluie</h2>{section_m0(m0)}

<h2>10 · Registre MLflow</h2>
<pre>{html.escape(json.dumps(registre, indent=2, ensure_ascii=False))}</pre>
<p class="sec">Détails et artefacts de chaque exécution : MLflow, http://localhost:5000 (expériences m1_saison et
m0_generateur ; modèles inscrits m1_saison et m0_generateur).</p>
</div></body></html>"""
    SORTIE.write_text(page, encoding="utf-8")
    log.info("rapport écrit : %s", SORTIE.resolve())


if __name__ == "__main__":
    main()

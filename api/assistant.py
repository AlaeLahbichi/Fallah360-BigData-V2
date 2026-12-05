"""Assistant Fellah360 : un LLM (OpenRouter) qui dialogue avec l'utilisateur et interroge NOS modèles M1 à M4.

Règle d'or : le LLM ne produit aucun chiffre. Il comprend la question, choisit l'outil (= un point d'accès de l'API)
et rédige la réponse à partir du résultat du modèle. Les paramètres sont contrôlés ici, pas par le LLM :
  - une valeur manquante ou inconnue (station, culture, date…) → l'API renvoie une « demande » avec les choix
    possibles, que le web et le mobile affichent en boutons ;
  - une valeur valide → le même code que les points d'accès /predict/… (mêmes schémas, mêmes erreurs 422).

Deux façons de parler à l'assistant (POST /assistant) :
  - texte libre (messages) : le LLM extrait les paramètres et appelle un ou plusieurs outils ;
  - action guidée (action = {outil, parametres}) : l'utilisateur a choisi une question et ses paramètres, l'outil
    est appelé directement ; le LLM ne fait que rédiger l'explication.
Sans LLM (clé absente, quota du modèle gratuit atteint, réseau), les actions guidées marchent encore : la réponse
est alors un résumé écrit par le code (source « modele »).

Réglages (.env) : API_KEY_OPENROUTER ; ASSISTANT_MODELES (liste séparée par des virgules, essayée dans l'ordre :
le modèle gratuit principal est souvent saturé, le suivant prend le relais) ; ASSISTANT_DELAI_S.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field, ValidationError

from api import schemas as s
from api import service
from api.securite import tous_les_roles

log = logging.getLogger("api.assistant")
URL_OPENROUTER = "https://openrouter.ai/api/v1/chat/completions"
MODELES_DEFAUT = "google/gemma-4-31b-it:free,google/gemma-4-26b-a4b-it:free,nvidia/nemotron-3.5-super-vl:free"
Langue = Literal["fr", "ar"]


def modeles_llm() -> list[str]:
    return [m.strip() for m in (os.getenv("ASSISTANT_MODELES") or MODELES_DEFAUT).split(",") if m.strip()]


# --- noms lisibles (mêmes que web/src/lib/lieux.ts et mobile/lib/lieux.dart) -------------------------------------
LIEUX = {
    "agadir": ("Agadir", "أكادير"),
    "ait_melloul": ("Aït Melloul", "أيت ملول"),
    "talaint": ("Talaint", "تالعينت"),
    "ybt": ("Youssef Ben Tachfine", "يوسف بن تاشفين"),
    "yacoub_el_mansour": ("Yacoub El Mansour", "يعقوب المنصور"),
    "lalla_takerkoust": ("Lalla Takerkoust", "للا تكركوست"),
    "sidi_m_ben_slimane": ("Sidi M. Ben Slimane", "سيدي محمد بن سليمان"),
    "abou_el_abbass_sebti": ("Abou El Abbass Sebti", "أبو العباس السبتي"),
    "moulay_abderrahmane": ("Moulay Abderrahmane", "مولاي عبد الرحمن"),
}
MOIS_NOMS = {1: ("janvier", "يناير"), 2: ("février", "فبراير"), 3: ("mars", "مارس"), 4: ("avril", "أبريل"),
             5: ("mai", "ماي"), 6: ("juin", "يونيو"), 7: ("juillet", "يوليوز"), 8: ("août", "غشت"),
             9: ("septembre", "شتنبر"), 10: ("octobre", "أكتوبر"), 11: ("novembre", "نونبر"), 12: ("décembre", "دجنبر")}
ORDRE_MOIS = [9, 10, 11, 12, 1, 2, 3, 4, 5, 6, 7, 8]          # saison 2026-2027
CLASSES = {"seche": ("sèche", "جافة"), "normale": ("normale", "عادية"), "humide": ("humide", "رطبة"),
           "observe": ("observée", "ملاحظة")}


def tr(langue: Langue, fr: str, ar: str) -> str:
    return ar if langue == "ar" else fr


def nom_lieu(cle: str, langue: Langue = "fr") -> str:
    n = LIEUX.get(cle)
    return (n[1] if langue == "ar" else n[0]) if n else cle


def nom_mois(m: int, langue: Langue = "fr") -> str:
    annee = 2026 if m >= 9 else 2027
    n = MOIS_NOMS[m]
    return f"{n[1] if langue == 'ar' else n[0].capitalize()} {annee}"


def nom_date_decision(d: str, langue: Langue = "fr") -> str:
    mois = int(d[:2])
    return tr(langue, f"1er {MOIS_NOMS[mois][0]}", f"فاتح {MOIS_NOMS[mois][1]}")


def simplifier(texte: Any) -> str:
    """« Aït-Melloul » → « ait melloul » : sans accents, sans casse, sans ponctuation."""
    t = unicodedata.normalize("NFKD", str(texte)).encode("ascii", "ignore").decode().lower()
    return " ".join("".join(c if c.isalnum() else " " for c in t).split())


# --- les champs que l'assistant sait demander ------------------------------------------------------------------
@dataclass(frozen=True)
class Champ:
    genre: str                       # station_pluie, station_debit, barrage, date_decision, mois, produit, annee, date
    question: tuple[str, str]        # (fr, ar)
    description_llm: str


CHAMPS = {
    "station_pluie": Champ("station_pluie", ("Pour quelle station ?", "لأي محطة؟"),
                           "Station de pluie : agadir (Agadir), ait_melloul (Aït Melloul), talaint (Talaint), "
                           "ybt (barrage Youssef Ben Tachfine)."),
    "station_debit": Champ("station_debit", ("Pour quel oued (station de débit) ?", "لأي واد (محطة الصبيب)؟"),
                           "Station de débit : ait_melloul (oued Souss) ou talaint (oued Massa)."),
    "barrage": Champ("barrage", ("Quel barrage ?", "أي سد؟"),
                     "Barrage du Tensift : yacoub_el_mansour, lalla_takerkoust, sidi_m_ben_slimane, "
                     "abou_el_abbass_sebti, moulay_abderrahmane."),
    "date_decision": Champ("date_decision", ("À quelle date voulez-vous décider ?", "في أي تاريخ تريد أن تقرر؟"),
                           "Date de décision (mois-jour) : 11-01, 12-01, 01-01, 02-01 ou 03-01."),
    "mois": Champ("mois", ("Pour la fin de quel mois ?", "لنهاية أي شهر؟"),
                  "Mois de la saison 2026-2027 (1 à 12 ; 9 = septembre 2026, 3 = mars 2027)."),
    "produit": Champ("produit", ("Quelle culture ?", "أي زراعة؟"),
                     "Culture, en français, comme dans les statistiques agricoles (ex. « Blé tendre », "
                     "« Orge », « Tomate », « Olivier »)."),
    "annee_saison": Champ("annee", ("Quelle saison (année de début) ?", "أي موسم (سنة البداية)؟"),
                          "Année de début de la saison passée (septembre), par ex. 2015."),
    "annee_rendement": Champ("annee", ("Quelle campagne agricole ?", "أي موسم فلاحي؟"),
                             "Année de début de la campagne agricole, de 2010 à 2021."),
    "date_debit": Champ("date", ("Quel jour (J) ? Le modèle prévoit le débit du lendemain.",
                                 "أي يوم؟ النموذج يتوقع صبيب اليوم الموالي."),
                        "Jour J au format AAAA-MM-JJ (historique de 1981 à août 2024)."),
    "date_barrage": Champ("date", ("Quel jour (J) ? Le modèle prévoit la réserve 7 jours plus tard.",
                                   "أي يوم؟ النموذج يتوقع المخزون بعد 7 أيام."),
                          "Jour J au format AAAA-MM-JJ (réserves réelles publiées depuis août 2026)."),
}


@dataclass(frozen=True)
class Outil:
    nom: str
    modele: str                                   # « M1 » … ; « M1 · M2 · M4 » pour les alertes
    icone: str                                    # nom neutre, traduit en icône par le web et le mobile
    titre: tuple[str, str]                        # question proposée à l'utilisateur (fr, ar)
    description_llm: str
    champs: tuple[tuple[str, str], ...] = ()      # (paramètre de l'API, clé de CHAMPS)
    demande: type[BaseModel] | None = None
    suite: tuple[str, ...] = field(default=())    # questions proposées après la réponse


OUTILS: dict[str, Outil] = {o.nom: o for o in [
    Outil("saison_en_cours", "M1", "pluie",
          ("La saison 2026-2027 sera-t-elle sèche ?", "هل سيكون موسم 2026-2027 جافا؟"),
          "Prévision M1 de la saison de pluie EN COURS (2026-2027) : probabilités sèche / normale / humide pour "
          "une station, à une date de décision.",
          (("station", "station_pluie"), ("date_decision", "date_decision")), s.DemandeSaisonEnCours,
          ("rendement_en_cours", "barrage_en_cours")),
    Outil("crue", "M2", "crue",
          ("Y a-t-il un risque de crue le lendemain ?", "هل هناك خطر فيضان في اليوم الموالي؟"),
          "Prévision M2 du débit de l'oued à J+1 et du risque de crue (débit ≥ 10 m³/s), pour un jour J de "
          "l'historique (1981 à août 2024).",
          (("station", "station_debit"), ("date", "date_debit")), s.DemandeDebit, ("alertes", "saison_en_cours")),
    Outil("barrage_en_cours", "M4", "barrage",
          ("Quelle réserve pour un barrage en fin de mois ?", "ما هو مخزون السد في نهاية الشهر؟"),
          "Prévision M4 de la réserve d'un barrage du Tensift à la fin d'un mois de la saison 2026-2027, selon "
          "trois scénarios de pluie (sèche, normale, humide).",
          (("barrage", "barrage"), ("mois", "mois")), s.DemandeBarrageEnCours, ("saison_en_cours", "alertes")),
    Outil("rendement_en_cours", "M3", "culture",
          ("Quel rendement attendre pour ma culture ?", "ما هو المردود المنتظر لزراعتي؟"),
          "Prévision M3 du rendement d'une culture pour la saison EN COURS (écart en % au rendement moyen), selon "
          "trois scénarios de pluie.",
          (("produit", "produit"),), s.DemandeRendementEnCours, ("saison_en_cours", "rendement_passe")),
    Outil("alertes", "M1 · M2 · M4", "alerte",
          ("Quelles sont les alertes en cours ?", "ما هي التنبيهات الحالية؟"),
          "Alertes actuelles : sécheresse (M1), crue (M2), réserve basse (M4), porte de qualité des modèles.",
          (), None, ("saison_en_cours", "barrage_en_cours")),
    Outil("saison_passee", "M1", "historique",
          ("Que prévoyait le modèle pour une saison passée ?", "ماذا توقع النموذج لموسم سابق؟"),
          "Prévision M1 pour une saison PASSÉE (avec la classe réellement observée) : station, année, date de "
          "décision.",
          (("station", "station_pluie"), ("saison", "annee_saison"), ("date_decision", "date_decision")),
          s.DemandeSaison, ("saison_en_cours",)),
    Outil("rendement_passe", "M3", "historique",
          ("Comment a été le rendement d'une campagne passée ?", "كيف كان المردود في موسم سابق؟"),
          "Prévision M3 pour une campagne agricole PASSÉE (2010-2021), avec l'écart réellement observé.",
          (("produit", "produit"), ("saison", "annee_rendement")), s.DemandeRendement, ("rendement_en_cours",)),
    Outil("barrage_j7", "M4", "barrage",
          ("Quelle réserve dans 7 jours ?", "ما هو المخزون بعد 7 أيام؟"),
          "Prévision M4 de la réserve d'un barrage à J+7 à partir d'un jour J où la réserve réelle est publiée "
          "(depuis août 2026).",
          (("barrage", "barrage"), ("date", "date_barrage")), s.DemandeBarrage, ("barrage_en_cours",)),
]}


# --- schémas de l'assistant ------------------------------------------------------------------------------------
class Message(BaseModel):
    role: Literal["user", "assistant"]
    contenu: str = Field(min_length=1, max_length=4000)


class Action(s.Demande):
    outil: str = Field(examples=["saison_en_cours"])
    parametres: dict[str, Any] = Field(default_factory=dict, examples=[{"station": "agadir"}])


class DemandeAssistant(s.Demande):
    messages: list[Message] = Field(default_factory=list, max_length=40,
                                    description="Conversation (le dernier message est la question).")
    action: Action | None = Field(None, description="Question guidée : outil et paramètres déjà choisis.")
    langue: Langue = "fr"


class Option(BaseModel):
    valeur: str | int
    libelle: str


class DemandeInfo(BaseModel):
    """Ce qui manque pour lancer le modèle : le client affiche les choix et renvoie l'action complétée."""
    outil: str
    parametres: dict[str, Any] = Field(description="Paramètres déjà connus.")
    champ: str = Field(description="Paramètre à fournir.")
    genre: str
    question: str
    options: list[Option] = Field(default_factory=list)
    minimum: str | None = None
    maximum: str | None = None


class Segment(BaseModel):
    ton: str
    part: float
    libelle: str


class Ligne(BaseModel):
    libelle: str
    valeur: str
    detail: str | None = None
    ton: str = "neutre"           # seche, normale, humide, eau, ok, attention, alerte, info, neutre
    part: float | None = Field(None, description="Barre de 0 à 1.")
    segments: list[Segment] | None = None


class Fiche(BaseModel):
    """Résultat d'un modèle mis en forme pour une petite carte (même rendu sur le web et le mobile)."""
    outil: str
    modele: str
    version: str | None = None
    titre: str
    sous_titre: str | None = None
    lignes: list[Ligne]
    note: str | None = None
    lien: str | None = Field(None, description="Page de la plateforme qui détaille ce résultat.")


class Suggestion(BaseModel):
    outil: str
    libelle: str
    parametres: dict[str, Any] = Field(default_factory=dict)


class ReponseAssistant(BaseModel):
    texte: str
    source: Literal["llm", "modele"] = Field(description="« llm » : rédigé par le LLM ; « modele » : résumé "
                                                         "écrit par le code (LLM indisponible).")
    llm: str | None = None
    fiches: list[Fiche] = Field(default_factory=list)
    demande: DemandeInfo | None = None
    suggestions: list[Suggestion] = Field(default_factory=list)
    duree_ms: float


class Question(BaseModel):
    outil: str
    modele: str
    icone: str
    titre: str
    champs: list[str]


class EtatAssistant(BaseModel):
    llm: list[str]
    cle_configuree: bool
    questions: list[Question]


# --- choix possibles d'un champ ---------------------------------------------------------------------------------
def _periode(periodes: dict, cle: Any) -> dict:
    return periodes.get(cle) or {"debut": min(v["debut"] for v in periodes.values()),
                                 "fin": max(v["fin"] for v in periodes.values())}


def options(cle_champ: str, catalogue: dict, langue: Langue, params: dict) -> tuple[list[Option], str | None,
                                                                                     str | None]:
    if cle_champ == "station_pluie":
        return [Option(valeur=k, libelle=nom_lieu(k, langue)) for k in catalogue["saison"]["stations"]], None, None
    if cle_champ == "station_debit":
        return [Option(valeur=k, libelle=nom_lieu(k, langue)) for k in catalogue["debit"]["stations"]], None, None
    if cle_champ == "barrage":
        return [Option(valeur=k, libelle=nom_lieu(k, langue)) for k in catalogue["barrages"]["barrages"]], None, None
    if cle_champ == "date_decision":
        return [Option(valeur=d, libelle=nom_date_decision(d, langue))
                for d in catalogue["saison"]["dates_decision"]], None, None
    if cle_champ == "mois":
        return [Option(valeur=m, libelle=nom_mois(m, langue)) for m in ORDRE_MOIS], None, None
    if cle_champ == "produit":
        produits = params.pop("_candidats", None) or catalogue["rendement"]["produits"]
        return [Option(valeur=p, libelle=p) for p in produits], None, None
    if cle_champ == "annee_rendement":
        r = catalogue["rendement"]["saisons"]
        return ([Option(valeur=a, libelle=f"{a}-{a + 1}") for a in range(r["fin"], r["debut"] - 1, -1)],
                str(r["debut"]), str(r["fin"]))
    if cle_champ == "annee_saison":
        p = _periode(catalogue["saison"]["stations"], params.get("station"))
        debut, fin = int(p["debut"]), int(p["fin"])
        return ([Option(valeur=a, libelle=f"{a}-{a + 1}") for a in range(fin, max(debut, fin - 7) - 1, -1)],
                str(debut), str(fin))
    if cle_champ == "date_debit":
        p = _periode(catalogue["debit"]["stations"], params.get("station"))
        exemples = [("2014-11-28", tr(langue, "28 nov. 2014 · grande crue", "28 نونبر 2014 · فيضان كبير")),
                    ("2010-01-15", tr(langue, "15 janv. 2010", "15 يناير 2010")),
                    (p["fin"], tr(langue, "Dernier jour connu", "آخر يوم معروف"))]
        return ([Option(valeur=d, libelle=lib) for d, lib in exemples if p["debut"] <= d <= p["fin"]],
                p["debut"], p["fin"])
    if cle_champ == "date_barrage":
        p = _periode(catalogue["barrages"]["barrages"], params.get("barrage"))
        return ([Option(valeur=p["fin"], libelle=tr(langue, "Dernière réserve publiée", "آخر مخزون منشور"))],
                p["debut"], p["fin"])
    return [], None, None


def _choisir(valeur: Any, permis: list[str]) -> str | None:
    """Une clé de l'API à partir d'une clé ou d'un nom lisible (« Youssef Ben Tachfine » → ybt)."""
    v = simplifier(valeur)
    if not v:
        return None
    for k in permis:
        if v in (simplifier(k), simplifier(nom_lieu(k))) or v.replace(" ", "_") == k:
            return k
    proches = [k for k in permis if v in simplifier(nom_lieu(k)) or v in simplifier(k)]
    return proches[0] if len(proches) == 1 else None


def normaliser(cle_champ: str, valeur: Any, catalogue: dict, params: dict) -> Any:
    """La valeur propre, ou None si elle manque ou n'est pas reconnue (l'assistant la demandera)."""
    if valeur is None or (isinstance(valeur, str) and not valeur.strip()):
        return None
    try:
        if cle_champ == "station_pluie":
            return _choisir(valeur, list(catalogue["saison"]["stations"]))
        if cle_champ == "station_debit":
            return _choisir(valeur, list(catalogue["debit"]["stations"]))
        if cle_champ == "barrage":
            return _choisir(valeur, list(catalogue["barrages"]["barrages"]))
        if cle_champ == "date_decision":
            v = str(valeur).strip()
            if v in catalogue["saison"]["dates_decision"]:
                return v
            for d in catalogue["saison"]["dates_decision"]:            # « 12 », « décembre », « 2026-12-01 »
                mois = int(d[:2])
                if simplifier(v) in (str(mois), simplifier(MOIS_NOMS[mois][0])) or v.endswith(f"-{d}"):
                    return d
            return None
        if cle_champ == "mois":
            v = simplifier(valeur)
            for m, (fr, _) in MOIS_NOMS.items():
                if v in (str(m), simplifier(fr)) or v.startswith(simplifier(fr)):
                    return m
            return None
        if cle_champ == "produit":
            produits = catalogue["rendement"]["produits"]
            v = simplifier(valeur)
            exacts = [p for p in produits if simplifier(p) == v]
            if exacts:
                return exacts[0]
            mots = v.split()                                 # mots entiers : « ble » ≠ « table »
            debut_mot = lambda m, p: any(w.startswith(m) for w in simplifier(p).split())
            proches = [p for p in produits if all(debut_mot(m, p) for m in mots)] or \
                [p for p in produits if any(len(m) > 2 and debut_mot(m, p) for m in mots)]
            if len(proches) == 1:
                return proches[0]
            if proches:
                params["_candidats"] = proches[:24]
            return None
        if cle_champ in ("annee_saison", "annee_rendement"):
            return int(str(valeur).strip()[:4])
        if cle_champ in ("date_debit", "date_barrage"):
            return dt.date.fromisoformat(str(valeur).strip()[:10]).isoformat()
    except (ValueError, TypeError):
        return None
    return None


# --- mise en forme des résultats -------------------------------------------------------------------------------
def _pct(p: float) -> str:
    return f"{p * 100:.0f} %"


def _n(x: float, d: int = 1) -> str:
    return f"{x:,.{d}f}".replace(",", " ").replace(".", ",")


def _signe(x: float) -> str:
    return f"{x:+.0f}".replace("-", "−")


def _segments(p: dict, langue: Langue) -> list[Segment]:
    return [Segment(ton=c, part=float(p[c]), libelle=tr(langue, *CLASSES[c])) for c in ("seche", "normale", "humide")]


def _scenario(sc: str, langue: Langue) -> str:
    if sc == "observe":
        return tr(langue, "Pluie observée", "الأمطار الملاحظة")
    return tr(langue, f"Année {CLASSES[sc][0]}", f"سنة {CLASSES[sc][1]}")


def fiche(outil: str, r: Any, langue: Langue) -> Fiche:
    o = OUTILS[outil]
    m = r.get("modele", {}) if isinstance(r, dict) else {}
    base = {"outil": outil, "modele": o.modele, "version": f"{m.get('outil', '')} v{m.get('version')}" if m else None}
    T = lambda fr, ar: tr(langue, fr, ar)

    if outil == "saison_en_cours":
        lignes = [Ligne(libelle=_scenario(sc["scenario"], langue),
                        valeur=tr(langue, *CLASSES[sc["classe_prevue"]]).capitalize(),
                        detail=T(f"p(sèche) {_pct(sc['probabilites']['seche'])}",
                                 f"احتمال الجفاف {_pct(sc['probabilites']['seche'])}"),
                        ton=sc["classe_prevue"], segments=_segments(sc["probabilites"], langue))
                  for sc in r["scenarios"]]
        c = r["climat"]
        note = None
        if c.get("pluie_observee_mm") is not None and c.get("pluie_normale_a_date_mm") is not None:
            note = T(f"Pluie depuis le 1er septembre : {_n(c['pluie_observee_mm'])} mm "
                     f"(normale à date : {_n(c['pluie_normale_a_date_mm'])} mm).",
                     f"الأمطار منذ فاتح شتنبر: {_n(c['pluie_observee_mm'])} ملم "
                     f"(المعدل: {_n(c['pluie_normale_a_date_mm'])} ملم).")
        return Fiche(**base, titre=T(f"Saison 2026-2027 · {nom_lieu(r['station'])}",
                                     f"موسم 2026-2027 · {nom_lieu(r['station'], 'ar')}"),
                     sous_titre=T(f"Décision au {nom_date_decision(r['date_decision'])}",
                                  f"القرار في {nom_date_decision(r['date_decision'], 'ar')}"),
                     lignes=lignes, note=note, lien="/saison")

    if outil == "saison_passee":
        lignes = [Ligne(libelle=T("Prévu", "المتوقع"), valeur=tr(langue, *CLASSES[r["classe_prevue"]]).capitalize(),
                        ton=r["classe_prevue"], segments=_segments(r["probabilites"], langue))]
        if r.get("classe_observee"):
            ok = r["classe_observee"] == r["classe_prevue"]
            obs = CLASSES.get(r["classe_observee"], (r["classe_observee"], r["classe_observee"]))
            lignes.append(Ligne(libelle=T("Observé", "الملاحظ"), valeur=tr(langue, *obs).capitalize(),
                                detail=T("prévision juste" if ok else "prévision fausse",
                                         "توقع صحيح" if ok else "توقع خاطئ"),
                                ton="ok" if ok else "alerte"))
        return Fiche(**base, titre=T(f"Saison {r['saison']}-{r['saison'] + 1} · {nom_lieu(r['station'])}",
                                     f"موسم {r['saison']}-{r['saison'] + 1} · {nom_lieu(r['station'], 'ar')}"),
                     sous_titre=T(f"Décision au {nom_date_decision(r['date_decision'])}",
                                  f"القرار في {nom_date_decision(r['date_decision'], 'ar')}"),
                     lignes=lignes, lien="/saison")

    if outil == "crue":
        q = r["debit_m3s"]
        crue = r["crue_prevue"] == "oui"
        lignes = [Ligne(libelle=T("Risque de crue", "خطر الفيضان"), valeur=_pct(r["probabilite_crue"]),
                        detail=T("crue prévue" if crue else "pas de crue prévue",
                                 "فيضان متوقع" if crue else "لا فيضان متوقع"),
                        ton="alerte" if crue else "ok", part=float(r["probabilite_crue"])),
                  Ligne(libelle=T("Débit prévu", "الصبيب المتوقع"), valeur=f"{_n(q['q50'])} m³/s",
                        detail=T(f"entre {_n(q['q10'])} et {_n(q['q90'])}", f"بين {_n(q['q10'])} و {_n(q['q90'])}"),
                        ton="eau")]
        if r.get("observe"):
            lignes.append(Ligne(libelle=T("Débit observé", "الصبيب الملاحظ"),
                                valeur=f"{_n(r['observe']['debit_m3s'])} m³/s",
                                detail=T(f"crue : {r['observe']['crue']}", f"فيضان: {r['observe']['crue']}")))
        return Fiche(**base, titre=T(f"Oued à {nom_lieu(r['station'])}", f"الواد في {nom_lieu(r['station'], 'ar')}"),
                     sous_titre=T(f"Débit du {r['date_prevue']}", f"صبيب يوم {r['date_prevue']}"),
                     lignes=lignes, note=T("Crue = débit ≥ 10 m³/s.", "الفيضان = صبيب ≥ 10 م³/ث."), lien="/eau")

    if outil == "barrage_en_cours":
        lignes = [Ligne(libelle=_scenario(sc["scenario"], langue), valeur=f"{_n(sc['reserve_mm3'])} Mm³",
                        detail=T(f"{_n(sc['taux_remplissage_pct'], 0)} % rempli",
                                 f"{_n(sc['taux_remplissage_pct'], 0)}٪ ممتلئ"),
                        ton="attention" if sc["taux_remplissage_pct"] < 20 else
                        (sc["scenario"] if sc["scenario"] in ("seche", "normale", "humide") else "eau"),
                        part=min(sc["taux_remplissage_pct"] / 100, 1))
                  for sc in r["scenarios"]]
        d = r["derniere_reserve"]
        return Fiche(**base, titre=T(f"Barrage {nom_lieu(r['barrage'])}", f"سد {nom_lieu(r['barrage'], 'ar')}"),
                     sous_titre=T(f"Réserve au {r['date_cible']} · capacité {_n(r['capacite_mm3'])} Mm³",
                                  f"المخزون في {r['date_cible']} · السعة {_n(r['capacite_mm3'])} م.م³"),
                     lignes=lignes, lien="/eau",
                     note=T(f"Dernière réserve réelle : {_n(d['reserve_mm3'])} Mm³ le {d['date']}.",
                            f"آخر مخزون حقيقي: {_n(d['reserve_mm3'])} م.م³ يوم {d['date']}."))

    if outil == "barrage_j7":
        f = r["fourchette_mm3"]
        lignes = [Ligne(libelle=T("Réserve au jour J", "المخزون في اليوم"), valeur=f"{_n(r['reserve_j_mm3'])} Mm³",
                        part=min(r["reserve_j_mm3"] / r["capacite_mm3"], 1)),
                  Ligne(libelle=T("Réserve à J+7", "المخزون بعد 7 أيام"), valeur=f"{_n(r['reserve_j7_mm3'])} Mm³",
                        detail=T(f"entre {_n(f['bas'])} et {_n(f['haut'])} · {_n(r['taux_remplissage_j7_pct'], 0)} %",
                                 f"بين {_n(f['bas'])} و {_n(f['haut'])} · {_n(r['taux_remplissage_j7_pct'], 0)}٪"),
                        ton="attention" if r["taux_remplissage_j7_pct"] < 20 else "eau",
                        part=min(r["taux_remplissage_j7_pct"] / 100, 1))]
        if r.get("reserve_j7_observee_mm3") is not None:
            lignes.append(Ligne(libelle=T("Observé à J+7", "الملاحظ بعد 7 أيام"),
                                valeur=f"{_n(r['reserve_j7_observee_mm3'])} Mm³"))
        return Fiche(**base, titre=T(f"Barrage {nom_lieu(r['barrage'])}", f"سد {nom_lieu(r['barrage'], 'ar')}"),
                     sous_titre=T(f"Du {r['date']} au {r['date_prevue']}", f"من {r['date']} إلى {r['date_prevue']}"),
                     lignes=lignes, lien="/eau")

    if outil == "rendement_en_cours":
        lignes = []
        for sc in r["scenarios"]:
            f = sc["fourchette_pct"]
            t_ha = f" · {_n(sc['rendement_t_ha'], 2)} t/ha" if sc.get("rendement_t_ha") is not None else ""
            lignes.append(Ligne(libelle=_scenario(sc["scenario"], langue),
                                valeur=f"{_signe(sc['ecart_rendement_pct'])} %",
                                detail=T(f"entre {_signe(f['bas'])} et {_signe(f['haut'])} %{t_ha}",
                                         f"بين {_signe(f['bas'])} و {_signe(f['haut'])}٪{t_ha}"),
                                ton=sc["scenario"]))
        moy = r.get("rendement_moyen_t_ha")
        return Fiche(**base, titre=T(f"{r['produit']} · saison 2026-2027", f"{r['produit']} · موسم 2026-2027"),
                     sous_titre=T(f"Écart au rendement moyen{f' ({_n(moy, 2)} t/ha)' if moy else ''}",
                                  f"الفرق عن المردود المتوسط{f' ({_n(moy, 2)} ط/هـ)' if moy else ''}"),
                     lignes=lignes, lien="/rendement")

    if outil == "rendement_passe":
        f, e = r["fourchette_pct"], r["ecart_rendement_pct"]
        lignes = [Ligne(libelle=T("Prévu", "المتوقع"), valeur=f"{_signe(e)} %",
                        detail=T(f"entre {_signe(f['bas'])} et {_signe(f['haut'])} %",
                                 f"بين {_signe(f['bas'])} و {_signe(f['haut'])}٪"),
                        ton="seche" if e < -10 else "normale" if e < 10 else "humide")]
        if r.get("observe"):
            ob = r["observe"]
            lignes.append(Ligne(libelle=T("Observé", "الملاحظ"), valeur=f"{_signe(ob['ecart_rendement_pct'])} %",
                                detail=f"{_n(ob['rendement_t_ha'], 2)} t/ha" if ob.get("rendement_t_ha") else None))
        return Fiche(**base, titre=f"{r['produit']} · {r['saison']}-{r['saison'] + 1}",
                     sous_titre=T("Écart au rendement moyen", "الفرق عن المردود المتوسط"), lignes=lignes,
                     lien="/rendement")

    if outil == "alertes":
        types = {"secheresse": T("Sécheresse", "جفاف"), "crue": T("Crue", "فيضان"),
                 "reserve_basse": T("Réserve basse", "مخزون منخفض")}
        lignes = [Ligne(libelle=types.get(a["type"], a["type"]), valeur=a["message"], detail=a.get("date"),
                        ton=a["niveau"]) for a in r if a["niveau"] != "info"]
        if not lignes:
            lignes = [Ligne(libelle=T("État", "الحالة"), valeur=T("Aucune alerte active", "لا توجد تنبيهات"),
                            ton="ok")]
        portes = sum(a["type"] == "porte_qualite" for a in r)
        return Fiche(outil=outil, modele=o.modele, titre=T("Alertes en cours", "التنبيهات الحالية"),
                     lignes=lignes, lien="/alertes",
                     note=T(f"{portes} modèle(s) servi(s) sans passer la porte de qualité.",
                            f"{portes} نموذج(ة) بدون اجتياز بوابة الجودة.") if portes else None)
    raise KeyError(outil)


def resume(f: Fiche, langue: Langue) -> str:
    """Réponse écrite par le code quand le LLM est indisponible : les lignes de la fiche, en phrases."""
    lignes = "\n".join(f"• {li.libelle} : **{li.valeur}**" + (f" ({li.detail})" if li.detail else "")
                       for li in f.lignes)
    entete = f"**{f.titre}**" + (f" — {f.sous_titre}" if f.sous_titre else "")
    version = f" ({f.version})" if f.version else ""
    pied = tr(langue, f"Source : modèle {f.modele}{version}.", f"المصدر: النموذج {f.modele}{version}.")
    return "\n".join(x for x in (entete, lignes, f.note, pied) if x)


def pour_llm(r: Any) -> str:
    """Résultat compact pour le LLM : sans les trajectoires (longues), 6 000 caractères au plus. Les probabilités
    arrivent déjà en pourcentage arrondi (0.3349 → "33 %") : le LLM les recopie, il n'a rien à calculer."""
    def pct(v):
        return f"{round(100 * v)} %" if isinstance(v, (int, float)) and not isinstance(v, bool) else v

    def couper(x):
        if isinstance(x, dict):
            return {k: ({c: pct(p) for c, p in v.items()} if k == "probabilites" and isinstance(v, dict)
                        else pct(v) if k == "probabilite_crue" else couper(v))
                    for k, v in x.items() if k not in ("trajectoire", "etalonnage")}
        if isinstance(x, list):
            return [couper(v) for v in x[:12]]
        return x
    return json.dumps(couper(jsonable_encoder(r)), ensure_ascii=False)[:6000]


# --- le LLM ----------------------------------------------------------------------------------------------------
class LLMIndisponible(Exception):
    pass


def appeler_llm(messages: list[dict], outils: list[dict] | None = None) -> tuple[dict, str]:
    """(message, modèle qui a répondu). Essaie les modèles dans l'ordre : un modèle saturé (429) ou en panne passe
    la main au suivant."""
    cle = os.getenv("API_KEY_OPENROUTER", "").strip()
    if not cle:
        raise LLMIndisponible("clé OpenRouter absente (API_KEY_OPENROUTER)")
    delai = float(os.getenv("ASSISTANT_DELAI_S", "45"))
    erreurs = []
    for modele in modeles_llm():
        corps: dict[str, Any] = {"model": modele, "messages": messages, "temperature": 0.2, "max_tokens": 2000}
        if outils:
            corps["tools"] = outils
        try:
            r = httpx.post(URL_OPENROUTER, json=corps, timeout=delai,
                           headers={"Authorization": f"Bearer {cle}", "X-Title": "Fellah360 HydroTwin"})
        except httpx.HTTPError as e:
            erreurs.append(f"{modele} : {type(e).__name__}")
            continue
        if r.status_code == 200:
            try:
                message = r.json()["choices"][0]["message"]
            except (KeyError, IndexError, ValueError):
                erreurs.append(f"{modele} : réponse illisible")
                continue
            if (message.get("content") or "").strip() or message.get("tool_calls"):
                return message, modele
            erreurs.append(f"{modele} : réponse vide")      # modèle « qui réfléchit » à court de jetons
            continue
        try:
            msg = r.json().get("error", {}).get("message", "")
        except ValueError:
            msg = r.text[:120]
        erreurs.append(f"{modele} : {r.status_code} {msg[:100]}")
        if r.status_code in (401, 402, 403):          # clé refusée : inutile d'essayer les autres modèles
            break
    raise LLMIndisponible(" ; ".join(erreurs) or "aucun modèle configuré")


def schema_outils() -> list[dict]:
    """Les outils décrits au LLM. AUCUN paramètre n'est obligatoire : ce qu'il ne sait pas, il le laisse vide."""
    out = []
    for o in OUTILS.values():
        props = {}
        for param, cle in o.champs:
            typ = "integer" if CHAMPS[cle].genre in ("mois", "annee") else "string"
            props[param] = {"type": typ, "description": CHAMPS[cle].description_llm}
        out.append({"type": "function", "function": {
            "name": o.nom, "description": o.description_llm,
            "parameters": {"type": "object", "properties": props, "required": []}}})
    return out


def consignes(langue: Langue) -> str:
    langue_rep = ("Réponds en arabe (ou en darija si l'utilisateur écrit en darija)." if langue == "ar" else
                  "Réponds dans la langue de l'utilisateur (français par défaut, arabe ou darija s'il les emploie).")
    return f"""Tu es « l'assistant Fellah360 », sur la plateforme Fellah360 · HydroTwin (bassins Souss-Massa et \
Tensift, Maroc). Nous sommes le {dt.date.today().isoformat()} ; la saison de pluie en cours est 2026-2027 \
(septembre à août).
Tu aides agriculteurs, conseillers agricoles et gestionnaires de l'eau à comprendre les prévisions de 4 modèles \
d'apprentissage automatique, entraînés sur les données ouvertes data.gov.ma, NASA POWER et Sentinel-2 :
- M1 : saison de pluie sèche / normale / humide (stations Agadir, Aït Melloul, Talaint, Youssef Ben Tachfine) ;
- M2 : débit de l'oued le lendemain et risque de crue (≥ 10 m³/s) à Aït Melloul (oued Souss) et Talaint (Massa) ;
- M3 : rendement d'une culture, en écart (%) au rendement moyen (100 cultures, région Souss-Massa) ;
- M4 : réserve des 5 barrages du Tensift (Mm³ = millions de m³).

Règles, sans exception :
1. Tu n'inventes et ne calcules JAMAIS une prévision : chaque chiffre vient d'un outil. Pour toute question de \
prévision, appelle l'outil adapté (tu peux en appeler plusieurs). Recopie les chiffres tels que l'outil les \
donne (les probabilités sont déjà en pourcentage arrondi) : ne les arrondis pas et n'en fais pas la moyenne.
2. Appelle l'outil MÊME S'IL MANQUE des paramètres : laisse vides ceux que l'utilisateur n'a pas donnés, ne les \
devine pas, et ne lui demande JAMAIS toi-même une information (station, date, culture…) : la plateforme lui \
proposera les choix possibles en boutons. Traduis par contre ce qu'il a dit : « décembre » → 12-01, « oued Souss » → ait_melloul, \
« blé » → « Blé tendre » ou « Blé dur » (laisse vide si on ne peut pas trancher).
3. {langue_rep} 3 à 6 phrases courtes, sans jargon. Donne la probabilité ou la fourchette, cite le modèle \
(ex. « selon M1 »), puis un conseil pratique prudent si c'est utile (semis, irrigation, vigilance).
4. Une prévision est une probabilité, pas une certitude. Si l'outil signale une limite (avertissement, porte de \
qualité non passée), dis-le en une phrase.
5. Questions sans outil (fonctionnement de la plateforme, sens d'un terme) : réponds brièvement avec ce que tu \
sais ci-dessus. Hors sujet (autre que pluie, eau, barrages, cultures de la région) : dis poliment que tu es \
limité à ces sujets et propose une question utile.
6. Ne cite jamais le nom du modèle de langage (LLM) qui te fait fonctionner ni son éditeur : tu es simplement \
« l'assistant Fellah360 ».
Format : texte simple ; **gras** permis pour les chiffres clés ; pas de tableau, pas de titre."""


# --- le routeur -------------------------------------------------------------------------------------------------
@dataclass
class Resultat:
    fiche: Fiche | None = None
    brut: Any = None
    demande: DemandeInfo | None = None
    erreur: str | None = None
    cle: str = ""                 # outil + paramètres propres : un même appel n'ajoute pas deux fiches


def creer_routeur(executeurs: dict[str, Callable[[BaseModel | None], Any]],
                  catalogue: Callable[[], dict]) -> APIRouter:
    """executeurs : outil → fonction qui prend la demande validée (schéma de /predict/…) et renvoie la réponse."""
    routeur = APIRouter(prefix="/assistant", tags=["assistant"], dependencies=[Depends(tous_les_roles)])

    def suggestions(noms: tuple[str, ...], langue: Langue) -> list[Suggestion]:
        return [Suggestion(outil=n, libelle=tr(langue, *OUTILS[n].titre)) for n in noms if n in executeurs]

    def demande_champ(nom: str, param: str, cle: str, cat: dict, langue: Langue, params: dict) -> DemandeInfo:
        opts, mini, maxi = options(cle, cat, langue, params)
        connus = {k: v for k, v in params.items() if not k.startswith("_") and k != param}
        return DemandeInfo(outil=nom, parametres=connus, champ=param, genre=CHAMPS[cle].genre,
                           question=tr(langue, *CHAMPS[cle].question), options=opts, minimum=mini, maximum=maxi)

    def executer(nom: str, bruts: dict[str, Any], langue: Langue, phrase: str = "") -> Resultat:
        o = OUTILS.get(nom)
        if o is None or nom not in executeurs:
            return Resultat(erreur=f"outil inconnu : {nom}")
        cat = catalogue()
        params: dict[str, Any] = {}
        for param, cle in o.champs:
            v = normaliser(cle, bruts.get(param), cat, params)
            if v is None and cle == "produit" and "_candidats" not in params and phrase:
                # le LLM n'a rien extrait : on cherche les cultures nommées dans la phrase (« blé » → Blé dur/tendre)
                mots = set(simplifier(phrase).split())
                trouves = [p for p in cat["rendement"]["produits"] if simplifier(p).split()[0] in mots]
                v = trouves[0] if len(trouves) == 1 else None
                if len(trouves) > 1:
                    params["_candidats"] = trouves
            if v is None:
                return Resultat(demande=demande_champ(nom, param, cle, cat, langue, params))
            params[param] = v
        params = {k: v for k, v in params.items() if not k.startswith("_")}
        try:
            demande = o.demande(**params) if o.demande else None
            brut = jsonable_encoder(executeurs[nom](demande))
        except ValidationError as e:
            champ = str(e.errors()[0]["loc"][0])
            cle = dict(o.champs).get(champ)
            if cle is None:
                return Resultat(erreur=e.errors()[0]["msg"])
            return Resultat(demande=demande_champ(nom, champ, cle, cat, langue, params))
        except service.Introuvable as e:
            return Resultat(erreur=str(e))
        except HTTPException as e:
            return Resultat(erreur=str(e.detail))
        return Resultat(fiche=fiche(nom, brut, langue), brut=brut, cle=f"{nom} {sorted(params.items())}")

    @routeur.get("", response_model=EtatAssistant)
    def etat(langue: Langue = "fr") -> dict:
        """Questions guidées proposées à l'utilisateur, et LLM utilisés (dans l'ordre d'essai)."""
        return {"llm": modeles_llm(), "cle_configuree": bool(os.getenv("API_KEY_OPENROUTER", "").strip()),
                "questions": [Question(outil=o.nom, modele=o.modele, icone=o.icone, titre=tr(langue, *o.titre),
                                       champs=[p for p, _ in o.champs])
                              for o in OUTILS.values() if o.nom in executeurs]}

    @routeur.post("", response_model=ReponseAssistant)
    def discuter(d: DemandeAssistant) -> ReponseAssistant:
        debut = time.perf_counter()
        L = d.langue
        duree = lambda: round((time.perf_counter() - debut) * 1000, 1)
        if d.action is None and not any(m.role == "user" for m in d.messages):
            raise HTTPException(422, "message ou action attendu")
        historique = [{"role": m.role, "content": m.contenu} for m in d.messages[-12:]]

        # 1) question guidée : l'outil est connu, le LLM ne fait que rédiger --------------------------------------
        if d.action is not None:
            res = executer(d.action.outil, d.action.parametres, L)
            if res.demande:
                return ReponseAssistant(texte=res.demande.question, source="modele", demande=res.demande,
                                        duree_ms=duree())
            if res.erreur:
                return ReponseAssistant(texte=tr(L, f"Je n'ai pas pu interroger le modèle : {res.erreur}",
                                                 f"تعذر استدعاء النموذج: {res.erreur}"),
                                        source="modele", suggestions=suggestions((d.action.outil,), L),
                                        duree_ms=duree())
            o = OUTILS[d.action.outil]
            question = next((m.contenu for m in reversed(d.messages) if m.role == "user"), tr(L, *o.titre))
            llm = None
            try:
                msg, llm = appeler_llm([{"role": "system", "content": consignes(L)},
                                        {"role": "user", "content": f"{question}\n\n(Résultat de l'outil {o.nom}, "
                                                                    f"modèle {o.modele} : {pour_llm(res.brut)})\n"
                                                                    "Explique ce résultat à l'utilisateur."}])
                texte, source = (msg.get("content") or "").strip(), "llm"
                if not texte:
                    raise LLMIndisponible("réponse vide")
            except LLMIndisponible as e:
                log.warning("assistant sans LLM : %s", e)
                texte, source, llm = resume(res.fiche, L), "modele", None
            return ReponseAssistant(texte=texte, source=source, llm=llm, fiches=[res.fiche],
                                    suggestions=suggestions(o.suite, L), duree_ms=duree())

        # 2) texte libre : le LLM choisit les outils et leurs paramètres -------------------------------------------
        messages = [{"role": "system", "content": consignes(L)}, *historique]
        fiches: list[Fiche] = []
        vus: set[str] = set()
        derniers: tuple[str, ...] = ()
        llm = None
        relance = False
        for _ in range(5):
            try:
                msg, llm = appeler_llm(messages, schema_outils())
            except LLMIndisponible as e:
                log.warning("assistant sans LLM : %s", e)
                texte = tr(L, "L'assistant IA ne répond pas pour le moment (modèle gratuit saturé ou hors ligne). "
                              "Choisissez une question ci-dessous : les modèles de prévision, eux, répondent.",
                           "المساعد الذكي لا يجيب حاليا. اختر سؤالا أدناه: نماذج التوقع تجيب دائما.")
                if fiches:
                    texte = "\n\n".join(resume(f, L) for f in fiches)
                return ReponseAssistant(
                    texte=texte, source="modele", fiches=fiches,
                    suggestions=suggestions(derniers or ("saison_en_cours", "crue", "barrage_en_cours",
                                                         "rendement_en_cours"), L),
                    duree_ms=duree())
            appels = msg.get("tool_calls") or []
            if not appels:
                texte = (msg.get("content") or "").strip()
                if texte:
                    return ReponseAssistant(texte=texte, source="llm", llm=llm, fiches=fiches,
                                            suggestions=suggestions(derniers, L), duree_ms=duree())
                if not fiches and not relance:                   # réponse vide : une relance, puis on abandonne
                    relance = True
                    messages.append({"role": "user", "content": "(Consigne système) Réponds à ma dernière question : "
                                     "appelle l'outil adapté, en laissant vides les paramètres que je n'ai pas "
                                     "donnés, ou réponds en texte."})
                    continue
                if fiches:                                       # réponse vide après les outils : résumé du code
                    return ReponseAssistant(texte="\n\n".join(resume(f, L) for f in fiches), source="modele",
                                            fiches=fiches, suggestions=suggestions(derniers, L), duree_ms=duree())
                return ReponseAssistant(
                    texte=tr(L, "Je n'ai pas bien compris. Reformulez, ou choisissez une question ci-dessous.",
                             "لم أفهم جيدا. أعد الصياغة أو اختر سؤالا أدناه."),
                    source="llm", llm=llm,
                    suggestions=suggestions(("saison_en_cours", "crue", "barrage_en_cours", "rendement_en_cours"), L),
                    duree_ms=duree())
            messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": appels})
            for a in appels:
                nom = a.get("function", {}).get("name", "")
                try:
                    args = json.loads(a.get("function", {}).get("arguments") or "{}") or {}
                except json.JSONDecodeError:
                    args = {}
                res = executer(nom, args if isinstance(args, dict) else {}, L, d.messages[-1].contenu)
                if res.demande:                                  # il manque une information : on la demande
                    return ReponseAssistant(texte=res.demande.question, source="llm", llm=llm, fiches=fiches,
                                            demande=res.demande, duree_ms=duree())
                if res.fiche and res.cle not in vus:
                    vus.add(res.cle)
                    fiches.append(res.fiche)
                    derniers = OUTILS[nom].suite
                contenu = pour_llm(res.brut) if res.erreur is None else json.dumps({"erreur": res.erreur},
                                                                                   ensure_ascii=False)
                messages.append({"role": "tool", "tool_call_id": a.get("id") or nom, "name": nom,
                                 "content": contenu})
        texte = "\n\n".join(resume(f, L) for f in fiches) or tr(L, "Je n'ai pas pu conclure.", "لم أتمكن من الإجابة.")
        return ReponseAssistant(texte=texte, source="modele", fiches=fiches, suggestions=suggestions(derniers, L),
                                duree_ms=duree())

    return routeur

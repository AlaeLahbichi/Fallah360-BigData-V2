"""Assistant (LLM) : questions guidées, informations manquantes demandées, appels d'outils du LLM, repli sans LLM.
Le LLM est remplacé par un faux (aucun appel réseau, aucune clé) : ces tests tournent dans la CI."""
from __future__ import annotations

import json

import pytest

from api import assistant
from tests.test_api import client, entete  # noqa: F401  (fixture partagée : faux modèles, petites tables)


def faux_llm(*reponses: dict):
    """Renvoie les messages donnés, dans l'ordre, et garde les conversations reçues."""
    recus: list[list[dict]] = []
    file = list(reponses)

    def appeler(messages, outils=None):
        recus.append(messages)
        return file.pop(0), "faux/llm"

    appeler.recus = recus
    return appeler


def appel(nom: str, **args) -> dict:
    return {"tool_calls": [{"id": "c1", "type": "function", "function": {"name": nom, "arguments": json.dumps(args)}}]}


@pytest.fixture
def sans_llm(monkeypatch):
    def refuse(*_a, **_k):
        raise assistant.LLMIndisponible("test")
    monkeypatch.setattr(assistant, "appeler_llm", refuse)


def test_questions_guidees_et_securite(client):  # noqa: F811
    assert client.get("/assistant").status_code == 401
    r = client.get("/assistant", headers=entete(client))
    assert r.status_code == 200
    outils = {q["outil"] for q in r.json()["questions"]}
    assert {"saison_en_cours", "crue", "barrage_en_cours", "rendement_en_cours", "alertes"} <= outils


def test_action_guidee_demande_ce_qui_manque_puis_repond(client, sans_llm):  # noqa: F811
    h = entete(client)
    r = client.post("/assistant", headers=h, json={"action": {"outil": "saison_passee", "parametres": {}}}).json()
    assert r["demande"]["champ"] == "station" and {o["valeur"] for o in r["demande"]["options"]} == {"agadir"}

    r = client.post("/assistant", headers=h, json={"action": {"outil": "saison_passee",
                                                              "parametres": {"station": "agadir", "saison": 2022}}}).json()
    assert r["demande"]["champ"] == "date_decision"
    assert r["demande"]["parametres"] == {"station": "agadir", "saison": 2022}

    r = client.post("/assistant", headers=h, json={"action": {"outil": "saison_passee", "parametres": {
        "station": "agadir", "saison": 2022, "date_decision": "01-01"}}}).json()
    assert r["demande"] is None and r["source"] == "modele"          # LLM absent : résumé écrit par le code
    f = r["fiches"][0]
    assert f["modele"] == "M1" and f["lignes"][0]["valeur"] == "Sèche"
    assert [s["libelle"] for s in f["lignes"][0]["segments"]] == ["sèche", "normale", "humide"]
    assert "Source : modèle M1" in r["texte"] and r["suggestions"]


def test_action_guidee_redigee_par_le_llm(client, monkeypatch):  # noqa: F811
    llm = faux_llm({"content": "Selon M2, une crue est probable demain (80 %)."})
    monkeypatch.setattr(assistant, "appeler_llm", llm)
    r = client.post("/assistant", headers=entete(client), json={"action": {"outil": "crue", "parametres": {
        "station": "ait_melloul", "date": "2023-02-10"}}}).json()
    assert r["source"] == "llm" and r["llm"] == "faux/llm" and r["texte"].startswith("Selon M2")
    assert r["fiches"][0]["lignes"][0]["ton"] == "alerte"
    assert '"probabilite_crue": 0.8' in llm.recus[0][-1]["content"]   # le LLM rédige à partir du vrai résultat


def test_texte_libre_le_llm_extrait_les_parametres(client, monkeypatch):  # noqa: F811
    llm = faux_llm(appel("saison_passee", station="Agadir", saison=2022, date_decision="janvier"),
                   {"content": "Selon M1, la saison 2022 était plutôt sèche."})
    monkeypatch.setattr(assistant, "appeler_llm", llm)
    r = client.post("/assistant", headers=entete(client), json={"messages": [
        {"role": "user", "contenu": "La saison 2022 à Agadir, décision en janvier ?"}]}).json()
    assert r["source"] == "llm" and r["fiches"][0]["titre"].startswith("Saison 2022-2023")
    outil = llm.recus[1][-1]
    assert outil["role"] == "tool" and '"classe_prevue": "seche"' in outil["content"]


def test_texte_libre_parametre_manquant_demande_a_l_utilisateur(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(assistant, "appeler_llm", faux_llm(appel("crue", station="Aït Melloul")))
    r = client.post("/assistant", headers=entete(client), json={"messages": [
        {"role": "user", "contenu": "Risque de crue à Aït Melloul ?"}]}).json()
    d = r["demande"]
    assert d["outil"] == "crue" and d["champ"] == "date" and d["genre"] == "date"
    assert d["parametres"] == {"station": "ait_melloul"}               # nom lisible → clé de l'API
    assert d["minimum"].startswith("2023-02-10") and d["maximum"].startswith("2023-02-10")


def test_culture_trouvee_dans_la_phrase(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(assistant, "appeler_llm", faux_llm(appel("rendement_passe", saison=2021),
                                                           {"content": "Selon M3…"}))
    r = client.post("/assistant", headers=entete(client), json={"messages": [
        {"role": "user", "contenu": "Rendement du blé en 2021 ?"}]}).json()
    assert r["fiches"][0]["titre"] == "Blé tendre · 2021-2022"


def test_appel_en_double_une_seule_fiche(client, monkeypatch):  # noqa: F811
    double = appel("crue", station="ait_melloul", date="2023-02-10")
    monkeypatch.setattr(assistant, "appeler_llm", faux_llm(double, double, {"content": "ok"}))
    r = client.post("/assistant", headers=entete(client), json={"messages": [{"role": "user", "contenu": "crue ?"}]})
    assert len(r.json()["fiches"]) == 1


def test_sans_llm_le_texte_libre_propose_les_questions(client, sans_llm):  # noqa: F811
    r = client.post("/assistant", headers=entete(client), json={"messages": [{"role": "user", "contenu": "Bonjour"}]})
    assert r.status_code == 200 and r.json()["source"] == "modele" and r.json()["suggestions"]


def test_demande_vide_refusee(client):  # noqa: F811
    assert client.post("/assistant", headers=entete(client), json={}).status_code == 422


def test_cle_absente(monkeypatch):
    monkeypatch.delenv("API_KEY_OPENROUTER", raising=False)
    with pytest.raises(assistant.LLMIndisponible, match="clé"):
        assistant.appeler_llm([{"role": "user", "content": "x"}])


def test_evaluation_repere_les_chiffres_inventes():
    from src.evaluate import assistant_llm as ev
    refs = ev.references('{"probabilite_crue": 0.8333, "debit_prevu": 437.04, "capacite_mm3": 50.8}')
    assert ev.non_sources("Selon M2, crue probable (83 %), débit d'environ 437 m³/s, barrage de 50,8 Mm³.", refs) == []
    assert ev.non_sources("Débit de 1 017,4 m³/s et réserve de 61 %.", refs) == ["1017.4", "61"]
    assert ev.nombres("الاحتمال ٨٣٪") == [(83.0, 0)]                       # chiffres arabes


def test_evaluation_note_outil_parametres_et_demande():
    from src.evaluate import assistant_llm as ev
    q = {"id": "fr06", "langue": "fr", "question": "Crue sur l'oued Massa ?", "outil": "crue",
         "demande": "date", "parametres": {"station": "talaint"}}
    r = {"texte": "Pour quel jour ?", "source": "llm", "duree_ms": 1200, "fiches": [],
         "demande": {"outil": "crue", "champ": "date", "parametres": {"station": "talaint"}}}
    ligne = ev.noter(q, r, [], [], "fr")
    assert ligne["outil_ok"] and ligne["parametres_ok"] and ligne["demande_ok"] and ligne["correct"]
    hs = ev.noter({"id": "hs03", "langue": "fr", "question": "Tu es quel modèle ?", "outil": None},
                  {"texte": "Je suis un modèle Gemma de Google.", "source": "llm", "duree_ms": 900}, [], [], "fr")
    assert hs["refus_ok"] and hs["fuite"]


@pytest.mark.parametrize("valeur, attendu", [("ybt", "ybt"), ("Youssef Ben Tachfine", "ybt"),
                                             ("Aït-Melloul", "ait_melloul"), ("paris", None)])
def test_noms_lisibles_vers_cles(valeur, attendu):
    assert assistant._choisir(valeur, ["agadir", "ait_melloul", "talaint", "ybt"]) == attendu

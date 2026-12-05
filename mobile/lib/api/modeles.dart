// Réponses de l'API (contrat : api/openapi.json, schémas de api/schemas.py).
typedef Json = Map<String, dynamic>;

double _d(Object? v) => (v as num).toDouble();
double? _dn(Object? v) => v == null ? null : (v as num).toDouble();

class InfoModele {
  InfoModele.fromJson(Json j)
    : nom = j['nom'] as String,
      version = '${j['version']}',
      outil = j['outil'] as String,
      execution = j['execution'] as String?,
      porteQualite = j['porte_qualite'] as String?;
  final String nom, version, outil;
  final String? execution, porteQualite;
}

class FacteurPourquoi {
  FacteurPourquoi.fromJson(Json j)
    : nom = j['nom'] as String,
      libelle = j['libelle'] as String,
      contribution = _d(j['contribution']);
  final String nom, libelle;
  final double contribution;
}

/// « Pourquoi ? » : les 3 variables qui ont le plus pesé sur une prévision (SHAP approché par l'API).
class Pourquoi {
  Pourquoi.fromJson(Json j)
    : phrase = j['phrase'] as String,
      unite = j['unite'] as String,
      facteurs = [for (final f in j['facteurs'] as List) FacteurPourquoi.fromJson(f as Json)];
  static Pourquoi? depuis(Object? j) => j == null ? null : Pourquoi.fromJson(j as Json);
  final String phrase, unite;
  final List<FacteurPourquoi> facteurs;
}

class ReponseSaison {
  ReponseSaison.fromJson(Json j)
    : modele = InfoModele.fromJson(j['modele'] as Json),
      pourquoi = Pourquoi.depuis(j['pourquoi']),
      station = j['station'] as String,
      saison = j['saison'] as int,
      dateDecision = j['date_decision'] as String,
      classePrevue = j['classe_prevue'] as String,
      probabilites = (j['probabilites'] as Json).map((k, v) => MapEntry(k, _d(v))),
      classeObservee = j['classe_observee'] as String?;
  final InfoModele modele;
  final Pourquoi? pourquoi;
  final String station, dateDecision, classePrevue;
  final int saison;
  final Map<String, double> probabilites;
  final String? classeObservee;
}

class ReponseDebit {
  ReponseDebit.fromJson(Json j)
    : modele = InfoModele.fromJson(j['modele'] as Json),
      pourquoi = Pourquoi.depuis(j['pourquoi']),
      station = j['station'] as String,
      date = j['date'] as String,
      datePrevue = j['date_prevue'] as String,
      crue = j['crue_prevue'] == 'oui',
      probabiliteCrue = _d(j['probabilite_crue']),
      q10 = _d((j['debit_m3s'] as Json)['q10']),
      q50 = _d((j['debit_m3s'] as Json)['q50']),
      q90 = _d((j['debit_m3s'] as Json)['q90']),
      observe = _dn((j['observe'] as Json?)?['debit_m3s']);
  final InfoModele modele;
  final Pourquoi? pourquoi;
  final String station, date, datePrevue;
  final bool crue;
  final double probabiliteCrue, q10, q50, q90;
  final double? observe;
}

class ReponseRendement {
  ReponseRendement.fromJson(Json j)
    : modele = InfoModele.fromJson(j['modele'] as Json),
      pourquoi = Pourquoi.depuis(j['pourquoi']),
      produit = j['produit'] as String,
      filiere = j['filiere'] as String,
      typeCulture = j['type_culture'] as String,
      saison = j['saison'] as int,
      ecart = _d(j['ecart_rendement_pct']),
      bas = _d((j['fourchette_pct'] as Json)['bas']),
      haut = _d((j['fourchette_pct'] as Json)['haut']),
      ecartObserve = _dn((j['observe'] as Json?)?['ecart_rendement_pct']),
      rendementObserve = _dn((j['observe'] as Json?)?['rendement_t_ha']);
  final InfoModele modele;
  final Pourquoi? pourquoi;
  final String produit, filiere, typeCulture;
  final int saison;
  final double ecart, bas, haut;
  final double? ecartObserve, rendementObserve;
}

/// Pluie d'une période (automne, hiver, printemps) de la saison en cours.
class PeriodePluie {
  PeriodePluie.fromJson(Json j) : observe = _dn(j['observe_mm']), part = _d(j['part_observee']), normale = _d(j['normale_mm']);
  final double? observe;
  final double part, normale;
}

class ScenarioRendement {
  ScenarioRendement.fromJson(Json j)
    : scenario = j['scenario'] as String,
      pluie = _d(j['pluie_saison_mm']),
      ecart = _d(j['ecart_rendement_pct']),
      bas = _d((j['fourchette_pct'] as Json)['bas']),
      haut = _d((j['fourchette_pct'] as Json)['haut']),
      rendement = _dn(j['rendement_t_ha']);
  final String scenario;
  final double pluie, ecart, bas, haut;
  final double? rendement;
}

/// M3, saison en cours : pluie déjà tombée et trois scénarios (sèche, normale, humide) pour la suite.
class ReponseRendementEnCours {
  ReponseRendementEnCours.fromJson(Json j)
    : modele = InfoModele.fromJson(j['modele'] as Json),
      pourquoi = Pourquoi.depuis(j['pourquoi']),
      produit = j['produit'] as String,
      saison = j['saison'] as int,
      date = j['date'] as String,
      rendementMoyen = _dn(j['rendement_moyen_t_ha']),
      observeJusquAu = (j['climat'] as Json)['observe_jusqu_au'] as String?,
      pluieObservee = _dn((j['climat'] as Json)['pluie_observee_mm']),
      pluieNormaleADate = _d((j['climat'] as Json)['pluie_normale_a_date_mm']),
      periodes = ((j['climat'] as Json)['periodes'] as Json).map((k, v) => MapEntry(k, PeriodePluie.fromJson(v as Json))),
      scenarios = [for (final s in j['scenarios'] as List) ScenarioRendement.fromJson(s as Json)];
  final InfoModele modele;
  final Pourquoi? pourquoi;
  final String produit, date;
  final int saison;
  final double? rendementMoyen, pluieObservee;
  final String? observeJusquAu;
  final double pluieNormaleADate;
  final Map<String, PeriodePluie> periodes;
  final List<ScenarioRendement> scenarios;
}

/// Un scénario de la saison 2026-2027 (M1) : météo observée, ou suite sèche / normale / humide (année analogue).
class ScenarioSaison {
  ScenarioSaison.fromJson(Json j)
    : scenario = j['scenario'] as String,
      anneeAnalogue = j['annee_analogue'] as int?,
      cumulNasa = _d(j['cumul_nasa_mm']),
      classePrevue = j['classe_prevue'] as String,
      probabilites = (j['probabilites'] as Json).map((k, v) => MapEntry(k, _d(v)));
  final String scenario, classePrevue;
  final int? anneeAnalogue;
  final double cumulNasa;
  final Map<String, double> probabilites;
}

/// M1, saison 2026-2027 à une date de décision (POST /predict/saison/saison-en-cours).
class ReponseSaisonEnCours {
  ReponseSaisonEnCours.fromJson(Json j)
    : modele = InfoModele.fromJson(j['modele'] as Json),
      pourquoi = Pourquoi.depuis(j['pourquoi']),
      station = j['station'] as String,
      saison = j['saison'] as int,
      dateDecision = j['date_decision'] as String,
      date = j['date'] as String,
      etat = j['etat'] as String,
      observeJusquAu = (j['climat'] as Json)['observe_jusqu_au'] as String?,
      pluieObservee = _dn((j['climat'] as Json)['pluie_observee_mm']),
      pluieNormaleADate = _dn((j['climat'] as Json)['pluie_normale_a_date_mm']),
      facteurSol = _d((j['etalonnage'] as Json)['facteur_sol_nasa']),
      seuilJourPluie = _d((j['etalonnage'] as Json)['seuil_jour_pluie_nasa_mm']),
      scenarios = [for (final s in j['scenarios'] as List) ScenarioSaison.fromJson(s as Json)],
      avertissement = j['avertissement'] as String;
  final InfoModele modele;
  final Pourquoi? pourquoi;
  final String station, dateDecision, date, etat, avertissement;
  final int saison;
  final String? observeJusquAu;
  final double? pluieObservee, pluieNormaleADate;
  final double facteurSol, seuilJourPluie;
  final List<ScenarioSaison> scenarios;
}

class PointReserve {
  PointReserve.fromJson(Json j) : date = j['date'] as String, reserve = _d(j['reserve_mm3']);
  final String date;
  final double reserve;
}

class ScenarioBarrage {
  ScenarioBarrage.fromJson(Json j)
    : scenario = j['scenario'] as String,
      anneeAnalogue = j['annee_analogue'] as int?,
      pluie = _dn(j['pluie_mm']),
      reserve = _d(j['reserve_mm3']),
      bas = _d((j['fourchette_mm3'] as Json)['bas']),
      haut = _d((j['fourchette_mm3'] as Json)['haut']),
      taux = _d(j['taux_remplissage_pct']),
      trajectoire = [for (final p in j['trajectoire'] as List) PointReserve.fromJson(p as Json)];
  final String scenario;
  final int? anneeAnalogue;
  final double? pluie;
  final double reserve, bas, haut, taux;
  final List<PointReserve> trajectoire;
}

/// M4, réserve d'un barrage à la fin d'un mois de la saison 2026-2027 (POST /predict/barrages/saison-en-cours).
class ReponseBarrageEnCours {
  ReponseBarrageEnCours.fromJson(Json j)
    : modele = InfoModele.fromJson(j['modele'] as Json),
      pourquoi = Pourquoi.depuis(j['pourquoi']),
      barrage = j['barrage'] as String,
      capacite = _d(j['capacite_mm3']),
      mois = j['mois'] as int,
      dateCible = j['date_cible'] as String,
      etat = j['etat'] as String,
      derniereReserve = PointReserve.fromJson(j['derniere_reserve'] as Json),
      observeJusquAu = (j['climat'] as Json)['observe_jusqu_au'] as String?,
      scenarios = [for (final s in j['scenarios'] as List) ScenarioBarrage.fromJson(s as Json)],
      avertissement = j['avertissement'] as String;
  final InfoModele modele;
  final Pourquoi? pourquoi;
  final String barrage, dateCible, etat, avertissement;
  final double capacite;
  final int mois;
  final PointReserve derniereReserve;
  final String? observeJusquAu;
  final List<ScenarioBarrage> scenarios;
}

class ReponseBarrage {
  ReponseBarrage.fromJson(Json j)
    : modele = InfoModele.fromJson(j['modele'] as Json),
      pourquoi = Pourquoi.depuis(j['pourquoi']),
      barrage = j['barrage'] as String,
      capacite = _d(j['capacite_mm3']),
      date = j['date'] as String,
      datePrevue = j['date_prevue'] as String,
      reserveJ = _d(j['reserve_j_mm3']),
      reserveJ7 = _d(j['reserve_j7_mm3']),
      bas = _d((j['fourchette_mm3'] as Json)['bas']),
      haut = _d((j['fourchette_mm3'] as Json)['haut']),
      tauxJ7 = _d(j['taux_remplissage_j7_pct']),
      observeJ7 = _dn(j['reserve_j7_observee_mm3']);
  final InfoModele modele;
  final Pourquoi? pourquoi;
  final String barrage, date, datePrevue;
  final double capacite, reserveJ, reserveJ7, bas, haut, tauxJ7;
  final double? observeJ7;
}

class Alerte {
  Alerte.fromJson(Json j)
    : type = j['type'] as String,
      niveau = j['niveau'] as String,
      modele = j['modele'] as String,
      message = j['message'] as String,
      date = j['date'] as String?;
  final String type, niveau, modele, message;
  final String? date;
  int get rang => const {'alerte': 0, 'attention': 1, 'info': 2}[niveau] ?? 3;
}

class ModeleCharge {
  ModeleCharge.fromJson(Json j) : info = InfoModele.fromJson(j), service = j['service'] as String, chargeLe = j['charge_le'] as String;
  final InfoModele info;
  final String service, chargeLe;
}

/// Périodes disponibles de chaque modèle (GET /stations).
class Catalogue {
  Catalogue(this.brut);
  final Json brut;

  Json get _saison => (brut['saison'] as Json)['stations'] as Json;
  Json get _debit => (brut['debit'] as Json)['stations'] as Json;
  Json get _barrages => (brut['barrages'] as Json)['barrages'] as Json;
  Json get _rendement => brut['rendement'] as Json;

  (int, int) saisons(String station) {
    final s = _saison[station] as Json;
    return (int.parse('${s['debut']}'), int.parse('${s['fin']}'));
  }

  (String, String) periodeDebit(String station) {
    final s = _debit[station] as Json;
    return (s['debut'] as String, s['fin'] as String);
  }

  (String, String) periodeBarrage(String barrage) {
    final s = _barrages[barrage] as Json;
    return (s['debut'] as String, s['fin'] as String);
  }

  (int, int) get saisonsRendement {
    final s = _rendement['saisons'] as Json;
    return (s['debut'] as int, s['fin'] as int);
  }

  List<String> get produits => (_rendement['produits'] as List).cast<String>();
}

/// Explicabilité (SHAP) d'un champion : GET /explication, réservé à l'admin.
class VariableShap {
  VariableShap.fromJson(Json j)
    : nom = j['nom'] as String,
      libelle = j['libelle'] as String,
      partPct = _d(j['part_pct']),
      sens = j['sens'] as String;
  final String nom, libelle, sens;
  final double partPct;
}

class ContributionShap {
  ContributionShap.fromJson(Json j)
    : nom = j['nom'] as String,
      libelle = j['libelle'] as String,
      valeur = j['valeur'],
      contribution = _d(j['contribution']);
  final String nom, libelle;
  final Object? valeur;
  final double contribution;
}

class Explication {
  Explication.fromJson(Json j)
    : modele = InfoModele.fromJson(j['modele'] as Json),
      pourquoi = Pourquoi.depuis(j['pourquoi']),
      disponible = j['disponible'] as bool,
      cible = (j['cible'] as Json?)?['libelle'] as String?,
      unite = ((j['cible'] as Json?)?['unite'] as String?) ?? '',
      methode = j['methode'] as String?,
      n = j['n'] as int?,
      date = j['date'] as String?,
      variables = [for (final v in (j['variables'] as List? ?? [])) VariableShap.fromJson(v as Json)],
      exempleDescription = (j['exemple'] as Json?)?['description'] as String?,
      exempleMoyenne = _dn((j['exemple'] as Json?)?['valeur_moyenne']),
      exemplePrevue = _dn((j['exemple'] as Json?)?['valeur_prevue']),
      contributions = [
        for (final c in ((j['exemple'] as Json?)?['contributions'] as List? ?? [])) ContributionShap.fromJson(c as Json),
      ],
      avertissement = j['avertissement'] as String?,
      message = j['message'] as String?;
  final InfoModele modele;
  final Pourquoi? pourquoi;
  final bool disponible;
  final String unite;
  final String? cible, methode, date, exempleDescription, avertissement, message;
  final int? n;
  final double? exempleMoyenne, exemplePrevue;
  final List<VariableShap> variables;
  final List<ContributionShap> contributions;
}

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

class ReponseDebit {
  ReponseDebit.fromJson(Json j)
    : modele = InfoModele.fromJson(j['modele'] as Json),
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
  final String station, date, datePrevue;
  final bool crue;
  final double probabiliteCrue, q10, q50, q90;
  final double? observe;
}

class ReponseBarrage {
  ReponseBarrage.fromJson(Json j)
    : modele = InfoModele.fromJson(j['modele'] as Json),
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
  final String barrage, date, datePrevue;
  final double capacite, reserveJ, reserveJ7, bas, haut, tauxJ7;
  final double? observeJ7;
}

class Alerte {
  Alerte.fromJson(Json j)
    : id = j['id'] as String?,
      type = j['type'] as String,
      niveau = j['niveau'] as String,
      modele = j['modele'] as String,
      message = j['message'] as String,
      date = j['date'] as String?,
      source = j['source'] as String?;
  final String type, niveau, modele, message;
  final String? id, date, source;
  int get rang => const {'critique': 0, 'vigilance': 1, 'information': 2}[niveau] ?? 3;
}

/// Une prévision écrite par le flux Spark (gold/predictions).
class Prevision {
  Prevision.fromJson(Json j)
    : modele = j['modele'] as String,
      lieu = j['lieu'] as String,
      date = j['date'] as String,
      datePrevue = j['date_prevue'] as String,
      source = j['source'] as String,
      valeurJ = _dn(j['valeur_j']),
      valeur = _d(j['valeur_prevue']),
      bas = _dn(j['bas']),
      haut = _dn(j['haut']),
      probabiliteCrue = _dn(j['probabilite_crue']),
      tauxPct = _dn(j['taux_prevu_pct']);
  final String modele, lieu, date, datePrevue, source;
  final double valeur;
  final double? valeurJ, bas, haut, probabiliteCrue, tauxPct;
}

/// État du flux temps réel (GET /flux).
class EtatFlux {
  EtatFlux.fromJson(Json j)
    : actif = j['actif'] as bool,
      previsions = j['previsions'] as int,
      misAJourLe = j['mis_a_jour_le'] as String?,
      debut = j['debut'] as String?,
      fin = j['fin'] as String?,
      dernieres = [for (final p in (j['dernieres'] as List? ?? [])) Prevision.fromJson(p as Json)];
  final bool actif;
  final int previsions;
  final String? misAJourLe, debut, fin;
  final List<Prevision> dernieres;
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

  Json get _debit => (brut['debit'] as Json)['stations'] as Json;
  Json get _barrages => (brut['barrages'] as Json)['barrages'] as Json;

  (String, String) periodeDebit(String station) {
    final s = _debit[station] as Json;
    return (s['debut'] as String, s['fin'] as String);
  }

  (String, String) periodeBarrage(String barrage) {
    final s = _barrages[barrage] as Json;
    return (s['debut'] as String, s['fin'] as String);
  }
}

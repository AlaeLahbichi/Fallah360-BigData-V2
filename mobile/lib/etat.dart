// État de l'application (Riverpod) : réglages, session, et une famille de fournisseurs par modèle.
// Chaque prévision est gardée en cache par Riverpod ; tirer l'écran vers le bas la redemande.
import 'dart:math' as math;

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'api/client.dart';
import 'api/modeles.dart';
import 'i18n.dart';

// --- réglages ---------------------------------------------------------------------------------------------------
final prefsProvider = Provider<SharedPreferences>((ref) => throw UnimplementedError('remplacé dans main()'));

class Langue extends Notifier<String> {
  @override
  String build() => ref.read(prefsProvider).getString('f360.langue') ?? 'fr';
  void changer(String l) {
    ref.read(prefsProvider).setString('f360.langue', l);
    state = l;
  }
}

final langueProvider = NotifierProvider<Langue, String>(Langue.new);
final trProvider = Provider<Tr>((ref) => Tr(ref.watch(langueProvider)));

/// Adresse de l'API : `--dart-define=API_URL=…` au lancement, ou saisie dans les réglages.
/// Par défaut 127.0.0.1:8000, rendu accessible au téléphone par `adb reverse tcp:8000 tcp:8000`.
const apiParDefaut = String.fromEnvironment('API_URL', defaultValue: 'http://127.0.0.1:8000');

class UrlApi extends Notifier<String> {
  @override
  String build() => ref.read(prefsProvider).getString('f360.api') ?? apiParDefaut;
  void changer(String url) {
    final propre = url.trim().replaceAll(RegExp(r'/+$'), '');
    ref.read(prefsProvider).setString('f360.api', propre);
    state = propre;
  }
}

final urlApiProvider = NotifierProvider<UrlApi, String>(UrlApi.new);

class Drapeau extends Notifier<bool> {
  @override
  bool build() => false;
  void mettre(bool v) {
    if (state != v) state = v;
  }
}

/// Vrai quand les dernières données affichées viennent du cache (pas de réseau).
final horsLigneProvider = NotifierProvider<Drapeau, bool>(Drapeau.new);

/// Vrai après une déconnexion forcée par une réponse 401 (message sur l'écran de connexion).
final sessionExpireeProvider = NotifierProvider<Drapeau, bool>(Drapeau.new);

/// Onglet affiché (0 accueil, 1 saison, 2 eau, 3 cultures, 4 alertes).
class Onglet extends Notifier<int> {
  @override
  int build() => 0;
  void aller(int i) => state = i;
}

final ongletProvider = NotifierProvider<Onglet, int>(Onglet.new);

// --- session ----------------------------------------------------------------------------------------------------
class Session {
  const Session(this.utilisateur, this.role, this.jeton, this.expire);
  final String utilisateur, role, jeton;
  final DateTime expire;

  static const _stockage = FlutterSecureStorage();

  static Future<Session?> lire() async {
    final v = await _stockage.readAll();
    final expire = DateTime.tryParse(v['f360.expire'] ?? '');
    if (v['f360.jeton'] == null || expire == null || expire.isBefore(DateTime.now())) return null;
    return Session(v['f360.utilisateur']!, v['f360.role']!, v['f360.jeton']!, expire);
  }

  Future<void> enregistrer() async {
    await _stockage.write(key: 'f360.utilisateur', value: utilisateur);
    await _stockage.write(key: 'f360.role', value: role);
    await _stockage.write(key: 'f360.jeton', value: jeton);
    await _stockage.write(key: 'f360.expire', value: expire.toIso8601String());
  }

  static Future<void> effacer() => _stockage.deleteAll();
}

final sessionInitialeProvider = Provider<Session?>((ref) => null);

class SessionNotifier extends Notifier<Session?> {
  @override
  Session? build() => ref.read(sessionInitialeProvider);

  Future<void> connecter(String utilisateur, String motDePasse) async {
    final api = Api(base: ref.read(urlApiProvider), prefs: ref.read(prefsProvider));
    final j = await api.post('/token', {'utilisateur': utilisateur, 'mot_de_passe': motDePasse}) as Json;
    final s = Session(utilisateur, j['role'] as String, j['access_token'] as String, DateTime.now().add(Duration(seconds: j['expire_dans_s'] as int)));
    await s.enregistrer();
    ref.read(sessionExpireeProvider.notifier).mettre(false);
    ref.read(ongletProvider.notifier).aller(0);
    state = s;
  }

  Future<void> deconnecter({bool expiree = false}) async {
    if (state == null) return;
    await Session.effacer();
    ref.read(sessionExpireeProvider.notifier).mettre(expiree);
    state = null;
  }
}

final sessionProvider = NotifierProvider<SessionNotifier, Session?>(SessionNotifier.new);

final apiProvider = Provider<Api>((ref) {
  final session = ref.watch(sessionProvider);
  final sessions = ref.read(sessionProvider.notifier);
  final reseau = ref.read(horsLigneProvider.notifier);
  return Api(
    base: ref.watch(urlApiProvider),
    prefs: ref.read(prefsProvider),
    jeton: session?.jeton,
    surExpiration: () => sessions.deconnecter(expiree: true),
    surReseau: (enLigne) => reseau.mettre(!enLigne),
  );
});

// --- données ----------------------------------------------------------------------------------------------------
final catalogueProvider = FutureProvider<Catalogue>((ref) async {
  return Catalogue(await ref.watch(apiProvider).get('/stations') as Json);
});

final saisonProvider = FutureProvider.family<ReponseSaison, (String, int, String)>((ref, a) async {
  final (station, saison, date) = a;
  final j = await ref.watch(apiProvider).post('/predict/saison', {'station': station, 'saison': saison, 'date_decision': date});
  return ReponseSaison.fromJson(j as Json);
});

final debitProvider = FutureProvider.family<ReponseDebit, (String, String)>((ref, a) async {
  final j = await ref.watch(apiProvider).post('/predict/debit', {'station': a.$1, 'date': a.$2});
  return ReponseDebit.fromJson(j as Json);
});

final barrageProvider = FutureProvider.family<ReponseBarrage, (String, String)>((ref, a) async {
  final j = await ref.watch(apiProvider).post('/predict/barrages', {'barrage': a.$1, 'date': a.$2});
  return ReponseBarrage.fromJson(j as Json);
});

final rendementProvider = FutureProvider.family<ReponseRendement, (String, int)>((ref, a) async {
  final j = await ref.watch(apiProvider).post('/predict/rendement', {'produit': a.$1, 'saison': a.$2});
  return ReponseRendement.fromJson(j as Json);
});

/// Saison en cours : (produit, écart de surface semée en %, écart de la saison passée en % ou null).
final rendementEnCoursProvider = FutureProvider.family<ReponseRendementEnCours, (String, double, double?)>((ref, a) async {
  final j = await ref.watch(apiProvider).post('/predict/rendement/saison-en-cours', {'produit': a.$1, 'ecart_surface_pct': a.$2, 'ecart_n_1': a.$3});
  return ReponseRendementEnCours.fromJson(j as Json);
});

/// Saison de pluie 2026-2027 (M1) : (station, date de décision « MM-JJ »).
final saisonEnCoursProvider = FutureProvider.family<ReponseSaisonEnCours, (String, String)>((ref, a) async {
  final j = await ref.watch(apiProvider).post('/predict/saison/saison-en-cours', {'station': a.$1, 'date_decision': a.$2});
  return ReponseSaisonEnCours.fromJson(j as Json);
});

/// Réserve d'un barrage à la fin d'un mois de la saison 2026-2027 (M4) : (barrage, mois 1..12).
final barrageEnCoursProvider = FutureProvider.family<ReponseBarrageEnCours, (String, int)>((ref, a) async {
  final j = await ref.watch(apiProvider).post('/predict/barrages/saison-en-cours', {'barrage': a.$1, 'mois': a.$2});
  return ReponseBarrageEnCours.fromJson(j as Json);
});

final alertesProvider = FutureProvider<List<Alerte>>((ref) async {
  final l = await ref.watch(apiProvider).get('/alertes') as List;
  return l.map((e) => Alerte.fromJson(e as Json)).toList()..sort((a, b) => a.rang.compareTo(b.rang));
});

final explicationProvider = FutureProvider<List<Explication>>((ref) async {
  final l = await ref.watch(apiProvider).get('/explication') as List;
  return l.map((e) => Explication.fromJson(e as Json)).toList();
});

final modelesProvider = FutureProvider<List<ModeleCharge>>((ref) async {
  final l = await ref.watch(apiProvider).get('/modeles') as List;
  return l.map((e) => ModeleCharge.fromJson(e as Json)).toList();
});

/// Attend toutes les prévisions d'une série ; celles que l'API refuse (date absente des données) sont ignorées.
Future<List<T>> _serie<T>(List<Future<T>> f) async {
  final r = await Future.wait(f.map((x) => x.then<T?>((v) => v, onError: (_) => null)));
  return r.whereType<T>().toList();
}

/// Les 15 dernières saisons d'une station, pour une date de décision.
final historiqueSaisonProvider = FutureProvider.family<List<ReponseSaison>, (String, String)>((ref, a) async {
  final (station, date) = a;
  final (debut, fin) = (await ref.watch(catalogueProvider.future)).saisons(station);
  final annees = [for (var s = math.max(debut, fin - 14); s <= fin; s++) s];
  return _serie([for (final s in annees) ref.watch(saisonProvider((station, s, date)).future)]);
});

final serieDebitProvider = FutureProvider.family<List<ReponseDebit>, (String, String)>((ref, a) async {
  final (station, fin) = a;
  return _serie([for (var i = 13; i >= 0; i--) ref.watch(debitProvider((station, ajouterJours(fin, -i))).future)]);
});

final serieBarrageProvider = FutureProvider.family<List<ReponseBarrage>, (String, String)>((ref, a) async {
  final (barrage, fin) = a;
  return _serie([for (var i = 20; i >= 0; i--) ref.watch(barrageProvider((barrage, ajouterJours(fin, -i))).future)]);
});

final serieRendementProvider = FutureProvider.family<List<ReponseRendement>, String>((ref, produit) async {
  final (debut, fin) = (await ref.watch(catalogueProvider.future)).saisonsRendement;
  return _serie([for (var s = debut; s <= fin; s++) ref.watch(rendementProvider((produit, s)).future)]);
});

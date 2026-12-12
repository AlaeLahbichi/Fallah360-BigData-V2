// État de l'application (Riverpod) : réglages, session, et une famille de fournisseurs par modèle.
// Chaque prévision est gardée en cache par Riverpod ; tirer l'écran vers le bas la redemande.
// Les séries des graphiques passent par /predict/*/serie : une requête au lieu de 14 ou 21.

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

/// Onglet affiché (0 accueil, 1 eau, 2 alertes, 3 flux).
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

final debitProvider = FutureProvider.family<ReponseDebit, (String, String)>((ref, a) async {
  final j = await ref.watch(apiProvider).post('/predict/debit', {'station': a.$1, 'date': a.$2});
  return ReponseDebit.fromJson(j as Json);
});

final barrageProvider = FutureProvider.family<ReponseBarrage, (String, String)>((ref, a) async {
  final j = await ref.watch(apiProvider).post('/predict/barrages', {'barrage': a.$1, 'date': a.$2});
  return ReponseBarrage.fromJson(j as Json);
});

final alertesProvider = FutureProvider<List<Alerte>>((ref) async {
  final l = await ref.watch(apiProvider).get('/alertes') as List;
  return l.map((e) => Alerte.fromJson(e as Json)).toList()..sort((a, b) => a.rang.compareTo(b.rang));
});

final fluxProvider = FutureProvider<EtatFlux>((ref) async {
  return EtatFlux.fromJson(await ref.watch(apiProvider).get('/flux') as Json);
});

final modelesProvider = FutureProvider<List<ModeleCharge>>((ref) async {
  final l = await ref.watch(apiProvider).get('/modeles') as List;
  return l.map((e) => ModeleCharge.fromJson(e as Json)).toList();
});

/// Séries des graphiques : UN appel à l'API, qui calcule tous les jours en un seul passage Spark
/// (les jours sans facteurs complets sont absents de la réponse).
const _delaiSerie = Duration(seconds: 90);

final serieDebitProvider = FutureProvider.family<List<ReponseDebit>, (String, String)>((ref, a) async {
  final l = await ref.watch(apiProvider).post('/predict/debit/serie', {'station': a.$1, 'fin': a.$2, 'jours': 14}, _delaiSerie) as List;
  return l.map((e) => ReponseDebit.fromJson(e as Json)).toList();
});

final serieBarrageProvider = FutureProvider.family<List<ReponseBarrage>, (String, String)>((ref, a) async {
  final l = await ref.watch(apiProvider).post('/predict/barrages/serie', {'barrage': a.$1, 'fin': a.$2, 'jours': 21}, _delaiSerie) as List;
  return l.map((e) => ReponseBarrage.fromJson(e as Json)).toList();
});

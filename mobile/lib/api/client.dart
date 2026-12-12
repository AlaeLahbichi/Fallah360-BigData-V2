// Client HTTP de l'API Fellah360 : jeton Bearer, messages d'erreur lisibles et mode hors ligne
// (chaque réponse réussie est gardée ; sans réseau, on ressert la dernière réponse enregistrée).
import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:shared_preferences/shared_preferences.dart';

class ErreurApi implements Exception {
  const ErreurApi(this.statut, this.message);
  final int statut; // 0 : API injoignable
  final String message;
  bool get injoignable => statut == 0;
  @override
  String toString() => message;
}

/// Même règle que le site web (web/src/lib/api/client.ts) : `detail`, sinon `erreur : details`.
String messageErreur(int statut, Object? corps) {
  if (corps is Map) {
    final detail = corps['detail'];
    if (detail is String) return detail;
    final erreur = corps['erreur'];
    if (erreur is String) {
      final details = corps['details'];
      if (details is String) return '$erreur : $details';
      if (details is List) {
        return '$erreur : ${details.map((d) => d is Map ? '${d['champ']} (${d['message']})' : '$d').join(', ')}';
      }
      return erreur;
    }
  }
  return 'erreur $statut';
}

class Api {
  Api({
    required String base,
    required this.prefs,
    this.jeton,
    this.surExpiration,
    this.surReseau,
    Dio? dio,
  }) : dio = dio ??
            Dio(BaseOptions(
              baseUrl: base,
              connectTimeout: const Duration(seconds: 6),
              // une prévision Spark prend 1 à 4 s, davantage quand plusieurs écrans la demandent en même temps
              receiveTimeout: const Duration(seconds: 60),
              contentType: 'application/json',
            ));

  final Dio dio;
  final SharedPreferences prefs;
  final String? jeton;
  final void Function()? surExpiration;

  /// Appelé avec `true` quand l'API répond, `false` quand la réponse vient du cache.
  final void Function(bool enLigne)? surReseau;

  // l'assistant est une conversation : jamais resservi depuis le cache
  static const _sansCache = {'/token', '/health', '/metriques', '/assistant'};

  Future<dynamic> get(String chemin) => _envoyer('GET', chemin);
  Future<dynamic> post(String chemin, [Map<String, Object?>? corps, Duration? delai]) =>
      _envoyer('POST', chemin, corps, delai);

  Future<dynamic> _envoyer(String methode, String chemin, [Map<String, Object?>? corps, Duration? delai]) async {
    final cache = !_sansCache.contains(chemin.split('?').first);
    final cle = 'f360.cache.$methode $chemin ${corps == null ? '' : jsonEncode(corps)}';
    try {
      final r = await dio.request<dynamic>(
        chemin,
        data: corps,
        options: Options(method: methode, receiveTimeout: delai, headers: {if (jeton != null) 'Authorization': 'Bearer $jeton'}),
      );
      if (cache) await prefs.setString(cle, jsonEncode(r.data));
      surReseau?.call(true);
      return r.data;
    } on DioException catch (e) {
      final r = e.response;
      if (r == null) {
        final garde = cache ? prefs.getString(cle) : null;
        // une réponse lente n'est pas une coupure : le bandeau « hors ligne » ne s'affiche que si l'API est injoignable
        final coupure = e.type != DioExceptionType.receiveTimeout && e.type != DioExceptionType.sendTimeout;
        if (garde != null) {
          if (coupure) surReseau?.call(false);
          return jsonDecode(garde);
        }
        throw const ErreurApi(0, 'API injoignable');
      }
      final statut = r.statusCode ?? 0;
      if (statut == 401 && chemin != '/token') surExpiration?.call();
      throw ErreurApi(statut, messageErreur(statut, r.data));
    }
  }
}

// Fellah360 · HydroTwin — application mobile (Flutter). Lit les prévisions de l'API Fellah360 (M2 et M4, backend Spark).
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'api/client.dart';
import 'ecrans/connexion.dart';
import 'ecrans/coquille.dart';
import 'etat.dart';
import 'notifications.dart';
import 'theme.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  SystemChrome.setSystemUIOverlayStyle(const SystemUiOverlayStyle(statusBarColor: Colors.transparent));
  final prefs = await SharedPreferences.getInstance();
  final session = await Session.lire();
  final push = await initialiserFirebase();
  runApp(ProviderScope(
    overrides: [
      prefsProvider.overrideWithValue(prefs),
      sessionInitialeProvider.overrideWithValue(session),
    ],
    // pas de nouvelle tentative sur une erreur 4xx (donnée absente, accès refusé) : elle se répéterait
    retry: (n, e) => (e is ErreurApi && e.statut >= 400 && e.statut < 500) || n >= 2 ? null : Duration(milliseconds: 600 * (n + 1)),
    child: EcouteNotifications(actif: push, child: const Fellah360()),
  ));
}

class Fellah360 extends ConsumerWidget {
  const Fellah360({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final langue = ref.watch(langueProvider);
    final connecte = ref.watch(sessionProvider) != null;
    return MaterialApp(
      title: 'Fallah 360',
      debugShowCheckedModeBanner: false,
      scaffoldMessengerKey: messager,
      theme: construireTheme(langue),
      locale: Locale(langue),
      supportedLocales: const [Locale('fr'), Locale('ar')],
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      home: AnimatedSwitcher(
        duration: const Duration(milliseconds: 450),
        transitionBuilder: (enfant, a) => FadeTransition(
          opacity: a,
          child: ScaleTransition(scale: Tween(begin: 0.97, end: 1.0).animate(a), child: enfant),
        ),
        child: connecte ? const Coquille(key: ValueKey('app')) : const EcranConnexion(key: ValueKey('connexion')),
      ),
    );
  }
}

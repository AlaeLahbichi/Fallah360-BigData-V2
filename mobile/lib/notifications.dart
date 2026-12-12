// Notifications push (Firebase Cloud Messaging) : l'application s'abonne au sujet « alertes » (Node-RED y publie
// chaque alerte nouvelle du flux Spark). Un appui sur la notification ouvre l'onglet Alertes.
import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'ecrans/alertes.dart' show embellir;
import 'etat.dart';

const sujetAlertes = 'alertes';
const ongletAlertes = 2;

/// Clé du ScaffoldMessenger : bandeau « nouvelle alerte » quand l'application est au premier plan.
final messager = GlobalKey<ScaffoldMessengerState>();

/// Initialise Firebase ; rend faux si la plateforme n'est pas configurée (tests, iOS sans GoogleService-Info).
Future<bool> initialiserFirebase() async {
  if (kIsWeb || defaultTargetPlatform != TargetPlatform.android) return false;
  try {
    await Firebase.initializeApp();
    return true;
  } catch (e) {
    debugPrint('Firebase indisponible : $e');
    return false;
  }
}

/// Écoute les notifications tant que l'utilisateur est connecté.
class EcouteNotifications extends ConsumerStatefulWidget {
  const EcouteNotifications({super.key, required this.child, required this.actif});
  final Widget child;
  final bool actif;

  @override
  ConsumerState<EcouteNotifications> createState() => _EcouteNotificationsState();
}

class _EcouteNotificationsState extends ConsumerState<EcouteNotifications> {
  @override
  void initState() {
    super.initState();
    if (widget.actif) _brancher();
  }

  void _ouvrirAlertes() {
    ref.invalidate(alertesProvider);
    ref.read(ongletProvider.notifier).aller(ongletAlertes);
  }

  Future<void> _brancher() async {
    final fcm = FirebaseMessaging.instance;
    await fcm.requestPermission();                       // Android 13+ : autorisation d'afficher
    await fcm.subscribeToTopic(sujetAlertes);
    // application fermée puis ouverte par la notification
    final initial = await fcm.getInitialMessage();
    if (initial != null) _ouvrirAlertes();
    // application en arrière-plan, ouverte par la notification
    FirebaseMessaging.onMessageOpenedApp.listen((_) => _ouvrirAlertes());
    // application au premier plan : Android n'affiche rien, on montre un bandeau
    FirebaseMessaging.onMessage.listen((m) {
      ref.invalidate(alertesProvider);
      final t = ref.read(trProvider);
      messager.currentState?.showSnackBar(SnackBar(
        content: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          if (m.notification?.title != null) Text(m.notification!.title!, style: const TextStyle(fontWeight: FontWeight.w700)),
          Text(embellir(m.notification?.body ?? t('notif.nouvelle'), t.langue)),
        ]),
        action: SnackBarAction(label: t('notif.voir'), onPressed: _ouvrirAlertes),
        duration: const Duration(seconds: 8),
      ));
    });
  }

  @override
  Widget build(BuildContext context) => widget.child;
}

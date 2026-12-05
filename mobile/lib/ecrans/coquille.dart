// Coquille de l'application connectée : cinq onglets en bas, bandeau « hors ligne » au-dessus, bouton de l'assistant IA.
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../etat.dart';
import '../theme.dart';
import 'accueil.dart';
import 'alertes.dart';
import 'assistant.dart';
import 'eau.dart';
import 'explication.dart';
import 'rendement.dart';
import 'saison.dart';

class Coquille extends ConsumerWidget {
  const Coquille({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(trProvider);
    final onglet = ref.watch(ongletProvider);
    final horsLigne = ref.watch(horsLigneProvider);
    final admin = ref.watch(sessionProvider)?.role == 'admin';   // onglet « Modèles » : admin seulement
    final nbAlertes = ref.watch(alertesProvider).value?.where((a) => a.niveau != 'info').length ?? 0;

    return PopScope(
      canPop: onglet == 0,
      onPopInvokedWithResult: (fait, _) {
        if (!fait) ref.read(ongletProvider.notifier).aller(0);
      },
      child: Scaffold(
        body: IndexedStack(
          index: admin || onglet < 5 ? onglet : 0,
          children: [const EcranAccueil(), const EcranSaison(), const EcranEau(), const EcranRendement(), const EcranAlertes(),
            if (admin) const EcranExplication()],
        ),
        // assistant IA : toujours au-dessus des onglets du bas
        floatingActionButton: const BoutonAssistant(),
        floatingActionButtonLocation: FloatingActionButtonLocation.endFloat,
        bottomNavigationBar: Column(mainAxisSize: MainAxisSize.min, children: [
          AnimatedSize(
            duration: const Duration(milliseconds: 300),
            child: horsLigne
                ? Container(
                    width: double.infinity,
                    color: C.attention,
                    padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
                    child: Row(children: [
                      const Icon(Icons.cloud_off_rounded, color: Colors.white, size: 18),
                      const SizedBox(width: 8),
                      Expanded(child: Text(t('commun.cache'), style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w600, fontSize: 13))),
                    ]),
                  )
                : const SizedBox(width: double.infinity),
          ),
          DecoratedBox(
            decoration: const BoxDecoration(border: Border(top: BorderSide(color: C.sable100))),
            child: NavigationBar(
              selectedIndex: admin || onglet < 5 ? onglet : 0,
              onDestinationSelected: ref.read(ongletProvider.notifier).aller,
              destinations: [
                NavigationDestination(icon: const Icon(Icons.home_outlined), selectedIcon: const Icon(Icons.home_rounded), label: t('nav.accueil')),
                NavigationDestination(icon: const Icon(Icons.wb_cloudy_outlined), selectedIcon: const Icon(Icons.wb_cloudy_rounded), label: t('nav.saison')),
                NavigationDestination(icon: const Icon(Icons.water_drop_outlined), selectedIcon: const Icon(Icons.water_drop_rounded), label: t('nav.eau')),
                NavigationDestination(icon: const Icon(Icons.grass_outlined), selectedIcon: const Icon(Icons.grass_rounded), label: t('nav.rendement')),
                NavigationDestination(
                  icon: Badge(isLabelVisible: nbAlertes > 0, label: Text('$nbAlertes'), backgroundColor: C.alerte, child: const Icon(Icons.notifications_outlined)),
                  selectedIcon: Badge(isLabelVisible: nbAlertes > 0, label: Text('$nbAlertes'), backgroundColor: C.alerte, child: const Icon(Icons.notifications_rounded)),
                  label: t('nav.alertes'),
                ),
                if (admin)
                  NavigationDestination(icon: const Icon(Icons.insights_outlined), selectedIcon: const Icon(Icons.insights_rounded), label: t('nav.explication')),
              ],
            ),
          ),
        ]),
      ),
    );
  }
}

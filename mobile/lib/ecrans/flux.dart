// Flux en direct : dernières prévisions écrites par Spark Structured Streaming (gold/predictions), rafraîchies
// toutes les 5 s tant que l'écran est ouvert.
import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../api/modeles.dart';
import '../etat.dart';
import '../lieux.dart';
import '../theme.dart';
import '../widgets/communs.dart';
import '../widgets/decor.dart';

class EcranFlux extends ConsumerStatefulWidget {
  const EcranFlux({super.key});

  @override
  ConsumerState<EcranFlux> createState() => _EcranFluxState();
}

class _EcranFluxState extends ConsumerState<EcranFlux> {
  Timer? _minuteur;

  @override
  void initState() {
    super.initState();
    _minuteur = Timer.periodic(const Duration(seconds: 5), (_) {
      if (mounted && ref.read(ongletProvider) == 3) ref.invalidate(fluxProvider);
    });
  }

  @override
  void dispose() {
    _minuteur?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(trProvider);
    final langue = ref.watch(langueProvider);
    final v = ref.watch(fluxProvider);
    return RefreshIndicator(
      onRefresh: () => ref.refresh(fluxProvider.future),
      child: ListView(padding: EdgeInsets.zero, children: [
        EnTete(titre: t('flux.titre'), intro: t('flux.intro'), icone: Icons.sensors_rounded),
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 4, 16, 24),
          child: vueAsync(v, reessayer: () => ref.invalidate(fluxProvider), hauteur: 300, (EtatFlux f) {
            if (!f.actif) return Carte(child: Text(t('flux.inactif'), textAlign: TextAlign.center));
            return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Carte(
                child: Row(children: [
                  const Icon(Icons.storage_rounded, color: C.foret500),
                  const SizedBox(width: 10),
                  Expanded(child: Text('${t.nombre(f.previsions, decimales: 0)} ${t('flux.previsions')}',
                      style: Theme.of(context).textTheme.titleMedium)),
                  Text('${f.debut} → ${f.fin}', textDirection: TextDirection.ltr,
                      style: Theme.of(context).textTheme.bodySmall?.copyWith(color: C.texteDoux)),
                ]),
              ),
              const SizedBox(height: 14),
              Text(t('flux.dernieres'), style: Theme.of(context).textTheme.titleSmall),
              const SizedBox(height: 8),
              for (final p in f.dernieres)
                Padding(padding: const EdgeInsets.only(bottom: 10), child: _LignePrevision(p, langue: langue)),
            ]);
          }),
        ),
      ]),
    );
  }
}

class _LignePrevision extends ConsumerWidget {
  const _LignePrevision(this.p, {required this.langue});
  final Prevision p;
  final String langue;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(trProvider);
    final m2 = p.modele == 'M2';
    final unite = m2 ? 'm³/s' : 'Mm³';
    final risque = m2 ? t.pct(p.probabiliteCrue ?? 0) : '${t.nombre(p.tauxPct ?? 0, decimales: 0)} %';
    final alerte = m2 ? (p.probabiliteCrue ?? 0) >= 0.4 : (p.tauxPct ?? 100) < 30;
    return Carte(
      child: Row(children: [
        Icon(m2 ? Icons.water_rounded : Icons.water_drop_rounded, color: alerte ? C.alerte : C.eau500),
        const SizedBox(width: 12),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('${nomLieu(p.lieu, langue)} · ${p.modele}', style: const TextStyle(fontWeight: FontWeight.w700)),
            Text('${p.date} → ${p.datePrevue} · ${t(p.source == 'reel' ? 'flux.reel' : 'flux.simule')}',
                style: Theme.of(context).textTheme.bodySmall?.copyWith(color: C.texteDoux)),
          ]),
        ),
        Column(crossAxisAlignment: CrossAxisAlignment.end, children: [
          Text('${t.nombre(p.valeur, decimales: 2)} $unite', style: const TextStyle(fontWeight: FontWeight.w700)),
          Text(risque, style: TextStyle(color: alerte ? C.alerte : C.texteDoux, fontSize: 12)),
        ]),
      ]),
    );
  }
}

// Accueil : bonjour, quatre indicateurs du jour (touchez pour ouvrir l'onglet), carte de la région, dernières alertes.
import 'package:flutter/material.dart';
import 'package:flutter_animate/flutter_animate.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:latlong2/latlong.dart';

import '../api/modeles.dart';
import '../etat.dart';
import '../i18n.dart';
import '../lieux.dart';
import '../theme.dart';
import '../widgets/communs.dart';
import '../widgets/decor.dart';
import '../widgets/graphiques.dart';
import 'alertes.dart';
import 'reglages.dart';

class EcranAccueil extends ConsumerWidget {
  const EcranAccueil({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(trProvider);
    final session = ref.watch(sessionProvider);
    final catalogue = ref.watch(catalogueProvider);
    final maintenant = DateTime.now();
    final aujourdhui = '${maintenant.year}-${'${maintenant.month}'.padLeft(2, '0')}-${'${maintenant.day}'.padLeft(2, '0')}';

    return RefreshIndicator(
      onRefresh: () async {
        ref.invalidate(catalogueProvider);
        ref.invalidate(saisonProvider);
        ref.invalidate(debitProvider);
        ref.invalidate(barrageProvider);
        ref.invalidate(alertesProvider);
        await ref.read(catalogueProvider.future).catchError((_) => Catalogue({}));
      },
      child: ListView(padding: EdgeInsets.zero, children: [
        EnTete(
          titre: '${t('accueil.bonjour')}, ${t('role.${session?.role ?? 'agriculteur'}')} 🌱',
          intro: '${t.date(aujourdhui)} · ${t('accueil.intro')}',
          action: Padding(
            padding: const EdgeInsets.only(top: 2),
            child: Row(mainAxisSize: MainAxisSize.min, children: [
              const Logo(largeur: 58),
              IconButton(
                tooltip: t('nav.reglages'),
                onPressed: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const EcranReglages())),
                icon: const Icon(Icons.settings_rounded, color: Colors.white),
              ),
            ]),
          ),
        ),
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 4, 16, 24),
          child: vueAsync(
            catalogue,
            reessayer: () => ref.invalidate(catalogueProvider),
            hauteur: 320,
            (c) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              GridView.count(
                crossAxisCount: 2,
                shrinkWrap: true,
                physics: const NeverScrollableScrollPhysics(),
                mainAxisSpacing: 12,
                crossAxisSpacing: 12,
                childAspectRatio: 0.98,
                children: [
                  _KpiSaison(fin: c.saisons('agadir').$2),
                  _KpiCrue(fin: c.periodeDebit('ait_melloul').$2),
                  _KpiBarrage(fin: c.periodeBarrage('lalla_takerkoust').$2),
                  const _KpiAlertes(),
                ].indexed.map((e) => e.$2.animate(delay: (80 * e.$1).ms).fadeIn(duration: 400.ms).scale(begin: const Offset(0.94, 0.94))).toList(),
              ),
              const SizedBox(height: 16),
              Carte(
                titre: t('accueil.carte'),
                icone: Icons.map_rounded,
                ordre: 4,
                padding: const EdgeInsets.fromLTRB(18, 18, 18, 18),
                child: ClipRRect(borderRadius: BorderRadius.circular(16), child: SizedBox(height: 300, child: _CarteRegion(c))),
              ),
              const SizedBox(height: 16),
              Carte(
                titre: t('accueil.dernieresAlertes'),
                icone: Icons.notifications_active_rounded,
                ordre: 5,
                child: vueAsync(ref.watch(alertesProvider), reessayer: () => ref.invalidate(alertesProvider), (alertes) {
                  return Column(children: [
                    for (final a in alertes.take(3)) Padding(padding: const EdgeInsets.only(bottom: 10), child: LigneAlerte(a)),
                    Align(
                      alignment: AlignmentDirectional.centerEnd,
                      child: TextButton.icon(
                        onPressed: () => ref.read(ongletProvider.notifier).aller(4),
                        icon: Icon(t.rtl ? Icons.arrow_back_rounded : Icons.arrow_forward_rounded, size: 18),
                        label: Text(t('accueil.toutVoir')),
                      ),
                    ),
                  ]);
                }),
              ),
            ]),
          ),
        ),
      ]),
    );
  }
}

/// Tuile d'indicateur : titre, icône colorée, contenu ; la toucher ouvre l'onglet correspondant.
class _Kpi extends ConsumerWidget {
  const _Kpi({required this.titre, required this.icone, required this.couleur, required this.onglet, required this.child});
  final String titre;
  final IconData icone;
  final Color couleur;
  final int onglet;
  final Widget child;

  @override
  Widget build(BuildContext context, WidgetRef ref) => Material(
        color: Colors.white,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(22), side: const BorderSide(color: C.sable100)),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: () => ref.read(ongletProvider.notifier).aller(onglet),
          child: Container(
            padding: const EdgeInsets.all(14),
            decoration: BoxDecoration(
              gradient: LinearGradient(begin: Alignment.topLeft, end: Alignment.bottomRight, colors: [couleur.withValues(alpha: 0.10), Colors.white]),
            ),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Expanded(child: Text(titre, maxLines: 2, style: Theme.of(context).textTheme.labelMedium?.copyWith(color: C.texteDoux, fontWeight: FontWeight.w600))),
                Container(
                  padding: const EdgeInsets.all(7),
                  decoration: BoxDecoration(color: couleur, borderRadius: BorderRadius.circular(12)),
                  child: Icon(icone, color: Colors.white, size: 18),
                ),
              ]),
              const Spacer(),
              child,
            ]),
          ),
        ),
      );
}

class _KpiSaison extends ConsumerWidget {
  const _KpiSaison({required this.fin});
  final int fin;
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(trProvider);
    final v = ref.watch(saisonProvider(('agadir', fin, '03-01')));
    final classe = v.value?.classePrevue;
    return _Kpi(
      titre: t('accueil.kpiSaison'),
      icone: Icons.wb_cloudy_rounded,
      couleur: couleurClasse[classe] ?? C.ble500,
      onglet: 1,
      child: vueAsync(v, hauteur: 60, (s) {
        return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Icon(iconeClasse[s.classePrevue], color: couleurClasse[s.classePrevue], size: 30)
                .animate(onPlay: (c) => c.repeat(reverse: true))
                .rotate(begin: -0.03, end: 0.03, duration: 2.seconds),
            const SizedBox(width: 6),
            Flexible(child: Text(t('classe.${s.classePrevue}'), style: Theme.of(context).textTheme.headlineSmall)),
          ]),
          Text('${t.pct(s.probabilites[s.classePrevue]!)} · ${t('saison.saisonDe', {'a': s.saison, 'b': s.saison + 1})}',
              style: Theme.of(context).textTheme.bodySmall?.copyWith(color: C.texteDoux)),
        ]);
      }),
    );
  }
}

class _KpiCrue extends ConsumerWidget {
  const _KpiCrue({required this.fin});
  final String fin;
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(trProvider);
    final v = ref.watch(debitProvider(('ait_melloul', fin)));
    return _Kpi(
      titre: t('accueil.kpiCrue'),
      icone: Icons.water_rounded,
      couleur: v.value?.crue == true ? C.alerte : C.eau500,
      onglet: 2,
      child: vueAsync(v, hauteur: 60, (d) {
        return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(t.pct(d.probabiliteCrue), style: Theme.of(context).textTheme.headlineSmall?.copyWith(color: d.crue ? C.alerte : C.eau700)),
          Text(d.crue ? t('eau.crueOui') : t('eau.crueNon'), style: Theme.of(context).textTheme.bodySmall?.copyWith(color: C.texteDoux)),
        ]);
      }),
    );
  }
}

class _KpiBarrage extends ConsumerWidget {
  const _KpiBarrage({required this.fin});
  final String fin;
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(trProvider);
    final v = ref.watch(barrageProvider(('lalla_takerkoust', fin)));
    return _Kpi(
      titre: t('accueil.kpiBarrage'),
      icone: Icons.water_drop_rounded,
      couleur: C.foret600,
      onglet: 2,
      child: vueAsync(v, hauteur: 60, (b) {
        return Row(children: [
          Reservoir(taux: b.tauxJ7, largeur: 46, hauteur: 56, texte: false),
          const SizedBox(width: 10),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${b.tauxJ7.round()} %', style: Theme.of(context).textTheme.headlineSmall),
              Text('${t.nombre(b.reserveJ7)} Mm³', textDirection: TextDirection.ltr, style: Theme.of(context).textTheme.bodySmall?.copyWith(color: C.texteDoux)),
            ]),
          ),
        ]);
      }),
    );
  }
}

class _KpiAlertes extends ConsumerWidget {
  const _KpiAlertes();
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(trProvider);
    final v = ref.watch(alertesProvider);
    return _Kpi(
      titre: t('accueil.kpiAlertes'),
      icone: Icons.notifications_rounded,
      couleur: C.alerte,
      onglet: 4,
      child: vueAsync(v, hauteur: 60, (l) {
        final n = l.where((a) => a.niveau != 'info').length;
        return TweenAnimationBuilder<int>(
          tween: IntTween(begin: 0, end: n),
          duration: const Duration(milliseconds: 800),
          builder: (_, x, _) => Text('$x', style: Theme.of(context).textTheme.displaySmall?.copyWith(color: n > 0 ? C.alerte : C.foret700)),
        );
      }),
    );
  }
}

/// Carte OpenStreetMap : gouttes colorées selon la saison prévue, carrés pour les barrages.
class _CarteRegion extends ConsumerWidget {
  const _CarteRegion(this.c);
  final Catalogue c;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(trProvider);
    final marqueurs = <Marker>[];
    for (final MapEntry(key: cle, value: lieu) in stations.entries) {
      final s = ref.watch(saisonProvider((cle, c.saisons(cle).$2, '03-01'))).value;
      final couleur = couleurClasse[s?.classePrevue] ?? C.eau500;
      marqueurs.add(Marker(
        point: LatLng(lieu.lat, lieu.lon),
        width: 40,
        height: 40,
        alignment: Alignment.topCenter,
        child: GestureDetector(
          onTap: () => _fiche(context, ref, t, lieu.nomEn(t.langue), lieu.detailEn(t.langue),
              s == null ? null : '${t('classe.${s.classePrevue}')} · ${t.pct(s.probabilites[s.classePrevue]!)}', couleur, 1),
          child: Icon(Icons.location_on_rounded, color: couleur, size: 40, shadows: const [Shadow(blurRadius: 6, color: Color(0x55000000))])
              .animate(onPlay: (a) => a.repeat(reverse: true))
              .moveY(begin: 0, end: -4, duration: 1200.ms, curve: Curves.easeInOut),
        ),
      ));
    }
    for (final MapEntry(key: cle, value: lieu) in barrages.entries) {
      final b = ref.watch(barrageProvider((cle, c.periodeBarrage(cle).$2))).value;
      final couleur = b != null && b.tauxJ7 < 20 ? C.ble500 : C.foret700;
      marqueurs.add(Marker(
        point: LatLng(lieu.lat, lieu.lon),
        width: 46,
        height: 26,
        child: GestureDetector(
          onTap: () => _fiche(context, ref, t, lieu.nomEn(t.langue), lieu.detailEn(t.langue),
              b == null ? null : '${t('eau.remplissage')} ${b.tauxJ7.round()} % · ${t.nombre(b.reserveJ7)} Mm³', couleur, 2),
          child: Container(
            alignment: Alignment.center,
            decoration: BoxDecoration(color: couleur, borderRadius: BorderRadius.circular(8), border: Border.all(color: Colors.white, width: 2)),
            child: Text(b == null ? '…' : '${b.tauxJ7.round()}%', style: const TextStyle(color: Colors.white, fontSize: 10, fontWeight: FontWeight.w800)),
          ),
        ),
      ));
    }
    return FlutterMap(
      options: MapOptions(
        initialCameraFit: CameraFit.bounds(bounds: LatLngBounds(const LatLng(29.3, -10.0), const LatLng(31.6, -7.9)), padding: const EdgeInsets.all(20)),
        interactionOptions: const InteractionOptions(flags: InteractiveFlag.pinchZoom | InteractiveFlag.drag | InteractiveFlag.doubleTapZoom),
      ),
      children: [
        TileLayer(urlTemplate: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png', userAgentPackageName: 'ma.fellah360.fellah360'),
        MarkerLayer(markers: marqueurs),
        // ignore: deprecated_member_use
        const SimpleAttributionWidget(source: Text('OpenStreetMap')),
      ],
    );
  }

  void _fiche(BuildContext context, WidgetRef ref, Tr t, String nom, String detail, String? prevision, Color couleur, int onglet) {
    showModalBottomSheet<void>(
      context: context,
      showDragHandle: true,
      backgroundColor: Colors.white,
      builder: (ctx) => Padding(
        padding: const EdgeInsets.fromLTRB(24, 0, 24, 28),
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(nom, style: Theme.of(ctx).textTheme.headlineSmall),
          Text(detail, style: Theme.of(ctx).textTheme.bodyMedium?.copyWith(color: C.texteDoux)),
          if (prevision != null) ...[const SizedBox(height: 14), Pastille(prevision, couleur: couleur, icone: Icons.insights_rounded)],
          const SizedBox(height: 18),
          FilledButton(
            onPressed: () {
              Navigator.pop(ctx);
              ref.read(ongletProvider.notifier).aller(onglet);
            },
            child: Text(onglet == 1 ? t('nav.saison') : t('nav.eau')),
          ),
        ]),
      ),
    );
  }
}

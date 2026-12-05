// Explicabilité (admin seulement) : SHAP de chaque champion, servi par GET /explication.
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter_animate/flutter_animate.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../api/modeles.dart';
import '../etat.dart';
import '../i18n.dart';
import '../theme.dart';
import '../widgets/communs.dart';
import '../widgets/decor.dart';

const _sens = {
  'hausse': ('explication.hausse', Icons.north_east_rounded),
  'baisse': ('explication.baisse', Icons.south_east_rounded),
  'variable': ('explication.variable', Icons.shuffle_rounded),
  'categorie': ('explication.categorie', Icons.sell_outlined),
};

/// « pts » = points de probabilité : une prévision s'affiche en %, une contribution en points.
String _valeur(Tr t, double v, String unite, {bool signe = false}) {
  final n = t.nombre(v, decimales: unite == 'Mm³' ? 2 : 1);
  final s = signe && v > 0 ? '+' : '';
  return '$s$n ${unite == 'pts' ? (signe ? 'pts' : '%') : unite}';
}

class EcranExplication extends ConsumerStatefulWidget {
  const EcranExplication({super.key});
  @override
  ConsumerState<EcranExplication> createState() => _EcranExplicationState();
}

class _EcranExplicationState extends ConsumerState<EcranExplication> {
  String _choix = 'm1_saison';

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(trProvider);
    final v = ref.watch(explicationProvider);
    return RefreshIndicator(
      onRefresh: () => ref.refresh(explicationProvider.future),
      child: ListView(padding: EdgeInsets.zero, children: [
        EnTete(titre: t('explication.titre'), intro: t('explication.intro'), icone: Icons.insights_rounded),
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 4, 16, 96),
          child: vueAsync(v, reessayer: () => ref.invalidate(explicationProvider), hauteur: 300, (liste) {
            if (liste.isEmpty) return Carte(child: Text(t('explication.absente')));
            final e = liste.firstWhere((x) => x.modele.nom == _choix, orElse: () => liste.first);
            return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              ChoixHorizontal<String>(
                valeurs: [for (final x in liste) x.modele.nom],
                choisi: e.modele.nom,
                libelle: (nom) => t('modeles.$nom'),
                surChoix: (nom) => setState(() => _choix = nom),
              ),
              const SizedBox(height: 14),
              if (!e.disponible)
                Carte(child: Text(e.message ?? t('explication.absente')))
              else ...[
                _Importance(e, key: ValueKey('i${e.modele.nom}')),
                const SizedBox(height: 12),
                if (e.contributions.isNotEmpty) _Cascade(e, key: ValueKey('c${e.modele.nom}')),
                const SizedBox(height: 8),
                BlocAide(t('explication.aide')),
                if (e.avertissement != null)
                  Container(
                    padding: const EdgeInsets.all(14),
                    decoration: BoxDecoration(color: const Color(0xFFFFF7E8), borderRadius: BorderRadius.circular(16)),
                    child: Text(e.avertissement!, style: Theme.of(context).textTheme.bodySmall?.copyWith(color: C.attention, height: 1.45)),
                  ),
                const SizedBox(height: 8),
                Text('${e.modele.nom} v${e.modele.version} · ${e.methode ?? ''} · ${e.date ?? ''}',
                    textDirection: TextDirection.ltr, style: Theme.of(context).textTheme.bodySmall?.copyWith(color: C.texteDoux)),
              ],
            ]);
          }),
        ),
      ]),
    );
  }
}

class _Importance extends ConsumerWidget {
  const _Importance(this.e, {super.key});
  final Explication e;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(trProvider);
    final txt = Theme.of(context).textTheme;
    final variables = e.variables.take(8).toList();
    final max = variables.map((v) => v.partPct).fold<double>(1, math.max);
    return Carte(
      titre: t('explication.importance'),
      sousTitre: '${t('explication.cible', {'cible': e.cible ?? ''})}\n${t('explication.importanceIntro', {'n': e.n ?? 0})}',
      icone: Icons.bar_chart_rounded,
      child: Column(children: [
        for (final (i, v) in variables.indexed)
          Padding(
            padding: const EdgeInsets.only(bottom: 12),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(children: [
                Expanded(child: Text(v.libelle, style: txt.bodyMedium?.copyWith(fontWeight: FontWeight.w600))),
                Text('${t.nombre(v.partPct)} %', style: txt.bodyMedium?.copyWith(fontWeight: FontWeight.w700)),
              ]),
              const SizedBox(height: 5),
              ClipRRect(
                borderRadius: BorderRadius.circular(6),
                child: Stack(children: [
                  Container(height: 9, color: C.sable100),
                  FractionallySizedBox(widthFactor: v.partPct / max, child: Container(height: 9, color: C.foret600))
                      .animate(delay: (40 * i).ms)
                      .scaleX(begin: 0, alignment: t.rtl ? Alignment.centerRight : Alignment.centerLeft, duration: 450.ms, curve: Curves.easeOutCubic),
                ]),
              ),
              const SizedBox(height: 3),
              Row(children: [
                Icon(_sens[v.sens]!.$2, size: 13, color: C.texteDoux),
                const SizedBox(width: 4),
                Text(t(_sens[v.sens]!.$1), style: txt.bodySmall?.copyWith(color: C.texteDoux)),
              ]),
            ]),
          ),
      ]),
    );
  }
}

class _Cascade extends ConsumerWidget {
  const _Cascade(this.e, {super.key});
  final Explication e;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(trProvider);
    final txt = Theme.of(context).textTheme;
    final moyenne = e.exempleMoyenne!, prevue = e.exemplePrevue!;
    final debuts = <double>[];
    var cumul = moyenne;
    for (final c in e.contributions) {
      debuts.add(cumul);
      cumul += c.contribution;
    }
    final bornes = [moyenne, prevue, for (final (i, c) in e.contributions.indexed) ...[debuts[i], debuts[i] + c.contribution]];
    final bas = bornes.reduce(math.min), haut = bornes.reduce(math.max);
    final marge = (haut - bas) * 0.08 == 0 ? 1.0 : (haut - bas) * 0.08;
    final min = bas - marge, etendue = haut + marge - min;

    Widget total(String libelle, double v) => Container(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
          decoration: BoxDecoration(color: C.sable50, borderRadius: BorderRadius.circular(12)),
          child: Row(children: [
            Expanded(child: Text(libelle, style: txt.bodyMedium?.copyWith(fontWeight: FontWeight.w700))),
            Text(_valeur(t, v, e.unite), textDirection: TextDirection.ltr, style: txt.bodyMedium?.copyWith(fontWeight: FontWeight.w800)),
          ]),
        );

    return Carte(
      titre: t('explication.exemple'),
      sousTitre: e.exempleDescription,
      icone: Icons.waterfall_chart_rounded,
      ordre: 1,
      child: Column(children: [
        total(t('explication.moyenne'), moyenne),
        const SizedBox(height: 8),
        for (final (i, c) in e.contributions.indexed)
          Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(children: [
                Expanded(
                  child: Text(
                    c.valeur == null ? c.libelle : '${c.libelle} · ${t('explication.valeur', {'v': c.valeur is num ? t.nombre(c.valeur as num, decimales: 2) : '${c.valeur}'})}',
                    style: txt.bodySmall?.copyWith(fontWeight: FontWeight.w600),
                  ),
                ),
                Text(_valeur(t, c.contribution, e.unite, signe: true),
                    textDirection: TextDirection.ltr,
                    style: txt.bodySmall?.copyWith(fontWeight: FontWeight.w800, color: c.contribution >= 0 ? C.eau700 : C.attention)),
              ]),
              const SizedBox(height: 4),
              Directionality(
                textDirection: TextDirection.ltr,
                child: LayoutBuilder(builder: (context, b) {
                  final x0 = (math.min(debuts[i], debuts[i] + c.contribution) - min) / etendue * b.maxWidth;
                  final l = math.max(c.contribution.abs() / etendue * b.maxWidth, 3.0);
                  return Container(
                    height: 12,
                    decoration: BoxDecoration(color: C.sable50, borderRadius: BorderRadius.circular(4)),
                    child: Stack(children: [
                      Positioned(
                        left: x0,
                        width: l,
                        top: 0,
                        bottom: 0,
                        child: Container(
                          decoration: BoxDecoration(color: c.contribution >= 0 ? C.eau500 : C.ble500, borderRadius: BorderRadius.circular(4)),
                        ).animate(delay: (50 * i).ms).fadeIn(duration: 350.ms),
                      ),
                    ]),
                  );
                }),
              ),
            ]),
          ),
        total(t('explication.prevue'), prevue),
      ]),
    );
  }
}

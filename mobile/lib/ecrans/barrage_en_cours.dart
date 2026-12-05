// Réserve d'un barrage à la fin d'un mois de la saison 2026-2027 (M4) : prévisions à 7 jours enchaînées depuis la
// dernière réserve publiée, avec le climat observé puis trois scénarios (années analogues sèche, normale, humide).
// API : POST /predict/barrages/saison-en-cours. Appelé par ecrans/eau.dart (onglet Barrages, « Ma saison 2026-2027 »).
import 'dart:math' as math;

import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:flutter_animate/flutter_animate.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../api/modeles.dart';
import '../etat.dart';
import '../i18n.dart';
import '../theme.dart';
import '../widgets/communs.dart';
import '../widgets/graphiques.dart';
import 'saison_en_cours.dart' show Avertissement, nomScenario, stylesScenario;

/// Mois de la saison 2026-2027, dans l'ordre : septembre 2026 → août 2027.
const moisSaison = [9, 10, 11, 12, 1, 2, 3, 4, 5, 6, 7, 8];

/// « janvier 2027 ».
String nomMois(int m, Tr t) => '${t.mois(m)} ${m >= 9 ? 2026 : 2027}';

/// Mois courant s'il est dans la saison 2026-2027, sinon le plus proche.
int moisParDefaut([DateTime? aujourdhui]) {
  final d = aujourdhui ?? DateTime.now();
  if (d.year < 2026 || (d.year == 2026 && d.month < 9)) return 9;
  if (d.year > 2027 || (d.year == 2027 && d.month > 8)) return 8;
  return d.month;
}

class BarrageEnCours extends ConsumerWidget {
  const BarrageEnCours({super.key, required this.barrage, required this.mois, required this.surMois});
  final String barrage;
  final int mois;
  final ValueChanged<int> surMois;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(trProvider);
    final txt = Theme.of(context).textTheme;
    final cle = (barrage, mois);
    final prevision = ref.watch(barrageEnCoursProvider(cle));
    void reessayer() => ref.invalidate(barrageEnCoursProvider(cle));
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(t('eau.mois'), style: txt.labelLarge?.copyWith(color: C.texteDoux)),
        const SizedBox(height: 8),
        ChoixHorizontal<int>(valeurs: moisSaison, choisi: mois, icone: (_) => Icons.calendar_month_rounded, libelle: (m) => nomMois(m, t), surChoix: surMois),
        const SizedBox(height: 16),
        vueAsync(prevision, hauteur: 300, reessayer: reessayer, (r) {
          final observe = r.etat == 'observe';
          final principal = r.scenarios.firstWhere((s) => s.scenario == 'normale', orElse: () => r.scenarios.first);
          return Carte(
            key: ValueKey(cle),
            titre: observe ? t('eau.reserveReelleFinMois', {'m': nomMois(r.mois, t)}) : t('eau.reserveFinMois', {'m': nomMois(r.mois, t)}),
            sousTitre: t('eau.derniereReserve', {'v': t.nombre(r.derniereReserve.reserve), 'd': t.date(r.derniereReserve.date)}),
            icone: Icons.water_rounded,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Row(
                  children: [
                    Reservoir(taux: principal.taux, largeur: 100, hauteur: 128),
                    const SizedBox(width: 16),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Pastille(
                            observe ? t('projection.toutObserve') : t('projection.observeEtScenarios'),
                            couleur: observe ? C.foret700 : C.ble600,
                            icone: observe ? Icons.check_circle_rounded : Icons.call_split_rounded,
                          ),
                          const SizedBox(height: 8),
                          Text(
                            '${t.nombre(principal.reserve)} Mm³',
                            textDirection: TextDirection.ltr,
                            style: txt.headlineMedium?.copyWith(color: C.eau700, fontWeight: FontWeight.w800),
                          ),
                          if (!observe)
                            Text(
                              '${t('commun.fourchette')} : ${t.nombre(principal.bas)} – ${t.nombre(principal.haut)}',
                              style: txt.bodySmall?.copyWith(color: C.texteDoux),
                            ),
                          Text('${t('eau.capacite')} : ${t.nombre(r.capacite)} Mm³', style: txt.bodySmall?.copyWith(color: C.texteDoux)),
                        ],
                      ),
                    ),
                  ],
                ),
                if (!observe) ...[
                  const SizedBox(height: 14),
                  for (final (i, s) in r.scenarios.indexed) ...[
                    _TuileScenario(
                      s: s,
                      r: r,
                      t: t,
                    ).animate(key: ValueKey('${r.barrage}-${r.mois}-${s.scenario}')).fadeIn(delay: (80 * i).ms).slideX(begin: 0.1),
                    const SizedBox(height: 8),
                  ],
                ],
                PiedModele(r.modele, pourquoi: r.pourquoi),
              ],
            ),
          );
        }),
        const SizedBox(height: 16),
        Carte(
          titre: t('eau.trajectoire', {'m': nomMois(mois, t)}),
          sousTitre: t('eau.trajectoireIntro'),
          icone: Icons.show_chart_rounded,
          ordre: 1,
          child: vueAsync(prevision, hauteur: 220, reessayer: reessayer, (r) {
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                _Trajectoires(r: r, t: t),
                const SizedBox(height: 10),
                Legende([for (final s in r.scenarios) (stylesScenario[s.scenario]!.$2, nomScenario(s.scenario, t))]),
                const SizedBox(height: 10),
                Avertissement(r.avertissement),
                BlocAide(t('eau.aideEnCours')),
              ],
            );
          }),
        ),
      ],
    );
  }
}

class _TuileScenario extends StatelessWidget {
  const _TuileScenario({required this.s, required this.r, required this.t});
  final ScenarioBarrage s;
  final ReponseBarrageEnCours r;
  final Tr t;

  @override
  Widget build(BuildContext context) {
    final txt = Theme.of(context).textTheme;
    final (icone, couleur) = stylesScenario[s.scenario] ?? stylesScenario['normale']!;
    final ecart = s.reserve - r.derniereReserve.reserve;
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: couleur.withValues(alpha: 0.3)),
      ),
      child: Row(
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Pastille(nomScenario(s.scenario, t), couleur: couleur, icone: icone),
                const SizedBox(height: 4),
                Text(
                  [
                    if (s.anneeAnalogue != null) t('projection.commeEn', {'a': s.anneeAnalogue!, 'b': s.anneeAnalogue! + 1}),
                    if (s.pluie != null) t('eau.pluieApres', {'d': t.date(r.derniereReserve.date, court: true), 'v': t.nombre(s.pluie!, decimales: 0)}),
                  ].join(' · '),
                  style: txt.labelSmall?.copyWith(color: C.texteDoux),
                ),
              ],
            ),
          ),
          Column(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              Text(
                '${t.nombre(s.reserve)} Mm³',
                textDirection: TextDirection.ltr,
                style: txt.titleMedium?.copyWith(fontWeight: FontWeight.w800),
              ),
              Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Icon(ecart >= 0 ? Icons.trending_up_rounded : Icons.trending_down_rounded, size: 16, color: ecart >= 0 ? C.foret600 : C.attention),
                  const SizedBox(width: 4),
                  Text(
                    '${t.nombre(s.taux, decimales: 0)} % · ${ecart >= 0 ? '+' : ''}${t.nombre(ecart)}',
                    textDirection: TextDirection.ltr,
                    style: txt.labelSmall?.copyWith(color: C.texteDoux),
                  ),
                ],
              ),
            ],
          ),
        ],
      ),
    );
  }
}

/// Une courbe par scénario, de 7 en 7 jours, et la capacité du barrage en pointillés.
class _Trajectoires extends StatelessWidget {
  const _Trajectoires({required this.r, required this.t});
  final ReponseBarrageEnCours r;
  final Tr t;

  @override
  Widget build(BuildContext context) {
    final origine = DateTime.parse(r.derniereReserve.date);
    double x(String date) => DateTime.parse(date).difference(origine).inDays.toDouble();
    final dates = {
      for (final s in r.scenarios)
        for (final p in s.trajectoire) p.date,
    }.toList()..sort();
    final maxX = dates.isEmpty ? 7.0 : math.max(7.0, x(dates.last));
    final pas = math.max(7.0, (maxX / 4 / 7).ceil() * 7.0);
    return Directionality(
      textDirection: TextDirection.ltr,
      child: SizedBox(
        height: 220,
        child: LineChart(
          LineChartData(
            minX: math.min(0, dates.isEmpty ? 0 : x(dates.first)),
            maxX: maxX,
            minY: 0,
            maxY: (r.capacite * 1.08).ceilToDouble(),
            gridData: FlGridData(drawVerticalLine: false, getDrawingHorizontalLine: (_) => const FlLine(color: C.sable100, strokeWidth: 1)),
            borderData: FlBorderData(show: false),
            extraLinesData: ExtraLinesData(
              horizontalLines: [
                HorizontalLine(
                  y: r.capacite,
                  color: C.eau600,
                  strokeWidth: 1.5,
                  dashArray: [4, 4],
                  label: HorizontalLineLabel(
                    show: true,
                    alignment: Alignment.topRight,
                    style: const TextStyle(fontSize: 10, color: C.eau600, fontWeight: FontWeight.w600),
                    labelResolver: (_) => t('eau.capacite'),
                  ),
                ),
              ],
            ),
            titlesData: FlTitlesData(
              topTitles: const AxisTitles(),
              rightTitles: const AxisTitles(),
              leftTitles: AxisTitles(
                sideTitles: SideTitles(
                  showTitles: true,
                  reservedSize: 34,
                  getTitlesWidget: (v, meta) => SideTitleWidget(
                    meta: meta,
                    child: Text(meta.formattedValue, style: const TextStyle(fontSize: 10, color: C.texteDoux)),
                  ),
                ),
              ),
              bottomTitles: AxisTitles(
                sideTitles: SideTitles(
                  showTitles: true,
                  reservedSize: 24,
                  interval: pas,
                  getTitlesWidget: (v, meta) {
                    final d = origine.add(Duration(days: v.round()));
                    return SideTitleWidget(
                      meta: meta,
                      child: Text('${d.day}/${d.month}', style: const TextStyle(fontSize: 10, color: C.texteDoux)),
                    );
                  },
                ),
              ),
            ),
            lineBarsData: [
              for (final s in r.scenarios)
                LineChartBarData(
                  spots: [for (final p in s.trajectoire) FlSpot(x(p.date), p.reserve)],
                  isCurved: true,
                  preventCurveOverShooting: true,
                  color: stylesScenario[s.scenario]!.$2,
                  barWidth: 2.5,
                  dotData: const FlDotData(show: false),
                ),
            ],
            lineTouchData: LineTouchData(
              touchTooltipData: LineTouchTooltipData(
                getTooltipColor: (_) => C.foret900,
                getTooltipItems: (spots) => [
                  for (final s in spots)
                    LineTooltipItem(
                      '${nomScenario(r.scenarios[s.barIndex].scenario, t)} · ${t.nombre(s.y)} Mm³',
                      const TextStyle(color: Colors.white, fontSize: 11, fontWeight: FontWeight.w600),
                    ),
                ],
              ),
            ),
          ),
          duration: const Duration(milliseconds: 500),
        ),
      ),
    );
  }
}

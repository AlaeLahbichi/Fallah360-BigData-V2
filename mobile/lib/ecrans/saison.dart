// Saison de pluie (M1) : « Ma saison 2026-2027 » (pluie observée + scénarios, voir saison_en_cours.dart) ou saisons
// passées : station, saison et date de la prévision ; résultat, « Pourquoi ? » et historique.
import 'package:flutter/material.dart';
import 'package:flutter_animate/flutter_animate.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../api/modeles.dart';
import '../etat.dart';
import '../i18n.dart';
import '../lieux.dart';
import '../theme.dart';
import '../widgets/communs.dart';
import '../widgets/decor.dart';
import '../widgets/graphiques.dart';
import 'saison_en_cours.dart';

class EcranSaison extends ConsumerStatefulWidget {
  const EcranSaison({super.key});
  @override
  ConsumerState<EcranSaison> createState() => _EcranSaisonState();
}

class _EcranSaisonState extends ConsumerState<EcranSaison> {
  String _station = 'agadir';
  int? _saison; // null : la dernière saison disponible
  String _date = '03-01';
  bool _enCours = true;

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(trProvider);
    final catalogue = ref.watch(catalogueProvider);
    return RefreshIndicator(
      onRefresh: () async {
        ref.invalidate(saisonProvider);
        ref.invalidate(historiqueSaisonProvider);
        ref.invalidate(saisonEnCoursProvider);
      },
      child: ListView(
        padding: EdgeInsets.zero,
        children: [
          EnTete(
            titre: t('saison.titre'),
            intro: t('saison.intro'),
            icone: Icons.wb_cloudy_rounded,
            bas: ChoixHorizontal<String>(
              valeurs: stations.keys.toList(),
              choisi: _station,
              clair: true,
              icone: (_) => Icons.location_on_rounded,
              libelle: (s) => nomLieu(s, t.langue),
              surChoix: (s) => setState(() => _station = s),
            ),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 4, 16, 0),
            child: SegmentedButton<bool>(
              segments: [
                ButtonSegment(value: true, icon: const Icon(Icons.event_available_rounded), label: Text(t('projection.modeEnCours'))),
                ButtonSegment(value: false, icon: const Icon(Icons.history_rounded), label: Text(t('projection.modePassees'))),
              ],
              selected: {_enCours},
              onSelectionChanged: (v) => setState(() => _enCours = v.first),
            ),
          ),
          if (_enCours)
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 14, 16, 24),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text(t('saison.dateDecision'), style: Theme.of(context).textTheme.labelLarge?.copyWith(color: C.texteDoux)),
                  const SizedBox(height: 8),
                  ChoixHorizontal<String>(
                    valeurs: datesDecision,
                    choisi: _date,
                    libelle: (d) => dateDecisionSaison(d, t),
                    icone: (_) => Icons.event_rounded,
                    surChoix: (d) => setState(() => _date = d),
                  ),
                  const SizedBox(height: 16),
                  SaisonEnCours(station: _station, date: _date),
                ],
              ),
            )
          else
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 14, 16, 24),
              child: vueAsync(catalogue, reessayer: () => ref.invalidate(catalogueProvider), hauteur: 300, (c) {
                final (debut, fin) = c.saisons(_station);
                final saison = (_saison ?? fin).clamp(debut, fin);
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    SelecteurPas(
                      libelle: t('saison.saisonDe', {'a': saison, 'b': saison + 1}),
                      precedent: saison > debut ? () => setState(() => _saison = saison - 1) : null,
                      suivant: saison < fin ? () => setState(() => _saison = saison + 1) : null,
                    ),
                    const SizedBox(height: 12),
                    Text(t('saison.dateDecision'), style: Theme.of(context).textTheme.labelLarge?.copyWith(color: C.texteDoux)),
                    const SizedBox(height: 8),
                    ChoixHorizontal<String>(
                      valeurs: datesDecision,
                      choisi: _date,
                      libelle: t.dateDecision,
                      icone: (_) => Icons.event_rounded,
                      surChoix: (d) => setState(() => _date = d),
                    ),
                    const SizedBox(height: 16),
                    _Resultat(cle: (_station, saison, _date)),
                    const SizedBox(height: 16),
                    Carte(
                      titre: t('saison.historique'),
                      sousTitre: '${nomLieu(_station, t.langue)} · ${t.dateDecision(_date)}',
                      icone: Icons.history_rounded,
                      ordre: 2,
                      child: vueAsync(
                        ref.watch(historiqueSaisonProvider((_station, _date))),
                        hauteur: 170,
                        reessayer: () => ref.invalidate(historiqueSaisonProvider((_station, _date))),
                        (l) => Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            HistoriqueSaison(donnees: l),
                            const SizedBox(height: 12),
                            Legende([
                              for (final c in ['seche', 'normale', 'humide']) (couleurClasse[c]!, t('classe.$c')),
                            ]),
                            const SizedBox(height: 4),
                            BlocAide(t('saison.historiqueIntro')),
                          ],
                        ),
                      ),
                    ),
                  ],
                );
              }),
            ),
        ],
      ),
    );
  }
}

class _Resultat extends ConsumerWidget {
  const _Resultat({required this.cle});
  final (String, int, String) cle;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(trProvider);
    final v = ref.watch(saisonProvider(cle));
    return vueAsync(v, hauteur: 260, reessayer: () => ref.invalidate(saisonProvider(cle)), (s) {
      final c = s.classePrevue;
      final txt = Theme.of(context).textTheme;
      return Carte(
        key: ValueKey(cle),
        couleur: fondClasse[c],
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(t('saison.resultat'), style: txt.labelLarge?.copyWith(color: C.texteDoux)),
                      const SizedBox(height: 4),
                      Text(t('classe.$c'), style: txt.displaySmall?.copyWith(color: couleurClasse[c], fontSize: 38)),
                      Text(
                        '${nomLieu(s.station, t.langue)} · ${t('saison.saisonDe', {'a': s.saison, 'b': s.saison + 1})}',
                        style: txt.bodySmall?.copyWith(color: C.texteDoux),
                      ),
                    ],
                  ),
                ),
                Container(
                      padding: const EdgeInsets.all(14),
                      decoration: BoxDecoration(
                        color: Colors.white,
                        shape: BoxShape.circle,
                        boxShadow: [BoxShadow(color: couleurClasse[c]!.withValues(alpha: 0.25), blurRadius: 20)],
                      ),
                      child: Icon(iconeClasse[c], size: 52, color: couleurClasse[c]),
                    )
                    .animate(key: ValueKey(c))
                    .scale(begin: const Offset(0.6, 0.6), curve: Curves.elasticOut, duration: 900.ms)
                    .then()
                    .animate(onPlay: (a) => a.repeat(reverse: true))
                    .moveY(begin: 0, end: -5, duration: 1600.ms, curve: Curves.easeInOut),
              ],
            ),
            if (s.classeObservee != null) ...[
              const SizedBox(height: 10),
              Align(
                alignment: AlignmentDirectional.centerStart,
                child: Pastille(
                  '${t('commun.observe')} : ${t('classe.${s.classeObservee}')}',
                  couleur: couleurClasse[s.classeObservee]!,
                  icone: Icons.check_circle_rounded,
                ),
              ),
            ],
            const SizedBox(height: 16),
            Text(t('saison.probabilites'), style: txt.titleSmall?.copyWith(fontWeight: FontWeight.w700)),
            const SizedBox(height: 6),
            BarresProbabilites(p: s.probabilites, prevue: c, t: t),
            const SizedBox(height: 8),
            OutlinedButton.icon(
              onPressed: () => _pourquoi(context, t, s),
              icon: const Icon(Icons.lightbulb_outline_rounded),
              label: Text(t('commun.pourquoi')),
              style: OutlinedButton.styleFrom(
                minimumSize: const Size.fromHeight(46),
                shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
              ),
            ),
            PiedModele(s.modele, pourquoi: s.pourquoi),
          ],
        ),
      );
    });
  }

  void _pourquoi(BuildContext context, Tr t, ReponseSaison s) {
    final tri = s.probabilites.entries.toList()..sort((a, b) => b.value.compareTo(a.value));
    final txt = Theme.of(context).textTheme;
    showModalBottomSheet<void>(
      context: context,
      showDragHandle: true,
      backgroundColor: Colors.white,
      builder: (ctx) => Padding(
        padding: const EdgeInsets.fromLTRB(24, 0, 24, 28),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(Icons.lightbulb_rounded, color: C.ble500),
                const SizedBox(width: 8),
                Text(t('commun.pourquoi'), style: txt.headlineSmall),
              ],
            ),
            const SizedBox(height: 14),
            Text(t('saison.pourquoi1', {'p': t.pct(tri[0].value), 'c': t('classe.${tri[0].key}').toLowerCase()}), style: txt.bodyLarge),
            const SizedBox(height: 6),
            Text(t('saison.pourquoi2', {'p2': t.pct(tri[1].value), 'c2': t('classe.${tri[1].key}').toLowerCase()}), style: txt.bodyLarge),
            if (s.classeObservee != null) ...[
              const SizedBox(height: 6),
              Text(t('saison.pourquoiObs', {'c': t('classe.${s.classeObservee}').toLowerCase()}), style: txt.bodyLarge?.copyWith(fontWeight: FontWeight.w600)),
            ],
            const SizedBox(height: 14),
            Container(
              padding: const EdgeInsets.all(14),
              decoration: BoxDecoration(color: C.eau50, borderRadius: BorderRadius.circular(14)),
              child: Text(t('saison.aide'), style: txt.bodyMedium?.copyWith(height: 1.5, color: C.eau800)),
            ),
          ],
        ),
      ),
    );
  }
}

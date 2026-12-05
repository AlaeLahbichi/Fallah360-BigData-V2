// Saison de pluie 2026-2027 (M1) à une date de décision : pluie déjà tombée (NASA POWER), puis, si la date est encore
// à venir, trois scénarios pour les jours qui manquent (années analogues sèche, normale, humide).
// API : POST /predict/saison/saison-en-cours. Appelé par ecrans/saison.dart (mode « Ma saison 2026-2027 »).
import 'package:flutter/material.dart';
import 'package:flutter_animate/flutter_animate.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../api/modeles.dart';
import '../etat.dart';
import '../i18n.dart';
import '../theme.dart';
import '../widgets/communs.dart';
import '../widgets/graphiques.dart';

/// Icône et couleur de chaque scénario (partagées avec l'écran des barrages).
const stylesScenario = {
  'observe': (Icons.satellite_alt_rounded, C.foret700),
  'seche': (Icons.wb_sunny_rounded, C.ble600),
  'normale': (Icons.wb_cloudy_rounded, C.foret600),
  'humide': (Icons.water_drop_rounded, C.eau600),
};

String nomScenario(String s, Tr t) => s == 'observe' ? t('projection.meteoObservee') : t('rendement.$s');

/// « 1er mars 2027 » : la date de décision dans la saison 2026-2027.
String dateDecisionSaison(String mmjj, Tr t) => '${t.dateDecision(mmjj)} ${mmjj.compareTo('09') < 0 ? 2027 : 2026}';

/// Avertissement de l'API, sur fond ambre.
class Avertissement extends StatelessWidget {
  const Avertissement(this.texte, {super.key});
  final String texte;
  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.all(12),
    decoration: BoxDecoration(color: const Color(0xFFFFF7E8), borderRadius: BorderRadius.circular(14)),
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Icon(Icons.warning_amber_rounded, color: C.attention, size: 20),
        const SizedBox(width: 8),
        Expanded(
          child: Text(texte, style: Theme.of(context).textTheme.bodySmall?.copyWith(color: const Color(0xFF7A3A06), height: 1.4)),
        ),
      ],
    ),
  );
}

class SaisonEnCours extends ConsumerWidget {
  const SaisonEnCours({super.key, required this.station, required this.date});
  final String station, date;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(trProvider);
    final cle = (station, date);
    final prevision = ref.watch(saisonEnCoursProvider(cle));
    void reessayer() => ref.invalidate(saisonEnCoursProvider(cle));
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Carte(
          titre: t('projection.pluieDepuis'),
          sousTitre: t('saison.saisonDe', {'a': 2026, 'b': 2027}),
          icone: Icons.water_drop_rounded,
          child: vueAsync(
            prevision,
            hauteur: 200,
            reessayer: reessayer,
            (r) => _Pluie(r: r, t: t),
          ),
        ),
        const SizedBox(height: 14),
        Carte(
          titre: prevision.value?.etat == 'observe' ? t('saison.resultat') : t('projection.scenarios'),
          sousTitre: t('saison.enCoursIntro'),
          icone: Icons.cloud_queue_rounded,
          ordre: 1,
          child: vueAsync(prevision, hauteur: 320, reessayer: reessayer, (r) {
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                for (final (i, s) in r.scenarios.indexed) ...[
                  _CarteScenario(
                    s: s,
                    t: t,
                    date: dateDecisionSaison(r.dateDecision, t),
                  ).animate(key: ValueKey('${r.station}-${r.dateDecision}-${s.scenario}')).fadeIn(delay: (90 * i).ms).slideY(begin: 0.15),
                  const SizedBox(height: 10),
                ],
                Avertissement(r.avertissement),
                BlocAide(t('saison.aideEnCours')),
                PiedModele(r.modele, pourquoi: r.pourquoi),
              ],
            );
          }),
        ),
      ],
    );
  }
}

class _Pluie extends StatelessWidget {
  const _Pluie({required this.r, required this.t});
  final ReponseSaisonEnCours r;
  final Tr t;

  @override
  Widget build(BuildContext context) {
    final txt = Theme.of(context).textTheme;
    final obs = r.pluieObservee, normale = r.pluieNormaleADate;
    final part = obs != null && normale != null && normale > 0 ? obs / normale : null;
    final couleurPart = part == null ? C.texteDoux : (part < 0.8 ? C.attention : (part > 1.2 ? C.eau700 : C.foret700));
    final toutObserve = r.etat == 'observe';
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Wrap(
          spacing: 8,
          runSpacing: 6,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Pastille(
              toutObserve ? t('projection.toutObserve') : t('projection.observeEtScenarios'),
              couleur: toutObserve ? C.foret700 : C.ble600,
              icone: toutObserve ? Icons.satellite_alt_rounded : Icons.call_split_rounded,
            ),
            Text(dateDecisionSaison(r.dateDecision, t), style: txt.labelMedium?.copyWith(color: C.texteDoux)),
          ],
        ),
        const SizedBox(height: 12),
        if (obs != null) ...[
          TweenAnimationBuilder<double>(
            tween: Tween(begin: 0, end: obs),
            duration: const Duration(milliseconds: 900),
            curve: Curves.easeOutCubic,
            builder: (_, v, _) => Text('${t.nombre(v, decimales: 0)} mm', style: txt.displaySmall?.copyWith(color: C.eau700, fontSize: 36)),
          ),
          if (part != null)
            Text(
              t('rendement.pluieVsNormale', {'p': t.pct(part), 'n': t.nombre(normale!, decimales: 0)}),
              style: txt.bodyMedium?.copyWith(color: couleurPart, fontWeight: FontWeight.w600),
            ),
          if (r.observeJusquAu != null) ...[
            const SizedBox(height: 6),
            Text(t('projection.observeJusqu', {'d': t.date(r.observeJusquAu!)}), style: txt.labelSmall?.copyWith(color: C.texteDoux)),
          ],
        ] else
          Text(t('projection.sansObservation'), style: txt.bodyMedium?.copyWith(color: C.texteDoux)),
        const SizedBox(height: 6),
        Text(
          t('projection.estimation', {'f': t.nombre(r.facteurSol, decimales: 2), 's': t.nombre(r.seuilJourPluie)}),
          style: txt.labelSmall?.copyWith(color: C.texteDoux),
        ),
      ],
    );
  }
}

class _CarteScenario extends StatelessWidget {
  const _CarteScenario({required this.s, required this.t, required this.date});
  final ScenarioSaison s;
  final Tr t;
  final String date;

  @override
  Widget build(BuildContext context) {
    final txt = Theme.of(context).textTheme;
    final (icone, couleur) = stylesScenario[s.scenario] ?? stylesScenario['normale']!;
    final c = s.classePrevue;
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        gradient: LinearGradient(begin: Alignment.topCenter, end: Alignment.bottomCenter, colors: [fondClasse[c]!, Colors.white]),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: couleur.withValues(alpha: 0.3)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Pastille(nomScenario(s.scenario, t), couleur: couleur, icone: icone),
              const Spacer(),
              if (s.anneeAnalogue != null)
                Text(t('projection.commeEn', {'a': s.anneeAnalogue!, 'b': s.anneeAnalogue! + 1}), style: txt.labelSmall?.copyWith(color: C.texteDoux)),
            ],
          ),
          const SizedBox(height: 10),
          Row(
            children: [
              Container(
                padding: const EdgeInsets.all(10),
                decoration: const BoxDecoration(color: Colors.white, shape: BoxShape.circle),
                child: Icon(iconeClasse[c], size: 32, color: couleurClasse[c]),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      t('classe.$c'),
                      style: txt.headlineSmall?.copyWith(color: couleurClasse[c], fontWeight: FontWeight.w800),
                    ),
                    Text(t.pct(s.probabilites[c] ?? 0), style: txt.bodyMedium?.copyWith(color: C.texteDoux)),
                  ],
                ),
              ),
            ],
          ),
          const SizedBox(height: 6),
          BarresProbabilites(p: s.probabilites, prevue: c, t: t),
          Text(t('projection.pluieRetenue', {'d': date, 'v': t.nombre(s.cumulNasa, decimales: 0)}), style: txt.labelSmall?.copyWith(color: C.texteDoux)),
        ],
      ),
    );
  }
}

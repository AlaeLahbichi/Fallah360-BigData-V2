// Eau : débit des oueds et risque de crue demain (M2) ; barrages (M4) : réserve fin de mois de la saison 2026-2027
// (voir barrage_en_cours.dart) ou réserve à 7 jours sur les dates passées.
import 'package:flutter/material.dart';
import 'package:flutter_animate/flutter_animate.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../etat.dart';
import '../i18n.dart';
import '../lieux.dart';
import '../theme.dart';
import '../widgets/communs.dart';
import '../widgets/decor.dart';
import '../widgets/graphiques.dart';
import 'barrage_en_cours.dart';

class EcranEau extends ConsumerStatefulWidget {
  const EcranEau({super.key});
  @override
  ConsumerState<EcranEau> createState() => _EcranEauState();
}

class _EcranEauState extends ConsumerState<EcranEau> {
  String _onglet = 'debit';

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(trProvider);
    return RefreshIndicator(
      onRefresh: () async {
        ref.invalidate(debitProvider);
        ref.invalidate(barrageProvider);
        ref.invalidate(barrageEnCoursProvider);
      },
      child: ListView(
        padding: EdgeInsets.zero,
        children: [
          EnTete(
            titre: t('eau.titre'),
            intro: t('eau.intro'),
            icone: Icons.water_drop_rounded,
            bas: ChoixHorizontal<String>(
              valeurs: const ['debit', 'barrages'],
              choisi: _onglet,
              clair: true,
              icone: (o) => o == 'debit' ? Icons.waves_rounded : Icons.water_rounded,
              libelle: (o) => o == 'debit' ? t('eau.ongletDebit') : t('eau.ongletBarrages'),
              surChoix: (o) => setState(() => _onglet = o),
            ),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 4, 16, 24),
            child: AnimatedSwitcher(
              duration: const Duration(milliseconds: 300),
              child: _onglet == 'debit' ? const _Debit(key: ValueKey('debit')) : const _Barrages(key: ValueKey('barrages')),
            ),
          ),
        ],
      ),
    );
  }
}

/// Bouton de date : ouvre le calendrier, borné à la période disponible du modèle.
class _ChoixDate extends StatelessWidget {
  const _ChoixDate({required this.t, required this.date, required this.debut, required this.fin, required this.surChoix});
  final Tr t;
  final String date, debut, fin;
  final ValueChanged<String> surChoix;

  @override
  Widget build(BuildContext context) => SelecteurPas(
    libelle: t.date(date),
    precedent: date.compareTo(debut) > 0 ? () => surChoix(ajouterJours(date, -1)) : null,
    suivant: date.compareTo(fin) < 0 ? () => surChoix(ajouterJours(date, 1)) : null,
    surTouche: () async {
      final choix = await showDatePicker(
        context: context,
        initialDate: DateTime.parse(date),
        firstDate: DateTime.parse(debut),
        lastDate: DateTime.parse(fin),
        helpText: t('commun.changerDate'),
      );
      if (choix != null) surChoix(choix.toIso8601String().substring(0, 10));
    },
  );
}

class _Debit extends ConsumerStatefulWidget {
  const _Debit({super.key});
  @override
  ConsumerState<_Debit> createState() => _DebitState();
}

class _DebitState extends ConsumerState<_Debit> {
  String _station = 'ait_melloul';
  String? _date;

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(trProvider);
    final txt = Theme.of(context).textTheme;
    return vueAsync(ref.watch(catalogueProvider), hauteur: 300, reessayer: () => ref.invalidate(catalogueProvider), (c) {
      final (debut, fin) = c.periodeDebit(_station);
      final date = _date == null || _date!.compareTo(debut) < 0 || _date!.compareTo(fin) > 0 ? fin : _date!;
      final cle = (_station, date);
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          ChoixHorizontal<String>(
            valeurs: stationsDebit,
            choisi: _station,
            icone: (_) => Icons.location_on_rounded,
            libelle: (s) => nomLieu(s, t.langue),
            surChoix: (s) => setState(() => _station = s),
          ),
          const SizedBox(height: 10),
          _ChoixDate(t: t, date: date, debut: debut, fin: fin, surChoix: (d) => setState(() => _date = d)),
          const SizedBox(height: 16),
          vueAsync(ref.watch(debitProvider(cle)), hauteur: 300, reessayer: () => ref.invalidate(debitProvider(cle)), (d) {
            return Carte(
              key: ValueKey(cle),
              titre: t('eau.risqueCrue'),
              sousTitre: t('eau.debitPrevu', {'d': t.date(d.datePrevue)}),
              icone: Icons.flood_rounded,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Center(
                    child: JaugeCrue(p: d.probabiliteCrue, libelle: d.crue ? t('eau.crueOui') : t('eau.crueNon'), t: t),
                  ),
                  const SizedBox(height: 14),
                  Row(
                    children: [
                      for (final (i, (lib, v, fort)) in [
                        (t('eau.bas'), d.q10, false),
                        (t('eau.median'), d.q50, true),
                        (t('eau.haut'), d.q90, false),
                      ].indexed) ...[
                        if (i > 0) const SizedBox(width: 8),
                        Expanded(
                          child: Container(
                            padding: const EdgeInsets.symmetric(vertical: 12, horizontal: 8),
                            decoration: BoxDecoration(color: fort ? C.eau600 : C.eau50, borderRadius: BorderRadius.circular(16)),
                            child: Column(
                              children: [
                                Text(
                                  lib,
                                  textAlign: TextAlign.center,
                                  style: txt.labelSmall?.copyWith(color: fort ? Colors.white70 : C.eau700),
                                ),
                                const SizedBox(height: 4),
                                Text(t.nombre(v, decimales: 2), style: txt.titleLarge?.copyWith(color: fort ? Colors.white : C.eau800)),
                                Text(
                                  'm³/s',
                                  textDirection: TextDirection.ltr,
                                  style: txt.labelSmall?.copyWith(color: fort ? Colors.white70 : C.eau700),
                                ),
                              ],
                            ),
                          ).animate(delay: (100 * i).ms).fadeIn().slideY(begin: 0.2),
                        ),
                      ],
                    ],
                  ),
                  if (d.observe != null) ...[
                    const SizedBox(height: 12),
                    Align(
                      alignment: AlignmentDirectional.centerStart,
                      child: Pastille(
                        '${t('commun.observe')} : ${t.nombre(d.observe!, decimales: 2)} m³/s',
                        couleur: C.foret700,
                        icone: Icons.check_circle_rounded,
                      ),
                    ),
                  ],
                  PiedModele(d.modele, pourquoi: d.pourquoi),
                ],
              ),
            );
          }),
          const SizedBox(height: 16),
          Carte(
            titre: t('eau.serie'),
            icone: Icons.show_chart_rounded,
            ordre: 1,
            child: vueAsync(ref.watch(serieDebitProvider(cle)), hauteur: 210, (l) {
              return Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  CourbeDebit(donnees: l, t: t),
                  const SizedBox(height: 10),
                  Legende([(C.eau300, t('commun.fourchette')), (C.eau600, t('eau.median')), (C.foret900, t('commun.observe'))]),
                  BlocAide(t('eau.serieIntro')),
                ],
              );
            }),
          ),
        ],
      );
    });
  }
}

class _Barrages extends ConsumerStatefulWidget {
  const _Barrages({super.key});
  @override
  ConsumerState<_Barrages> createState() => _BarragesState();
}

class _BarragesState extends ConsumerState<_Barrages> {
  String _barrage = 'lalla_takerkoust';
  String? _date;
  bool _enCours = true;
  int _mois = moisParDefaut();

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(trProvider);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        SegmentedButton<bool>(
          segments: [
            ButtonSegment(value: true, icon: const Icon(Icons.event_available_rounded), label: Text(t('projection.modeEnCours'))),
            ButtonSegment(value: false, icon: const Icon(Icons.history_rounded), label: Text(t('projection.modePassees'))),
          ],
          selected: {_enCours},
          onSelectionChanged: (v) => setState(() => _enCours = v.first),
        ),
        const SizedBox(height: 14),
        if (_enCours) ...[
          ChoixHorizontal<String>(
            valeurs: barrages.keys.toList(),
            choisi: _barrage,
            icone: (_) => Icons.water_rounded,
            libelle: (b) => nomLieu(b, t.langue),
            surChoix: (b) => setState(() => _barrage = b),
          ),
          const SizedBox(height: 12),
          BarrageEnCours(barrage: _barrage, mois: _mois, surMois: (m) => setState(() => _mois = m)),
        ] else
          _passees(context, t),
      ],
    );
  }

  /// Saisons passées : réserve prévue à 7 jours pour une date des données.
  Widget _passees(BuildContext context, Tr t) {
    final txt = Theme.of(context).textTheme;
    return vueAsync(ref.watch(catalogueProvider), hauteur: 300, reessayer: () => ref.invalidate(catalogueProvider), (c) {
      final (debut, fin) = c.periodeBarrage(_barrage);
      final date = _date == null || _date!.compareTo(debut) < 0 || _date!.compareTo(fin) > 0 ? fin : _date!;
      final cle = (_barrage, date);
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _ChoixDate(t: t, date: date, debut: debut, fin: fin, surChoix: (d) => setState(() => _date = d)),
          const SizedBox(height: 14),
          // les cinq réservoirs, à toucher pour voir le détail
          SizedBox(
            height: 150,
            child: ListView.separated(
              scrollDirection: Axis.horizontal,
              itemCount: barrages.length,
              separatorBuilder: (_, _) => const SizedBox(width: 10),
              itemBuilder: (context, i) {
                final b = barrages.keys.elementAt(i);
                final actif = b == _barrage;
                final v = ref.watch(barrageProvider((b, date))).value;
                return GestureDetector(
                  onTap: () => setState(() => _barrage = b),
                  child: AnimatedContainer(
                    duration: const Duration(milliseconds: 250),
                    width: 112,
                    padding: const EdgeInsets.all(10),
                    decoration: BoxDecoration(
                      color: actif ? C.eau50 : Colors.white,
                      borderRadius: BorderRadius.circular(18),
                      border: Border.all(color: actif ? C.eau500 : C.sable100, width: actif ? 2 : 1),
                    ),
                    child: Column(
                      children: [
                        v == null ? const Squelette(hauteur: 74, largeur: 60) : Reservoir(taux: v.tauxJ7, largeur: 60, hauteur: 74),
                        const SizedBox(height: 8),
                        Text(
                          nomLieu(b, t.langue),
                          maxLines: 2,
                          textAlign: TextAlign.center,
                          style: txt.labelSmall?.copyWith(fontWeight: actif ? FontWeight.w700 : FontWeight.w500),
                        ),
                      ],
                    ),
                  ),
                ).animate(delay: (60 * i).ms).fadeIn().slideX(begin: 0.15);
              },
            ),
          ),
          const SizedBox(height: 16),
          vueAsync(ref.watch(barrageProvider(cle)), hauteur: 260, reessayer: () => ref.invalidate(barrageProvider(cle)), (b) {
            return Carte(
              key: ValueKey(cle),
              titre: nomLieu(b.barrage, t.langue),
              sousTitre: '${barrages[b.barrage]?.detailEn(t.langue) ?? ''} · ${t('eau.reserveJ7', {'d': t.date(b.datePrevue)})}',
              icone: Icons.water_rounded,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Row(
                    children: [
                      Reservoir(taux: b.tauxJ7, largeur: 110, hauteur: 140),
                      const SizedBox(width: 18),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            _Chiffre(t('commun.prevu'), '${t.nombre(b.reserveJ7)} Mm³', fort: true),
                            _Chiffre(t('commun.fourchette'), '${t.nombre(b.bas)} – ${t.nombre(b.haut)}'),
                            _Chiffre(t('eau.aujourdhui'), '${t.nombre(b.reserveJ)} Mm³'),
                            _Chiffre(t('eau.capacite'), '${t.nombre(b.capacite)} Mm³'),
                          ],
                        ),
                      ),
                    ],
                  ),
                  if (b.observeJ7 != null) ...[
                    const SizedBox(height: 12),
                    Align(
                      alignment: AlignmentDirectional.centerStart,
                      child: Pastille('${t('commun.observe')} : ${t.nombre(b.observeJ7!)} Mm³', couleur: C.foret700, icone: Icons.check_circle_rounded),
                    ),
                  ],
                  PiedModele(b.modele, pourquoi: b.pourquoi),
                ],
              ),
            );
          }),
          const SizedBox(height: 16),
          Carte(
            titre: t('eau.serieBarrage'),
            icone: Icons.show_chart_rounded,
            ordre: 1,
            child: vueAsync(ref.watch(serieBarrageProvider(cle)), hauteur: 210, (l) {
              return Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  CourbeReserve(donnees: l, t: t),
                  const SizedBox(height: 10),
                  Legende([(C.eau300, t('commun.fourchette')), (C.eau600, t('commun.prevu')), (C.foret900, t('commun.observe'))]),
                  BlocAide(t('eau.serieBarrageIntro')),
                ],
              );
            }),
          ),
        ],
      );
    });
  }
}

class _Chiffre extends StatelessWidget {
  const _Chiffre(this.libelle, this.valeur, {this.fort = false});
  final String libelle, valeur;
  final bool fort;
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: 8),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(libelle, style: Theme.of(context).textTheme.labelSmall?.copyWith(color: C.texteDoux)),
        Text(
          valeur,
          textDirection: TextDirection.ltr,
          style: fort
              ? Theme.of(context).textTheme.titleLarge?.copyWith(color: C.eau700)
              : Theme.of(context).textTheme.bodyLarge?.copyWith(fontWeight: FontWeight.w600),
        ),
      ],
    ),
  );
}

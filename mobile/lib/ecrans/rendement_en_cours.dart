// Cultures (M3), saison EN COURS : pluie déjà tombée (NASA POWER), ce que sait l'agriculteur, et trois scénarios
// pour la suite de la saison (sèche, normale, humide). API : POST /predict/rendement/saison-en-cours.
import 'package:flutter/material.dart';
import 'package:flutter_animate/flutter_animate.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../api/modeles.dart';
import '../etat.dart';
import '../i18n.dart';
import '../theme.dart';
import '../widgets/communs.dart';

const _surfaces = {'moins': -20.0, 'autant': 0.0, 'plus': 20.0};
const _anDernier = {'mauvaise': -30.0, 'moyenneSaison': 0.0, 'bonne': 30.0, 'nsp': null};
const _styles = {
  'seche': (Icons.wb_sunny_rounded, C.ble600, Color(0xFFFFF7E8)),
  'normale': (Icons.wb_cloudy_rounded, C.foret600, C.foret50),
  'humide': (Icons.water_drop_rounded, C.eau600, C.eau50),
};

class RendementEnCours extends ConsumerStatefulWidget {
  const RendementEnCours({super.key, required this.produit, required this.libelle});
  final String produit, libelle;
  @override
  ConsumerState<RendementEnCours> createState() => _RendementEnCoursState();
}

class _RendementEnCoursState extends ConsumerState<RendementEnCours> {
  String _surface = 'autant', _an = 'nsp';
  final _hectares = TextEditingController();
  double? _ha;

  @override
  void dispose() {
    _hectares.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(trProvider);
    final txt = Theme.of(context).textTheme;
    final cle = (widget.produit, _surfaces[_surface]!, _anDernier[_an]);
    final prevision = ref.watch(rendementEnCoursProvider(cle));
    final d = prevision.value;

    Widget choix(String titre, Map<String, Object?> options, String choisi, void Function(String) surChoix) => Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(titre, style: txt.labelLarge?.copyWith(color: C.texteDoux)),
        const SizedBox(height: 6),
        Wrap(
          spacing: 6,
          runSpacing: 6,
          children: [for (final k in options.keys) ChoiceChip(label: Text(t('rendement.$k')), selected: k == choisi, onSelected: (_) => surChoix(k))],
        ),
      ],
    );

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Carte(
          titre: t('rendement.pluieDepuis'),
          sousTitre: d == null ? null : t('rendement.saisonEnCours', {'a': d.saison, 'b': d.saison + 1, 'd': t.date(d.date)}),
          icone: Icons.water_drop_rounded,
          child: vueAsync(
            prevision,
            hauteur: 200,
            reessayer: () => ref.invalidate(rendementEnCoursProvider(cle)),
            (r) => _Pluie(r: r, t: t),
          ),
        ),
        const SizedBox(height: 14),
        Carte(
          titre: t('rendement.vosInfos'),
          sousTitre: t('rendement.vosInfosIntro'),
          icone: Icons.agriculture_rounded,
          ordre: 1,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              choix(t('rendement.surfaceSemee'), _surfaces, _surface, (k) => setState(() => _surface = k)),
              const SizedBox(height: 12),
              choix(t('rendement.anDernier'), _anDernier, _an, (k) => setState(() => _an = k)),
              const SizedBox(height: 12),
              TextField(
                controller: _hectares,
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                decoration: InputDecoration(labelText: t('rendement.maSurface'), hintText: 'ex. 5', prefixIcon: const Icon(Icons.square_foot_rounded)),
                onChanged: (v) => setState(() {
                  final x = double.tryParse(v.replaceAll(',', '.'));
                  _ha = x != null && x > 0 ? x : null;
                }),
              ),
            ],
          ),
        ),
        const SizedBox(height: 14),
        Carte(
          titre: t('rendement.scenarios'),
          sousTitre: '${widget.libelle} · ${t('rendement.scenariosIntro')}',
          icone: Icons.cloud_queue_rounded,
          ordre: 2,
          child: vueAsync(prevision, hauteur: 320, reessayer: () => ref.invalidate(rendementEnCoursProvider(cle)), (r) {
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                for (final (i, s) in r.scenarios.indexed) ...[
                  _CarteScenario(
                    s: s,
                    t: t,
                    hectares: _ha,
                  ).animate(key: ValueKey('${r.produit}-${s.scenario}-${s.ecart}')).fadeIn(delay: (90 * i).ms).slideY(begin: 0.15),
                  const SizedBox(height: 10),
                ],
                if (r.rendementMoyen != null)
                  Text(t('rendement.moyenneCulture', {'v': t.nombre(r.rendementMoyen!, decimales: 2)}), style: txt.bodyMedium?.copyWith(color: C.texteDoux)),
                const SizedBox(height: 10),
                Container(
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(color: const Color(0xFFFFF7E8), borderRadius: BorderRadius.circular(14)),
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Icon(Icons.warning_amber_rounded, color: C.attention, size: 20),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Text(t('rendement.avertissement'), style: txt.bodySmall?.copyWith(color: const Color(0xFF7A3A06), height: 1.4)),
                      ),
                    ],
                  ),
                ),
                BlocAide(t('rendement.aide')),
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
  final ReponseRendementEnCours r;
  final Tr t;

  @override
  Widget build(BuildContext context) {
    final txt = Theme.of(context).textTheme;
    final obs = r.pluieObservee;
    final part = obs != null && r.pluieNormaleADate > 0 ? obs / r.pluieNormaleADate : null;
    final couleurPart = part == null ? C.texteDoux : (part < 0.8 ? C.attention : (part > 1.2 ? C.eau700 : C.foret700));
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (obs != null) ...[
          TweenAnimationBuilder<double>(
            tween: Tween(begin: 0, end: obs),
            duration: const Duration(milliseconds: 900),
            curve: Curves.easeOutCubic,
            builder: (_, v, _) => Text('${t.nombre(v, decimales: 0)} mm', style: txt.displaySmall?.copyWith(color: C.eau700, fontSize: 36)),
          ),
          if (part != null)
            Text(
              t('rendement.pluieVsNormale', {'p': t.pct(part), 'n': t.nombre(r.pluieNormaleADate, decimales: 0)}),
              style: txt.bodyMedium?.copyWith(color: couleurPart, fontWeight: FontWeight.w600),
            ),
        ] else
          Text(t('rendement.sansObservation'), style: txt.bodyMedium?.copyWith(color: C.texteDoux)),
        const SizedBox(height: 14),
        for (final (i, nom) in ['automne', 'hiver', 'printemps'].indexed)
          if (r.periodes[nom] case final p?) ...[
            Row(
              children: [
                Expanded(
                  child: Text(t('rendement.$nom'), style: txt.bodyMedium?.copyWith(fontWeight: FontWeight.w600)),
                ),
                Text(
                  '${p.part == 0 ? t('rendement.aVenir') : '${t.nombre(p.observe ?? 0, decimales: 0)} mm${p.part < 1 ? ' · ${t('rendement.enCours')}' : ''}'}'
                  ' · ${t('rendement.normaleMm', {'n': t.nombre(p.normale, decimales: 0)})}',
                  style: txt.labelSmall?.copyWith(color: C.texteDoux),
                ),
              ],
            ),
            const SizedBox(height: 5),
            _Barre(valeur: p.observe ?? 0, normale: p.normale, delai: 120 * i),
            const SizedBox(height: 12),
          ],
        if (r.observeJusquAu != null) Text(t('rendement.observeJusqu', {'d': t.date(r.observeJusquAu!)}), style: txt.labelSmall?.copyWith(color: C.texteDoux)),
      ],
    );
  }
}

/// Barre de pluie observée, avec un trait à la normale de la période.
class _Barre extends StatelessWidget {
  const _Barre({required this.valeur, required this.normale, required this.delai});
  final double valeur, normale;
  final int delai;

  @override
  Widget build(BuildContext context) {
    final max = [normale, valeur, 1.0].reduce((a, b) => a > b ? a : b) * 1.15;
    return Directionality(
      textDirection: TextDirection.ltr,
      child: LayoutBuilder(
        builder: (context, c) => SizedBox(
          height: 12,
          child: Stack(
            children: [
              Container(
                decoration: BoxDecoration(color: C.sable100, borderRadius: BorderRadius.circular(6)),
              ),
              TweenAnimationBuilder<double>(
                tween: Tween(begin: 0, end: valeur / max),
                duration: Duration(milliseconds: 900 + delai),
                curve: Curves.easeOutCubic,
                builder: (_, f, _) => Container(
                  width: c.maxWidth * f,
                  decoration: BoxDecoration(
                    borderRadius: BorderRadius.circular(6),
                    gradient: const LinearGradient(colors: [C.eau400, C.eau600]),
                  ),
                ),
              ),
              Positioned(
                left: c.maxWidth * normale / max - 1,
                top: 0,
                bottom: 0,
                child: Container(width: 2, color: C.foret900.withValues(alpha: 0.5)),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _CarteScenario extends StatelessWidget {
  const _CarteScenario({required this.s, required this.t, this.hectares});
  final ScenarioRendement s;
  final Tr t;
  final double? hectares;

  @override
  Widget build(BuildContext context) {
    final txt = Theme.of(context).textTheme;
    final (icone, couleur, fond) = _styles[s.scenario] ?? _styles['normale']!;
    final hausse = s.ecart >= 0;
    String signe(double v) => '${v > 0 ? '+' : ''}${t.nombre(v)} %';
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        gradient: LinearGradient(begin: Alignment.topCenter, end: Alignment.bottomCenter, colors: [fond, Colors.white]),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(
          color: couleur.withValues(alpha: s.scenario == 'normale' ? 0.6 : 0.25),
          width: s.scenario == 'normale' ? 2 : 1,
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              CircleAvatar(
                radius: 18,
                backgroundColor: couleur.withValues(alpha: 0.15),
                child: Icon(icone, color: couleur, size: 20),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      t('rendement.${s.scenario}'),
                      style: txt.titleMedium?.copyWith(color: couleur, fontWeight: FontWeight.w800),
                    ),
                    Text(t('rendement.pluieSaison', {'mm': t.nombre(s.pluie, decimales: 0)}), style: txt.labelSmall?.copyWith(color: C.texteDoux)),
                  ],
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          Row(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(t('rendement.rendementPrevu'), style: txt.labelSmall?.copyWith(color: C.texteDoux)),
                    if (s.rendement != null)
                      Text(
                        '${t.nombre(s.rendement!, decimales: 2)} t/ha',
                        style: txt.headlineSmall?.copyWith(fontWeight: FontWeight.w800, color: C.texte),
                      ),
                  ],
                ),
              ),
              Row(
                children: [
                  Icon(hausse ? Icons.trending_up_rounded : Icons.trending_down_rounded, color: hausse ? C.foret600 : C.ble600, size: 20),
                  const SizedBox(width: 4),
                  Text(
                    signe(s.ecart),
                    textDirection: TextDirection.ltr,
                    style: txt.titleSmall?.copyWith(color: hausse ? C.foret600 : C.ble600, fontWeight: FontWeight.w700),
                  ),
                ],
              ),
            ],
          ),
          const SizedBox(height: 4),
          Text('${t('commun.fourchette')} : ${signe(s.bas)} → ${signe(s.haut)}', style: txt.labelSmall?.copyWith(color: C.texteDoux)),
          if (hectares != null && s.rendement != null) ...[
            const SizedBox(height: 10),
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
              decoration: BoxDecoration(
                color: Colors.white,
                borderRadius: BorderRadius.circular(12),
                border: Border.all(color: C.sable200),
              ),
              child: Row(
                children: [
                  const Icon(Icons.inventory_2_rounded, size: 18, color: C.foret600),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(t('rendement.production'), style: txt.bodySmall?.copyWith(color: C.texteDoux)),
                  ),
                  Text('≈ ${t.nombre(s.rendement! * hectares!)} t', style: txt.titleSmall?.copyWith(fontWeight: FontWeight.w800)),
                ],
              ),
            ),
          ],
        ],
      ),
    );
  }
}

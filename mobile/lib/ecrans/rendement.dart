// Cultures (M3) : chercher une culture ; « Ma saison » (saison en cours, 3 scénarios) ou une saison passée : écart de rendement prévu, fourchette, historique.
import 'package:flutter/material.dart';
import 'package:flutter_animate/flutter_animate.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../etat.dart';
import '../theme.dart';
import '../widgets/communs.dart';
import '../widgets/decor.dart';
import '../widgets/graphiques.dart';
import 'rendement_en_cours.dart';

const _populaires = ['Blé tendre', 'Blé dur', 'Orge', 'Tomate', 'Pomme de terre', 'Olivier', 'Orange_Navel', 'Petit fruit_Clémentine'];

/// « Orange_Navel » → « Orange · Navel »
String libelleProduit(String p) => p.replaceAll('_', ' · ');

String _sansAccents(String s) {
  const a = 'àâäáãéèêëíìîïóòôöõúùûüçñ', b = 'aaaaaeeeeiiiiooooouuuucn';
  final m = s.toLowerCase().split('');
  return [for (final c in m) a.contains(c) ? b[a.indexOf(c)] : c].join();
}

class EcranRendement extends ConsumerStatefulWidget {
  const EcranRendement({super.key});
  @override
  ConsumerState<EcranRendement> createState() => _EcranRendementState();
}

class _EcranRendementState extends ConsumerState<EcranRendement> {
  String _produit = 'Blé tendre';
  int? _saison;
  bool _enCours = true;
  final _recherche = TextEditingController();
  String _filtre = '';

  @override
  void dispose() {
    _recherche.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(trProvider);
    final txt = Theme.of(context).textTheme;
    return RefreshIndicator(
      onRefresh: () async => ref
        ..invalidate(rendementProvider)
        ..invalidate(rendementEnCoursProvider),
      child: ListView(
        padding: EdgeInsets.zero,
        children: [
          EnTete(titre: t('rendement.titre'), intro: t('rendement.intro'), icone: Icons.grass_rounded),
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 4, 16, 24),
            child: vueAsync(ref.watch(catalogueProvider), hauteur: 300, reessayer: () => ref.invalidate(catalogueProvider), (c) {
              final (debut, fin) = c.saisonsRendement;
              final saison = (_saison ?? fin).clamp(debut, fin);
              final trouves = _filtre.isEmpty ? const <String>[] : c.produits.where((p) => _sansAccents(p).contains(_sansAccents(_filtre))).take(8).toList();
              final cle = (_produit, saison);
              return Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  TextField(
                    controller: _recherche,
                    onChanged: (v) => setState(() => _filtre = v.trim()),
                    decoration: InputDecoration(
                      hintText: t('rendement.chercher'),
                      prefixIcon: const Icon(Icons.search_rounded),
                      suffixIcon: _filtre.isEmpty
                          ? null
                          : IconButton(
                              onPressed: () => setState(() {
                                _recherche.clear();
                                _filtre = '';
                              }),
                              icon: const Icon(Icons.close_rounded),
                            ),
                    ),
                  ),
                  AnimatedSize(
                    duration: const Duration(milliseconds: 250),
                    child: _filtre.isEmpty
                        ? const SizedBox(width: double.infinity)
                        : Card(
                            margin: const EdgeInsets.only(top: 8),
                            child: trouves.isEmpty
                                ? Padding(padding: const EdgeInsets.all(16), child: Text(t('rendement.aucun')))
                                : Column(
                                    children: [
                                      for (final p in trouves)
                                        ListTile(
                                          leading: const Icon(Icons.eco_rounded, color: C.foret500),
                                          title: Text(libelleProduit(p)),
                                          onTap: () => setState(() {
                                            _produit = p;
                                            _recherche.clear();
                                            _filtre = '';
                                            FocusScope.of(context).unfocus();
                                          }),
                                        ),
                                    ],
                                  ),
                          ),
                  ),
                  const SizedBox(height: 12),
                  Text(t('rendement.populaires'), style: txt.labelLarge?.copyWith(color: C.texteDoux)),
                  const SizedBox(height: 8),
                  ChoixHorizontal<String>(
                    valeurs: _populaires.contains(_produit) ? _populaires : [_produit, ..._populaires],
                    choisi: _produit,
                    icone: (_) => Icons.eco_rounded,
                    libelle: libelleProduit,
                    surChoix: (p) => setState(() => _produit = p),
                  ),
                  const SizedBox(height: 14),
                  SegmentedButton<bool>(
                    segments: [
                      ButtonSegment(value: true, icon: const Icon(Icons.event_available_rounded), label: Text(t('rendement.modeEnCours'))),
                      ButtonSegment(value: false, icon: const Icon(Icons.history_rounded), label: Text(t('rendement.modePassees'))),
                    ],
                    selected: {_enCours},
                    onSelectionChanged: (v) => setState(() => _enCours = v.first),
                  ),
                  const SizedBox(height: 14),
                  if (_enCours)
                    RendementEnCours(produit: _produit, libelle: libelleProduit(_produit))
                  else ...[
                    SelecteurPas(
                      libelle: t('saison.saisonDe', {'a': saison, 'b': saison + 1}),
                      precedent: saison > debut ? () => setState(() => _saison = saison - 1) : null,
                      suivant: saison < fin ? () => setState(() => _saison = saison + 1) : null,
                    ),
                    const SizedBox(height: 16),
                    vueAsync(ref.watch(rendementProvider(cle)), hauteur: 260, reessayer: () => ref.invalidate(rendementProvider(cle)), (r) {
                      final positif = r.ecart >= 0;
                      final couleur = positif ? C.foret600 : C.ble600;
                      return Carte(
                        key: ValueKey(cle),
                        titre: libelleProduit(r.produit),
                        sousTitre: '${t('rendement.filiere')} : ${r.filiere} · ${t('rendement.type')} : ${r.typeCulture}',
                        icone: Icons.agriculture_rounded,
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            Text(t('rendement.ecart'), style: txt.labelLarge?.copyWith(color: C.texteDoux)),
                            const SizedBox(height: 4),
                            Row(
                              children: [
                                Icon(
                                  positif ? Icons.trending_up_rounded : Icons.trending_down_rounded,
                                  color: couleur,
                                  size: 40,
                                ).animate(key: ValueKey(r.ecart)).slideY(begin: positif ? 0.4 : -0.4, curve: Curves.easeOutBack, duration: 600.ms).fadeIn(),
                                const SizedBox(width: 8),
                                TweenAnimationBuilder<double>(
                                  tween: Tween(begin: 0, end: r.ecart),
                                  duration: const Duration(milliseconds: 900),
                                  curve: Curves.easeOutCubic,
                                  builder: (_, v, _) => Text(
                                    '${v >= 0 ? '+' : ''}${t.nombre(v)} %',
                                    textDirection: TextDirection.ltr,
                                    style: txt.displaySmall?.copyWith(color: couleur, fontSize: 38),
                                  ),
                                ),
                              ],
                            ),
                            Text(
                              positif ? t('rendement.audessus') : t('rendement.endessous'),
                              style: txt.bodyMedium?.copyWith(color: couleur, fontWeight: FontWeight.w600),
                            ),
                            const SizedBox(height: 18),
                            _Fourchette(
                              bas: r.bas,
                              haut: r.haut,
                              valeur: r.ecart,
                              libelle: t('commun.fourchette'),
                              format: (v) => '${v >= 0 ? '+' : ''}${t.nombre(v)} %',
                            ),
                            if (r.ecartObserve != null) ...[
                              const SizedBox(height: 14),
                              Wrap(
                                spacing: 8,
                                runSpacing: 6,
                                children: [
                                  Pastille(
                                    '${t('commun.observe')} : ${r.ecartObserve! >= 0 ? '+' : ''}${t.nombre(r.ecartObserve!)} %',
                                    couleur: C.foret800,
                                    icone: Icons.check_circle_rounded,
                                  ),
                                  if (r.rendementObserve != null)
                                    Pastille('${t('rendement.rendementObserve')} : ${t.nombre(r.rendementObserve!, decimales: 2)} t/ha', couleur: C.eau700),
                                ],
                              ),
                            ],
                            PiedModele(r.modele, pourquoi: r.pourquoi),
                          ],
                        ),
                      );
                    }),
                    const SizedBox(height: 16),
                    Carte(
                      titre: t('rendement.serie'),
                      sousTitre: libelleProduit(_produit),
                      icone: Icons.bar_chart_rounded,
                      ordre: 1,
                      child: vueAsync(ref.watch(serieRendementProvider(_produit)), hauteur: 220, (l) {
                        return Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            BarresRendement(donnees: l, t: t, saisonChoisie: saison),
                            const SizedBox(height: 10),
                            Legende([
                              (C.foret500, '${t('commun.prevu')} +'),
                              (C.ble500, '${t('commun.prevu')} −'),
                              (const Color(0xFF9AA49E), t('commun.observe')),
                            ]),
                            BlocAide(t('rendement.serieIntro')),
                          ],
                        );
                      }),
                    ),
                  ],
                ],
              );
            }),
          ),
        ],
      ),
    );
  }
}

/// Barre de fourchette (bas → haut) avec un curseur animé sur la valeur prévue.
class _Fourchette extends StatelessWidget {
  const _Fourchette({required this.bas, required this.haut, required this.valeur, required this.libelle, required this.format});
  final double bas, haut, valeur;
  final String libelle;
  final String Function(double) format;

  @override
  Widget build(BuildContext context) {
    final txt = Theme.of(context).textTheme;
    final etendue = (haut - bas).abs() < 1e-9 ? 1.0 : haut - bas;
    final position = ((valeur - bas) / etendue).clamp(0.0, 1.0);
    return Directionality(
      textDirection: TextDirection.ltr,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(libelle, style: txt.labelMedium?.copyWith(color: C.texteDoux)),
          const SizedBox(height: 8),
          LayoutBuilder(
            builder: (context, c) => SizedBox(
              height: 26,
              child: Stack(
                clipBehavior: Clip.none,
                alignment: Alignment.centerLeft,
                children: [
                  Container(
                    height: 10,
                    decoration: BoxDecoration(
                      borderRadius: BorderRadius.circular(6),
                      gradient: const LinearGradient(colors: [C.ble400, C.sable200, C.foret400]),
                    ),
                  ),
                  TweenAnimationBuilder<double>(
                    tween: Tween(begin: 0.5, end: position),
                    duration: const Duration(milliseconds: 900),
                    curve: Curves.easeOutBack,
                    builder: (_, p, _) => Positioned(
                      left: p * (c.maxWidth - 22),
                      child: Container(
                        width: 22,
                        height: 22,
                        decoration: BoxDecoration(
                          color: Colors.white,
                          shape: BoxShape.circle,
                          border: Border.all(color: C.foret900, width: 3),
                          boxShadow: const [BoxShadow(blurRadius: 6, color: Color(0x33000000))],
                        ),
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 6),
          Row(
            children: [
              Text(format(bas), style: txt.labelSmall?.copyWith(color: C.texteDoux)),
              const Spacer(),
              Text(format(haut), style: txt.labelSmall?.copyWith(color: C.texteDoux)),
            ],
          ),
        ],
      ),
    );
  }
}

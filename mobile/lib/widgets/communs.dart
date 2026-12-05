// Briques communes des écrans : carte animée, chargement, erreur claire, choix horizontaux, pied de modèle.
import 'package:flutter/material.dart';
import 'package:flutter_animate/flutter_animate.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../api/client.dart';
import '../api/modeles.dart';
import '../etat.dart';
import '../theme.dart';

/// Carte blanche qui apparaît en glissant ; [ordre] décale l'apparition des cartes d'une même page.
class Carte extends StatelessWidget {
  const Carte({super.key, required this.child, this.titre, this.sousTitre, this.icone, this.ordre = 0, this.padding = const EdgeInsets.all(18), this.couleur});
  final Widget child;
  final String? titre, sousTitre;
  final IconData? icone;
  final int ordre;
  final EdgeInsets padding;
  final Color? couleur;

  @override
  Widget build(BuildContext context) {
    final txt = Theme.of(context).textTheme;
    return Card(
      color: couleur,
      clipBehavior: Clip.antiAlias,
      child: Padding(
        padding: padding,
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          if (titre != null) ...[
            Row(children: [
              if (icone != null) ...[Icon(icone, size: 20, color: C.foret600), const SizedBox(width: 8)],
              Expanded(child: Text(titre!, style: txt.titleMedium)),
            ]),
            if (sousTitre != null) ...[
              const SizedBox(height: 4),
              Text(sousTitre!, style: txt.bodySmall?.copyWith(color: C.texteDoux, height: 1.4)),
            ],
            const SizedBox(height: 14),
          ],
          child,
        ]),
      ),
    ).animate(delay: (60 * ordre).ms).fadeIn(duration: 380.ms).slideY(begin: 0.08, curve: Curves.easeOutCubic);
  }
}

/// Bloc gris qui scintille pendant le chargement.
class Squelette extends StatelessWidget {
  const Squelette({super.key, this.hauteur = 120, this.largeur = double.infinity, this.rayon = 18});
  final double hauteur, largeur, rayon;
  @override
  Widget build(BuildContext context) => Container(
        height: hauteur,
        width: largeur,
        decoration: BoxDecoration(color: C.sable100, borderRadius: BorderRadius.circular(rayon)),
      ).animate(onPlay: (c) => c.repeat()).shimmer(duration: 1200.ms, color: C.sable50);
}

/// Erreur lisible : « API injoignable » devient une explication avec quoi vérifier.
class EtatErreur extends ConsumerWidget {
  const EtatErreur({super.key, required this.erreur, this.reessayer});
  final Object erreur;
  final VoidCallback? reessayer;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(trProvider);
    final injoignable = erreur is ErreurApi && (erreur as ErreurApi).injoignable;
    final message = injoignable ? t('commun.horsLigne') : '$erreur';
    return Semantics(
      liveRegion: true,
      child: Container(
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(color: const Color(0xFFFEF3F2), borderRadius: BorderRadius.circular(18), border: Border.all(color: const Color(0xFFFECDCA))),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Icon(injoignable ? Icons.wifi_off_rounded : Icons.error_outline_rounded, color: C.alerte),
          const SizedBox(width: 12),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(t('commun.erreur'), style: Theme.of(context).textTheme.titleSmall?.copyWith(color: C.alerte, fontWeight: FontWeight.w700)),
              const SizedBox(height: 4),
              Text(message, style: Theme.of(context).textTheme.bodySmall?.copyWith(color: const Color(0xFF7A271A), height: 1.4)),
              if (reessayer != null)
                Align(
                  alignment: AlignmentDirectional.centerStart,
                  child: TextButton.icon(onPressed: reessayer, icon: const Icon(Icons.refresh_rounded, size: 18), label: Text(t('commun.reessayer'))),
                ),
            ]),
          ),
        ]),
      ),
    ).animate().fadeIn().shakeX(hz: 3, amount: 3, duration: 400.ms);
  }
}

/// Affiche une valeur asynchrone : squelette, erreur avec « Réessayer », ou le contenu.
Widget vueAsync<T>(AsyncValue<T> v, Widget Function(T) contenu, {double hauteur = 140, VoidCallback? reessayer}) {
  return AnimatedSwitcher(
    duration: const Duration(milliseconds: 300),
    child: switch (v) {
      AsyncData(:final value) => KeyedSubtree(key: const ValueKey('ok'), child: contenu(value)),
      AsyncError(:final error) => EtatErreur(key: const ValueKey('erreur'), erreur: error, reessayer: reessayer),
      _ => Squelette(key: const ValueKey('chargement'), hauteur: hauteur),
    },
  );
}

/// Choix exclusifs qui défilent horizontalement (stations, dates, barrages…).
class ChoixHorizontal<T> extends StatelessWidget {
  const ChoixHorizontal({super.key, required this.valeurs, required this.choisi, required this.libelle, required this.surChoix, this.icone, this.clair = false});
  final List<T> valeurs;
  final T choisi;
  final String Function(T) libelle;
  final ValueChanged<T> surChoix;
  final IconData Function(T)? icone;
  final bool clair; // sur le bandeau en dégradé

  @override
  Widget build(BuildContext context) => SizedBox(
        height: 42,
        child: ListView.separated(
          scrollDirection: Axis.horizontal,
          itemCount: valeurs.length,
          separatorBuilder: (_, _) => const SizedBox(width: 8),
          itemBuilder: (context, i) {
            final v = valeurs[i];
            final actif = v == choisi;
            return AnimatedContainer(
              duration: const Duration(milliseconds: 250),
              curve: Curves.easeOutCubic,
              decoration: BoxDecoration(
                color: actif ? (clair ? Colors.white : C.foret700) : (clair ? Colors.white.withValues(alpha: 0.12) : Colors.white),
                borderRadius: BorderRadius.circular(14),
                border: Border.all(color: actif ? Colors.transparent : (clair ? Colors.white24 : C.sable200)),
              ),
              child: InkWell(
                borderRadius: BorderRadius.circular(14),
                onTap: () => surChoix(v),
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 14),
                  child: Row(mainAxisSize: MainAxisSize.min, children: [
                    if (icone != null) ...[
                      Icon(icone!(v), size: 16, color: actif ? (clair ? C.foret800 : Colors.white) : (clair ? Colors.white : C.foret600)),
                      const SizedBox(width: 6),
                    ],
                    Text(
                      libelle(v),
                      style: Theme.of(context).textTheme.labelLarge?.copyWith(
                            fontWeight: actif ? FontWeight.w700 : FontWeight.w500,
                            color: actif ? (clair ? C.foret800 : Colors.white) : (clair ? Colors.white : C.texte),
                          ),
                    ),
                  ]),
                ),
              ),
            );
          },
        ),
      );
}

/// « ‹ Saison 2023–2024 › » : avance d'une année entre deux bornes.
class SelecteurPas extends StatelessWidget {
  const SelecteurPas({super.key, required this.libelle, this.precedent, this.suivant, this.surTouche});
  final String libelle;
  final VoidCallback? precedent, suivant, surTouche;

  @override
  Widget build(BuildContext context) => Container(
        decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(16), border: Border.all(color: C.sable200)),
        child: Row(children: [
          IconButton(onPressed: precedent, icon: const Icon(Icons.chevron_left_rounded), tooltip: '−'),
          Expanded(
            child: InkWell(
              onTap: surTouche,
              borderRadius: BorderRadius.circular(10),
              child: Padding(
                padding: const EdgeInsets.symmetric(vertical: 10),
                child: AnimatedSwitcher(
                  duration: const Duration(milliseconds: 250),
                  transitionBuilder: (c, a) => FadeTransition(opacity: a, child: SlideTransition(position: Tween(begin: const Offset(0, .3), end: Offset.zero).animate(a), child: c)),
                  child: Text(libelle, key: ValueKey(libelle), textAlign: TextAlign.center, style: Theme.of(context).textTheme.titleMedium),
                ),
              ),
            ),
          ),
          IconButton(onPressed: suivant, icon: const Icon(Icons.chevron_right_rounded), tooltip: '+'),
        ]),
      );
}

/// Étiquette colorée (niveau d'alerte, « Observé », porte de qualité…).
class Pastille extends StatelessWidget {
  const Pastille(this.texte, {super.key, this.couleur = C.foret700, this.icone});
  final String texte;
  final Color couleur;
  final IconData? icone;
  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
        decoration: BoxDecoration(color: couleur.withValues(alpha: 0.12), borderRadius: BorderRadius.circular(999)),
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          if (icone != null) ...[Icon(icone, size: 14, color: couleur), const SizedBox(width: 4)],
          Text(texte, style: Theme.of(context).textTheme.labelMedium?.copyWith(color: couleur, fontWeight: FontWeight.w700)),
        ]),
      );
}

/// Pied de carte : quel modèle a répondu (nom, version, outil) et sa porte de qualité.
class PiedModele extends ConsumerWidget {
  const PiedModele(this.info, {this.pourquoi, super.key});
  final InfoModele info;
  final Pourquoi? pourquoi;
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(trProvider);
    final ok = !(info.porteQualite ?? '').startsWith('échec');
    final p = pourquoi;
    return Padding(
      padding: const EdgeInsets.only(top: 14),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        if (p != null) BlocPourquoi(p),
        Wrap(spacing: 8, runSpacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: [
        const Icon(Icons.memory_rounded, size: 16, color: C.texteDoux),
        Text('${info.nom} · ${t('commun.version')} ${info.version} · ${info.outil}',
            textDirection: TextDirection.ltr, style: Theme.of(context).textTheme.bodySmall?.copyWith(color: C.texteDoux)),
        if (info.porteQualite != null)
          Pastille(ok ? t('commun.porteOk') : t('commun.porteEchec'), couleur: ok ? C.foret600 : C.attention, icone: ok ? Icons.verified_rounded : Icons.warning_amber_rounded),
        ]),
      ]),
    );
  }
}

/// « Pourquoi ? » : phrase (en français) et les 3 variables avec leur effet sur la prévision.
class BlocPourquoi extends ConsumerWidget {
  const BlocPourquoi(this.p, {super.key});
  final Pourquoi p;
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(trProvider);
    final txt = Theme.of(context).textTheme;
    return Container(
      margin: const EdgeInsets.only(bottom: 12),
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(color: C.sable50, borderRadius: BorderRadius.circular(16)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          const Icon(Icons.lightbulb_outline_rounded, size: 18, color: C.eau700),
          const SizedBox(width: 6),
          Text(t('pourquoi.titre'), style: txt.labelLarge?.copyWith(fontWeight: FontWeight.w700)),
        ]),
        if (!t.rtl) ...[
          const SizedBox(height: 6),
          Text(p.phrase.replaceFirst('Pourquoi ? ', ''), style: txt.bodySmall?.copyWith(height: 1.45)),
        ],
        const SizedBox(height: 8),
        Wrap(spacing: 6, runSpacing: 6, children: [
          for (final f in p.facteurs)
            Pastille('${f.libelle} ${f.contribution > 0 ? '+' : ''}${t.nombre(f.contribution, decimales: p.unite == 'Mm³' ? 2 : 1)} ${p.unite}',
                couleur: f.contribution > 0 ? C.eau700 : C.attention,
                icone: f.contribution > 0 ? Icons.north_east_rounded : Icons.south_east_rounded),
        ]),
        const SizedBox(height: 6),
        Text(t('pourquoi.note'), style: txt.bodySmall?.copyWith(color: C.texteDoux, fontSize: 11)),
      ]),
    );
  }
}

/// « Comment lire ? » : explication repliable sous un graphique.
class BlocAide extends ConsumerWidget {
  const BlocAide(this.texte, {super.key});
  final String texte;
  @override
  Widget build(BuildContext context, WidgetRef ref) => Theme(
        data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
        child: ExpansionTile(
          tilePadding: EdgeInsets.zero,
          childrenPadding: const EdgeInsets.only(bottom: 8),
          leading: const Icon(Icons.help_outline_rounded, color: C.eau600, size: 20),
          title: Text(ref.watch(trProvider)('commun.commentLire'), style: Theme.of(context).textTheme.labelLarge?.copyWith(color: C.eau700)),
          children: [Text(texte, style: Theme.of(context).textTheme.bodySmall?.copyWith(height: 1.5, color: C.texteDoux))],
        ),
      );
}

/// Petite légende : pastille de couleur + texte.
class Legende extends StatelessWidget {
  const Legende(this.elements, {super.key});
  final List<(Color, String)> elements;
  @override
  Widget build(BuildContext context) => Wrap(spacing: 14, runSpacing: 6, children: [
        for (final (c, l) in elements)
          Row(mainAxisSize: MainAxisSize.min, children: [
            Container(width: 10, height: 10, decoration: BoxDecoration(color: c, borderRadius: BorderRadius.circular(3))),
            const SizedBox(width: 6),
            Text(l, style: Theme.of(context).textTheme.bodySmall),
          ]),
      ]);
}

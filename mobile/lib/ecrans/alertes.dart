// Alertes : filtre par niveau (avec compteurs), triées de la plus grave à la moins grave.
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

const _couleurNiveau = {'critique': C.alerte, 'vigilance': C.attention, 'information': C.info};
const _iconeNiveau = {'critique': Icons.error_rounded, 'vigilance': Icons.warning_amber_rounded, 'information': Icons.info_rounded};
const _iconeType = {
  'secheresse': Icons.wb_sunny_rounded,
  'crue': Icons.water_rounded,
  'reserve_basse': Icons.water_drop_outlined,
  'baisse_rapide': Icons.trending_down_rounded,
  'porte_qualite': Icons.verified_rounded,
};

/// « ait_melloul : saison sèche… » → « Aït Melloul : saison sèche… »
String embellir(String message, String langue) => message.replaceFirstMapped(RegExp(r'^([a-z_]+)(\s*:)'), (m) => '${nomLieu(m[1]!, langue)}${m[2]}');

class LigneAlerte extends ConsumerWidget {
  const LigneAlerte(this.a, {super.key});
  final Alerte a;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(trProvider);
    final c = _couleurNiveau[a.niveau] ?? C.info;
    final txt = Theme.of(context).textTheme;
    // Bordure uniforme + bande colorée côté début : Flutter ne peint pas une bordure de couleurs différentes
    // avec des coins arrondis (la carte restait blanche et vide).
    return Container(
      clipBehavior: Clip.antiAlias,
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: C.sable100),
      ),
      child: IntrinsicHeight(
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Container(width: 4, color: c),
            Expanded(
              child: Padding(padding: const EdgeInsets.all(14), child: _contenu(context, t, c, txt)),
            ),
          ],
        ),
      ),
    );
  }

  Widget _contenu(BuildContext context, Tr t, Color c, TextTheme txt) {
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Container(
          padding: const EdgeInsets.all(9),
          decoration: BoxDecoration(color: c.withValues(alpha: 0.1), borderRadius: BorderRadius.circular(12)),
          child: Icon(_iconeType[a.type] ?? Icons.notifications_rounded, color: c, size: 22),
        ),
        const SizedBox(width: 12),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Wrap(
                spacing: 8,
                runSpacing: 4,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  Pastille(t('alertes.niveau.${a.niveau}'), couleur: c, icone: _iconeNiveau[a.niveau]),
                  Text(
                    t('alertes.${a.type}'),
                    style: txt.labelMedium?.copyWith(color: C.texteDoux, fontWeight: FontWeight.w600),
                  ),
                ],
              ),
              const SizedBox(height: 6),
              Text(embellir(a.message, t.langue), style: txt.bodyMedium?.copyWith(height: 1.4)),
              if (a.date != null) ...[
                const SizedBox(height: 4),
                Text(
                  '${a.modele} · ${a.date}',
                  textDirection: TextDirection.ltr,
                  style: txt.bodySmall?.copyWith(color: C.texteDoux),
                ),
              ],
            ],
          ),
        ),
      ],
    );
  }
}

class EcranAlertes extends ConsumerStatefulWidget {
  const EcranAlertes({super.key});
  @override
  ConsumerState<EcranAlertes> createState() => _EcranAlertesState();
}

class _EcranAlertesState extends ConsumerState<EcranAlertes> {
  String _filtre = 'tous';

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(trProvider);
    final v = ref.watch(alertesProvider);
    return RefreshIndicator(
      onRefresh: () => ref.refresh(alertesProvider.future),
      child: ListView(
        padding: EdgeInsets.zero,
        children: [
          EnTete(titre: t('alertes.titre'), intro: t('alertes.intro'), icone: Icons.notifications_rounded),
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 4, 16, 24),
            child: vueAsync(v, reessayer: () => ref.invalidate(alertesProvider), hauteur: 300, (alertes) {
              int n(String niv) => niv == 'tous' ? alertes.length : alertes.where((a) => a.niveau == niv).length;
              final liste = _filtre == 'tous' ? alertes : alertes.where((a) => a.niveau == _filtre).toList();
              return Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  ChoixHorizontal<String>(
                    valeurs: const ['tous', 'critique', 'vigilance'],
                    choisi: _filtre,
                    libelle: (f) => '${f == 'tous' ? t('alertes.tous') : t('alertes.niveau.$f')} · ${n(f)}',
                    surChoix: (f) => setState(() => _filtre = f),
                  ),
                  const SizedBox(height: 14),
                  if (liste.isEmpty)
                    Carte(
                      child: Column(
                        children: [
                          const Icon(Icons.eco_rounded, color: C.foret500, size: 44),
                          const SizedBox(height: 8),
                          Text(t('alertes.aucune'), textAlign: TextAlign.center),
                        ],
                      ),
                    )
                  else
                    for (final (i, a) in liste.indexed)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 10),
                        child: LigneAlerte(a).animate(delay: (50 * i).ms).fadeIn().slideX(begin: 0.06),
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

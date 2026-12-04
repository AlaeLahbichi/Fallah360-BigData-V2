// Réglages : profil, langue, adresse de l'API (avec test), modèles en service (conseiller, admin), déconnexion.
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../api/client.dart';
import '../etat.dart';
import '../theme.dart';
import '../widgets/communs.dart';
import '../widgets/decor.dart';

class EcranReglages extends ConsumerStatefulWidget {
  const EcranReglages({super.key});
  @override
  ConsumerState<EcranReglages> createState() => _EcranReglagesState();
}

class _EcranReglagesState extends ConsumerState<EcranReglages> {
  late final _url = TextEditingController(text: ref.read(urlApiProvider));
  bool _test = false, _recharge = false;

  @override
  void dispose() {
    _url.dispose();
    super.dispose();
  }

  void _message(String texte, {bool erreur = false}) => ScaffoldMessenger.of(context)
    ..hideCurrentSnackBar()
    ..showSnackBar(SnackBar(content: Text(texte), backgroundColor: erreur ? C.alerte : C.foret800));

  Future<void> _tester() async {
    final t = ref.read(trProvider);
    setState(() => _test = true);
    try {
      await Api(base: _url.text.trim(), prefs: ref.read(prefsProvider)).get('/health');
      _message('${t('reglages.apiOk')} ✓');
    } on ErreurApi catch (e) {
      _message(e.injoignable ? t('commun.horsLigne') : e.message, erreur: true);
    } finally {
      if (mounted) setState(() => _test = false);
    }
  }

  Future<void> _recharger() async {
    final t = ref.read(trProvider);
    setState(() => _recharge = true);
    try {
      await ref.read(apiProvider).post('/modeles/recharger');
      ref
        ..invalidate(modelesProvider)
        ..invalidate(saisonProvider)
        ..invalidate(debitProvider)
        ..invalidate(barrageProvider)
        ..invalidate(rendementProvider)
        ..invalidate(alertesProvider);
      _message(t('reglages.recharge'));
    } on ErreurApi catch (e) {
      _message(e.message, erreur: true);
    } finally {
      if (mounted) setState(() => _recharge = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(trProvider);
    final session = ref.watch(sessionProvider);
    final langue = ref.watch(langueProvider);
    final txt = Theme.of(context).textTheme;
    final role = session?.role ?? 'agriculteur';

    return Scaffold(
      body: ListView(padding: EdgeInsets.zero, children: [
        EnTete(
          titre: t('reglages.titre'),
          icone: Icons.settings_rounded,
          action: IconButton(onPressed: () => Navigator.pop(context), icon: const Icon(Icons.close_rounded, color: Colors.white)),
        ),
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 4, 16, 32),
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Carte(
              child: Row(children: [
                CircleAvatar(
                  radius: 26,
                  backgroundColor: C.ble400,
                  child: Text(role.substring(0, 2).toUpperCase(), style: const TextStyle(color: C.foret950, fontWeight: FontWeight.w800)),
                ),
                const SizedBox(width: 14),
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(session?.utilisateur ?? '', style: txt.titleMedium),
                    Text(t('role.$role'), style: txt.bodyMedium?.copyWith(color: C.texteDoux)),
                  ]),
                ),
                const Logo(largeur: 64),
              ]),
            ),
            const SizedBox(height: 14),
            Carte(
              titre: t('reglages.langue'),
              icone: Icons.translate_rounded,
              ordre: 1,
              child: SegmentedButton<String>(
                segments: const [
                  ButtonSegment(value: 'fr', label: Text('Français')),
                  ButtonSegment(value: 'ar', label: Text('العربية')),
                ],
                selected: {langue},
                onSelectionChanged: (s) => ref.read(langueProvider.notifier).changer(s.first),
              ),
            ),
            const SizedBox(height: 14),
            Carte(
              titre: t('reglages.api'),
              sousTitre: t('reglages.apiAide'),
              icone: Icons.dns_rounded,
              ordre: 2,
              child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                TextField(
                  controller: _url,
                  keyboardType: TextInputType.url,
                  textDirection: TextDirection.ltr,
                  autocorrect: false,
                  decoration: const InputDecoration(prefixIcon: Icon(Icons.link_rounded)),
                ),
                const SizedBox(height: 10),
                Row(children: [
                  Expanded(
                    child: OutlinedButton.icon(
                      onPressed: _test ? null : _tester,
                      icon: _test ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)) : const Icon(Icons.wifi_tethering_rounded),
                      label: Text(t('reglages.tester')),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: FilledButton(
                      style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(44)),
                      onPressed: () {
                        ref.read(urlApiProvider.notifier).changer(_url.text);
                        _message('${t('reglages.enregistrer')} ✓');
                      },
                      child: Text(t('reglages.enregistrer')),
                    ),
                  ),
                ]),
              ]),
            ),
            if (role != 'agriculteur') ...[
              const SizedBox(height: 14),
              Carte(
                titre: t('reglages.modeles'),
                icone: Icons.memory_rounded,
                ordre: 3,
                child: vueAsync(ref.watch(modelesProvider), reessayer: () => ref.invalidate(modelesProvider), (l) {
                  return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                    for (final m in l)
                      ListTile(
                        contentPadding: EdgeInsets.zero,
                        leading: CircleAvatar(backgroundColor: C.foret50, child: Text(m.info.nom.substring(0, 2).toUpperCase(), style: const TextStyle(color: C.foret700, fontWeight: FontWeight.w800))),
                        title: Text(t('modeles.${m.info.nom}')),
                        subtitle: Text('${m.info.nom} · v${m.info.version} · ${m.info.outil}', textDirection: TextDirection.ltr),
                        trailing: Icon(
                          (m.info.porteQualite ?? '').startsWith('échec') ? Icons.warning_amber_rounded : Icons.verified_rounded,
                          color: (m.info.porteQualite ?? '').startsWith('échec') ? C.attention : C.foret600,
                        ),
                      ),
                    if (role == 'admin') ...[
                      const SizedBox(height: 8),
                      FilledButton.icon(
                        onPressed: _recharge ? null : _recharger,
                        icon: _recharge
                            ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white))
                            : const Icon(Icons.sync_rounded),
                        label: Text(t('reglages.recharger')),
                      ),
                    ],
                  ]);
                }),
              ),
            ],
            const SizedBox(height: 14),
            OutlinedButton.icon(
              style: OutlinedButton.styleFrom(
                foregroundColor: C.alerte,
                side: const BorderSide(color: Color(0xFFFECDCA)),
                minimumSize: const Size.fromHeight(50),
                shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
              ),
              onPressed: () async {
                Navigator.pop(context);
                await ref.read(sessionProvider.notifier).deconnecter();
              },
              icon: const Icon(Icons.logout_rounded),
              label: Text(t('nav.deconnexion')),
            ),
            const SizedBox(height: 18),
            Text(t('reglages.apropos'), textAlign: TextAlign.center, style: txt.bodySmall?.copyWith(color: C.texteDoux, height: 1.5)),
          ]),
        ),
      ]),
    );
  }
}

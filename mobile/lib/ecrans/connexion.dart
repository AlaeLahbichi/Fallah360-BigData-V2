// Écran de connexion : logo, choix du profil (agriculteur, conseiller, admin), mot de passe.
import 'package:flutter/material.dart';
import 'package:flutter_animate/flutter_animate.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../api/client.dart';
import '../etat.dart';
import '../theme.dart';
import '../widgets/decor.dart';

class EcranConnexion extends ConsumerStatefulWidget {
  const EcranConnexion({super.key});
  @override
  ConsumerState<EcranConnexion> createState() => _EcranConnexionState();
}

class _EcranConnexionState extends ConsumerState<EcranConnexion> {
  static const _profils = [
    ('agriculteur', Icons.agriculture_rounded),
    ('conseiller', Icons.spa_rounded),
    ('admin', Icons.admin_panel_settings_rounded),
  ];
  // Version de test : mots de passe fournis à la compilation (--dart-define=MDP_TEST_<PROFIL>=…, lus dans .env par
  // `make mobile-test-apk`). Vides par défaut : rien n'est écrit dans le code, et une version normale ne remplit rien.
  static const _mdpTest = {
    'agriculteur': String.fromEnvironment('MDP_TEST_AGRICULTEUR'),
    'conseiller': String.fromEnvironment('MDP_TEST_CONSEILLER'),
    'admin': String.fromEnvironment('MDP_TEST_ADMIN'),
  };
  String _profil = 'agriculteur';
  final _mdp = TextEditingController();
  bool _cache = true, _enCours = false;
  String? _erreur;

  @override
  void initState() {
    super.initState();
    _remplirMdpTest(_profil);
  }

  /// Choisir un profil remplit son mot de passe (version de test seulement).
  void _choisirProfil(String role) => setState(() {
        _profil = role;
        _erreur = null;
        _remplirMdpTest(role);
      });

  void _remplirMdpTest(String role) {
    final mdp = _mdpTest[role] ?? '';
    if (mdp.isNotEmpty) _mdp.text = mdp;
  }

  @override
  void dispose() {
    _mdp.dispose();
    super.dispose();
  }

  Future<void> _connecter() async {
    final t = ref.read(trProvider);
    if (_mdp.text.isEmpty) {
      setState(() => _erreur = t('connexion.vide'));
      return;
    }
    setState(() {
      _enCours = true;
      _erreur = null;
    });
    try {
      await ref.read(sessionProvider.notifier).connecter(_profil, _mdp.text);
    } on ErreurApi catch (e) {
      if (mounted) setState(() => _erreur = e.injoignable ? t('commun.horsLigne') : e.message);
    } finally {
      if (mounted) setState(() => _enCours = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(trProvider);
    final txt = Theme.of(context).textTheme;
    final expiree = ref.watch(sessionExpireeProvider);
    final etiquette = txt.labelMedium?.copyWith(letterSpacing: 1.2, color: C.texteDoux, fontWeight: FontWeight.w700);
    return Scaffold(
      body: Stack(children: [
        const Positioned(left: 0, right: 0, bottom: 0, child: IgnorePointer(child: Paysage(hauteur: 150))),
        SafeArea(
          child: ListView(padding: const EdgeInsets.fromLTRB(22, 8, 22, 170), children: [
            Align(
              alignment: AlignmentDirectional.centerEnd,
              child: TextButton.icon(
                onPressed: () => ref.read(langueProvider.notifier).changer(t.rtl ? 'fr' : 'ar'),
                icon: const Icon(Icons.translate_rounded, size: 18),
                label: Text(t.rtl ? 'Français' : 'العربية'),
              ),
            ),
            const Center(child: LogoComplet(hauteur: 170))
                .animate()
                .fadeIn(duration: 600.ms)
                .scale(begin: const Offset(0.9, 0.9), curve: Curves.easeOutBack, duration: 700.ms),
            const SizedBox(height: 18),
            Text('${t('connexion.titre')} 👋', style: txt.headlineMedium).animate(delay: 150.ms).fadeIn().slideY(begin: 0.2),
            const SizedBox(height: 6),
            Text(t('connexion.intro'), style: txt.bodyLarge?.copyWith(color: C.texteDoux)).animate(delay: 220.ms).fadeIn(),
            if (expiree) ...[
              const SizedBox(height: 14),
              _Bandeau(texte: t('erreur.session'), couleur: C.attention, icone: Icons.timer_off_rounded),
            ],
            const SizedBox(height: 24),
            Text(t('connexion.profil').toUpperCase(), style: etiquette),
            const SizedBox(height: 10),
            Row(children: [
              for (final (i, (role, icone)) in _profils.indexed) ...[
                if (i > 0) const SizedBox(width: 10),
                Expanded(
                  child: _CarteProfil(
                    libelle: t('role.$role'),
                    icone: icone,
                    actif: _profil == role,
                    surTouche: () => _choisirProfil(role),
                  ).animate(delay: (280 + 70 * i).ms).fadeIn().slideY(begin: 0.25),
                ),
              ],
            ]),
            const SizedBox(height: 22),
            Text(t('connexion.motDePasse').toUpperCase(), style: etiquette),
            const SizedBox(height: 10),
            TextField(
              controller: _mdp,
              obscureText: _cache,
              autofillHints: const [AutofillHints.password],
              textInputAction: TextInputAction.go,
              onSubmitted: (_) => _connecter(),
              decoration: InputDecoration(
                prefixIcon: const Icon(Icons.lock_outline_rounded),
                suffixIcon: IconButton(
                  onPressed: () => setState(() => _cache = !_cache),
                  icon: Icon(_cache ? Icons.visibility_rounded : Icons.visibility_off_rounded),
                ),
              ),
            ),
            AnimatedSize(
              duration: const Duration(milliseconds: 250),
              child: _erreur == null
                  ? const SizedBox(width: double.infinity)
                  : Padding(
                      padding: const EdgeInsets.only(top: 12),
                      child: _Bandeau(texte: _erreur!, couleur: C.alerte, icone: Icons.error_outline_rounded).animate().shakeX(hz: 4, amount: 4),
                    ),
            ),
            const SizedBox(height: 22),
            FilledButton(
              onPressed: _enCours ? null : _connecter,
              child: AnimatedSwitcher(
                duration: const Duration(milliseconds: 200),
                child: _enCours
                    ? const SizedBox(width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2.5, color: Colors.white))
                    : Row(mainAxisSize: MainAxisSize.min, children: [
                        Text(t('connexion.bouton')),
                        const SizedBox(width: 8),
                        Icon(t.rtl ? Icons.arrow_back_rounded : Icons.arrow_forward_rounded, size: 20),
                      ]),
              ),
            ),
            const SizedBox(height: 22),
            for (final (i, (cle, icone)) in [
              ('connexion.atout1', Icons.wb_cloudy_rounded),
              ('connexion.atout2', Icons.water_rounded),
              ('connexion.atout3', Icons.water_drop_rounded),
            ].indexed)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 4),
                child: Row(children: [
                  Icon(icone, size: 18, color: C.eau600),
                  const SizedBox(width: 10),
                  Expanded(child: Text(t(cle), style: txt.bodyMedium?.copyWith(color: C.texteDoux))),
                ]),
              ).animate(delay: (500 + 90 * i).ms).fadeIn().slideX(begin: 0.1),
          ]),
        ),
      ]),
    );
  }
}

class _CarteProfil extends StatelessWidget {
  const _CarteProfil({required this.libelle, required this.icone, required this.actif, required this.surTouche});
  final String libelle;
  final IconData icone;
  final bool actif;
  final VoidCallback surTouche;

  @override
  Widget build(BuildContext context) => Semantics(
        selected: actif,
        button: true,
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 250),
          curve: Curves.easeOutCubic,
          decoration: BoxDecoration(
            color: actif ? C.foret50 : Colors.white,
            borderRadius: BorderRadius.circular(18),
            border: Border.all(color: actif ? C.foret600 : C.sable200, width: actif ? 2 : 1),
            boxShadow: actif ? [BoxShadow(color: C.foret600.withValues(alpha: 0.18), blurRadius: 14, offset: const Offset(0, 6))] : null,
          ),
          child: InkWell(
            borderRadius: BorderRadius.circular(18),
            onTap: surTouche,
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 14, horizontal: 6),
              child: Column(children: [
                AnimatedScale(
                  scale: actif ? 1.15 : 1,
                  duration: const Duration(milliseconds: 250),
                  child: Icon(icone, color: actif ? C.foret700 : C.texteDoux, size: 28),
                ),
                const SizedBox(height: 8),
                Text(libelle,
                    textAlign: TextAlign.center,
                    maxLines: 2,
                    style: Theme.of(context).textTheme.labelMedium?.copyWith(fontWeight: actif ? FontWeight.w700 : FontWeight.w500, color: actif ? C.foret900 : C.texteDoux)),
              ]),
            ),
          ),
        ),
      );
}

class _Bandeau extends StatelessWidget {
  const _Bandeau({required this.texte, required this.couleur, required this.icone});
  final String texte;
  final Color couleur;
  final IconData icone;
  @override
  Widget build(BuildContext context) => Semantics(
        liveRegion: true,
        child: Container(
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(color: couleur.withValues(alpha: 0.08), borderRadius: BorderRadius.circular(14), border: Border.all(color: couleur.withValues(alpha: 0.3))),
          child: Row(children: [
            Icon(icone, color: couleur, size: 20),
            const SizedBox(width: 10),
            Expanded(child: Text(texte, style: Theme.of(context).textTheme.bodySmall?.copyWith(color: couleur, fontWeight: FontWeight.w600, height: 1.4))),
          ]),
        ),
      );
}

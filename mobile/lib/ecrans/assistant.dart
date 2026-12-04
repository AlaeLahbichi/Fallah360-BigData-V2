// Assistant Fellah360 : bouton au-dessus des onglets du bas, qui ouvre une discussion avec le LLM (POST /assistant).
// Le LLM n'invente aucun chiffre : il appelle les modèles M1 à M4 de l'API. Quand une information manque
// (station, culture, date…), l'API renvoie une « demande » avec les choix possibles, affichés ici en boutons.
// Même fonctionnement que le site web (web/src/components/assistant.tsx).
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter_animate/flutter_animate.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../api/client.dart';
import '../etat.dart';
import '../theme.dart';

typedef DonneesAssistant = Map<String, dynamic>;
typedef _Envoyer = void Function(String texte, {DonneesAssistant? action});

class MessageAssistant {
  const MessageAssistant({required this.utilisateur, required this.texte, this.reponse, this.erreur = false});
  final bool utilisateur;
  final String texte;
  final DonneesAssistant? reponse;
  final bool erreur;
}

class Conversation {
  const Conversation({this.messages = const [], this.envoi = false});
  final List<MessageAssistant> messages;
  final bool envoi;
}

/// La conversation reste en mémoire tant que l'application est ouverte (fermer le panneau ne l'efface pas).
class ConversationNotifier extends Notifier<Conversation> {
  @override
  Conversation build() => const Conversation();

  void effacer() => state = const Conversation();

  Future<void> envoyer(String texte, {DonneesAssistant? action}) async {
    if (state.envoi || texte.trim().isEmpty) return;
    final historique = [...state.messages, MessageAssistant(utilisateur: true, texte: texte.trim())];
    state = Conversation(messages: historique, envoi: true);
    final valides = historique.where((m) => !m.erreur).toList();
    final corps = <String, Object?>{
      'langue': ref.read(langueProvider),
      'action': action,
      'messages': [
        for (final m in valides.sublist(math.max(0, valides.length - 12)))
          {'role': m.utilisateur ? 'user' : 'assistant', 'contenu': m.texte.length > 3900 ? m.texte.substring(0, 3900) : m.texte},
      ],
    };
    try {
      final r = await ref.read(apiProvider).post('/assistant', corps, const Duration(seconds: 90)) as DonneesAssistant;
      state = Conversation(messages: [...state.messages, MessageAssistant(utilisateur: false, texte: r['texte'] as String, reponse: r)]);
    } on ErreurApi catch (e) {
      final t = ref.read(trProvider);
      final message = e.injoignable ? t('commun.horsLigne') : t('assistant.erreur', {'erreur': e.message});
      state = Conversation(messages: [...state.messages, MessageAssistant(utilisateur: false, texte: message, erreur: true)]);
    }
  }
}

final conversationProvider = NotifierProvider<ConversationNotifier, Conversation>(ConversationNotifier.new);

/// Questions guidées proposées par l'API (dans la langue choisie).
final questionsAssistantProvider = FutureProvider<List<DonneesAssistant>>((ref) async {
  final j = await ref.watch(apiProvider).get('/assistant?langue=${ref.watch(langueProvider)}') as DonneesAssistant;
  return (j['questions'] as List).cast<DonneesAssistant>();
});

// --- code couleur de la plateforme ------------------------------------------------------------------------------
const _tons = <String, Color>{
  'seche': C.seche,
  'normale': C.normale,
  'humide': C.humide,
  'eau': C.eau500,
  'ok': C.foret500,
  'attention': C.attention,
  'alerte': C.alerte,
  'info': C.info,
  'neutre': C.texteDoux,
};
Color _ton(Object? t) => _tons[t] ?? C.texteDoux;

const _icones = <String, IconData>{
  'pluie': Icons.cloudy_snowing,
  'crue': Icons.waves_rounded,
  'barrage': Icons.water_drop_rounded,
  'culture': Icons.grass_rounded,
  'alerte': Icons.notifications_active_rounded,
  'historique': Icons.history_rounded,
};

/// Bouton « Assistant IA » posé au-dessus de la barre d'onglets.
class BoutonAssistant extends ConsumerWidget {
  const BoutonAssistant({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(trProvider);
    return Semantics(
      button: true,
      label: t('assistant.onglet'),
      child: DecoratedBox(
        decoration: BoxDecoration(
          gradient: const LinearGradient(colors: [C.foret800, C.foret700, C.eau700]),
          borderRadius: BorderRadius.circular(30),
          boxShadow: [BoxShadow(color: C.foret900.withValues(alpha: 0.35), blurRadius: 22, offset: const Offset(0, 10))],
        ),
        child: Material(
          type: MaterialType.transparency,
          child: InkWell(
            borderRadius: BorderRadius.circular(30),
            onTap: () => ouvrirAssistant(context),
            child: Padding(
              padding: const EdgeInsetsDirectional.fromSTEB(8, 8, 18, 8),
              child: Row(mainAxisSize: MainAxisSize.min, children: [
                Container(
                  width: 36,
                  height: 36,
                  decoration: BoxDecoration(color: Colors.white.withValues(alpha: 0.16), shape: BoxShape.circle, border: Border.all(color: Colors.white24)),
                  child: const Icon(Icons.auto_awesome_rounded, color: Colors.white, size: 19),
                )
                    .animate(onPlay: (c) => c.repeat(reverse: true))
                    .scaleXY(begin: 1, end: 1.08, duration: 1400.ms, curve: Curves.easeInOut),
                const SizedBox(width: 10),
                Text(t('assistant.onglet'), style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w700, fontSize: 14.5)),
              ]),
            ),
          ),
        ),
      ),
    ).animate().fadeIn(duration: 400.ms).slideY(begin: 0.6, curve: Curves.easeOutBack, duration: 600.ms);
  }
}

void ouvrirAssistant(BuildContext context) {
  showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    useSafeArea: true,
    backgroundColor: Colors.transparent,
    builder: (_) => const FractionallySizedBox(heightFactor: 0.94, child: PanneauAssistant()),
  );
}

class PanneauAssistant extends ConsumerStatefulWidget {
  const PanneauAssistant({super.key});
  @override
  ConsumerState<PanneauAssistant> createState() => _PanneauAssistantState();
}

class _PanneauAssistantState extends ConsumerState<PanneauAssistant> {
  final _saisie = TextEditingController();
  final _focus = FocusNode();
  final _defilement = ScrollController();

  @override
  void dispose() {
    _saisie.dispose();
    _focus.dispose();
    _defilement.dispose();
    super.dispose();
  }

  void _envoyer(String texte, {DonneesAssistant? action}) {
    _saisie.clear();
    ref.read(conversationProvider.notifier).envoyer(texte, action: action);
  }

  void _enBas() => WidgetsBinding.instance.addPostFrameCallback((_) {
        if (_defilement.hasClients) {
          _defilement.animateTo(_defilement.position.maxScrollExtent, duration: 350.ms, curve: Curves.easeOutCubic);
        }
      });

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(trProvider);
    final conv = ref.watch(conversationProvider);
    ref.listen(conversationProvider, (_, _) => _enBas());
    final txt = Theme.of(context).textTheme;

    return ClipRRect(
      borderRadius: const BorderRadius.vertical(top: Radius.circular(28)),
      child: Scaffold(
        backgroundColor: C.creme,
        body: Column(children: [
          // --- en-tête ---------------------------------------------------------------------------------------------
          Container(
            decoration: const BoxDecoration(gradient: LinearGradient(colors: [C.foret900, C.foret800, C.eau800], begin: Alignment.topLeft, end: Alignment.bottomRight)),
            padding: const EdgeInsets.fromLTRB(16, 10, 8, 14),
            child: Column(children: [
              Container(width: 38, height: 4, decoration: BoxDecoration(color: Colors.white30, borderRadius: BorderRadius.circular(4))),
              const SizedBox(height: 12),
              Row(children: [
                Container(
                  width: 44,
                  height: 44,
                  decoration: BoxDecoration(color: Colors.white.withValues(alpha: 0.12), borderRadius: BorderRadius.circular(15), border: Border.all(color: Colors.white24)),
                  child: const Icon(Icons.auto_awesome_rounded, color: Colors.white),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(t('assistant.titre'), style: txt.titleMedium?.copyWith(color: Colors.white)),
                    const SizedBox(height: 2),
                    Row(children: [
                      Container(width: 7, height: 7, decoration: const BoxDecoration(color: Color(0xFF34D399), shape: BoxShape.circle)),
                      const SizedBox(width: 6),
                      Flexible(child: Text(t('assistant.sousTitre'), style: txt.bodySmall?.copyWith(color: Colors.white70))),
                    ]),
                  ]),
                ),
                if (conv.messages.isNotEmpty)
                  IconButton(
                    tooltip: t('assistant.nouvelle'),
                    onPressed: ref.read(conversationProvider.notifier).effacer,
                    icon: const Icon(Icons.add_comment_outlined, color: Colors.white70),
                  ),
                IconButton(onPressed: () => Navigator.of(context).pop(), icon: const Icon(Icons.close_rounded, color: Colors.white70)),
              ]),
            ]),
          ),

          // --- fil de la discussion ----------------------------------------------------------------------------------
          Expanded(
            child: ListView(
              controller: _defilement,
              padding: const EdgeInsets.fromLTRB(14, 16, 14, 16),
              children: [
                if (conv.messages.isEmpty)
                  _Accueil(envoyer: _envoyer, ecrire: _focus.requestFocus)
                else
                  for (final (i, m) in conv.messages.indexed)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 14),
                      child: _Bulle(m: m, dernier: i == conv.messages.length - 1 && !conv.envoi, envoyer: _envoyer),
                    ),
                if (conv.envoi) const _Reflexion(),
              ],
            ),
          ),

          // --- saisie ------------------------------------------------------------------------------------------------
          Container(
            decoration: const BoxDecoration(color: Colors.white, border: Border(top: BorderSide(color: C.sable100))),
            padding: const EdgeInsets.fromLTRB(12, 10, 12, 8),
            child: SafeArea(
              top: false,
              child: Column(mainAxisSize: MainAxisSize.min, children: [
                Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
                  Expanded(
                    child: TextField(
                      controller: _saisie,
                      focusNode: _focus,
                      minLines: 1,
                      maxLines: 4,
                      maxLength: 1500,
                      textInputAction: TextInputAction.send,
                      onSubmitted: _envoyer,
                      decoration: InputDecoration(hintText: t('assistant.placeholder'), counterText: '', isDense: true),
                    ),
                  ),
                  const SizedBox(width: 8),
                  ValueListenableBuilder(
                    valueListenable: _saisie,
                    builder: (_, v, _) => _BoutonEnvoyer(actif: v.text.trim().isNotEmpty && !conv.envoi, surTouche: () => _envoyer(_saisie.text)),
                  ),
                ]),
                const SizedBox(height: 6),
                Row(mainAxisAlignment: MainAxisAlignment.center, children: [
                  const Icon(Icons.verified_user_outlined, size: 12, color: C.texteDoux),
                  const SizedBox(width: 4),
                  Flexible(child: Text(t('assistant.garantie'), textAlign: TextAlign.center, style: txt.labelSmall?.copyWith(color: C.texteDoux, fontSize: 10.5))),
                ]),
              ]),
            ),
          ),
        ]),
      ),
    );
  }
}

class _BoutonEnvoyer extends StatelessWidget {
  const _BoutonEnvoyer({required this.actif, required this.surTouche});
  final bool actif;
  final VoidCallback surTouche;
  @override
  Widget build(BuildContext context) => AnimatedOpacity(
        duration: 200.ms,
        opacity: actif ? 1 : 0.4,
        child: DecoratedBox(
          decoration: BoxDecoration(gradient: const LinearGradient(colors: [C.foret700, C.eau600]), borderRadius: BorderRadius.circular(16)),
          child: IconButton(onPressed: actif ? surTouche : null, icon: const Icon(Icons.arrow_upward_rounded, color: Colors.white)),
        ),
      );
}

class _Accueil extends ConsumerWidget {
  const _Accueil({required this.envoyer, required this.ecrire});
  final _Envoyer envoyer;
  final VoidCallback ecrire;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(trProvider);
    final txt = Theme.of(context).textTheme;
    final questions = ref.watch(questionsAssistantProvider);
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Container(
        padding: const EdgeInsets.all(18),
        decoration: BoxDecoration(
          gradient: const LinearGradient(colors: [C.foret50, Colors.white, C.eau50]),
          borderRadius: BorderRadius.circular(22),
          border: Border.all(color: C.sable100),
        ),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('${t('assistant.bonjour')} 👋', style: txt.titleLarge),
          const SizedBox(height: 6),
          Text(t('assistant.intro'), style: txt.bodyMedium?.copyWith(color: C.texteDoux, height: 1.45)),
        ]),
      ).animate().fadeIn().slideY(begin: 0.1),
      const SizedBox(height: 18),
      Text(t('assistant.questions').toUpperCase(), style: txt.labelSmall?.copyWith(color: C.texteDoux, fontWeight: FontWeight.w700, letterSpacing: 1.1)),
      const SizedBox(height: 8),
      ...switch (questions) {
        AsyncData(:final value) => [
            for (final (i, q) in value.indexed)
              Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: _CarteQuestion(
                  icone: _icones[q['icone']] ?? Icons.auto_awesome_rounded,
                  titre: q['titre'] as String,
                  badge: q['modele'] as String,
                  surTouche: () => envoyer(q['titre'] as String, action: {'outil': q['outil'], 'parametres': <String, Object?>{}}),
                ).animate(delay: (40 * i).ms).fadeIn().slideY(begin: 0.15),
              ),
          ],
        AsyncError(:final error) => [Text('$error', style: txt.bodySmall?.copyWith(color: C.alerte))],
        _ => [
            for (var i = 0; i < 4; i++)
              Container(height: 58, margin: const EdgeInsets.only(bottom: 8), decoration: BoxDecoration(color: C.sable100, borderRadius: BorderRadius.circular(18))),
          ],
      },
      Material(
        color: C.eau50,
        borderRadius: BorderRadius.circular(18),
        child: InkWell(
          borderRadius: BorderRadius.circular(18),
          onTap: ecrire,
          child: Container(
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(borderRadius: BorderRadius.circular(18), border: Border.all(color: C.eau200)),
            child: Row(children: [
              Container(
                width: 38,
                height: 38,
                decoration: BoxDecoration(color: C.eau600, borderRadius: BorderRadius.circular(12)),
                child: const Icon(Icons.edit_rounded, color: Colors.white, size: 19),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(t('assistant.autre'), style: txt.titleSmall?.copyWith(color: C.eau800, fontWeight: FontWeight.w700)),
                  Text(t('assistant.autreAide'), style: txt.bodySmall?.copyWith(color: C.eau700)),
                ]),
              ),
            ]),
          ),
        ),
      ),
    ]);
  }
}

class _CarteQuestion extends StatelessWidget {
  const _CarteQuestion({required this.icone, required this.titre, required this.badge, required this.surTouche});
  final IconData icone;
  final String titre, badge;
  final VoidCallback surTouche;
  @override
  Widget build(BuildContext context) => Material(
        color: Colors.white,
        borderRadius: BorderRadius.circular(18),
        child: InkWell(
          borderRadius: BorderRadius.circular(18),
          onTap: surTouche,
          child: Container(
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(borderRadius: BorderRadius.circular(18), border: Border.all(color: C.sable100)),
            child: Row(children: [
              Container(
                width: 38,
                height: 38,
                decoration: BoxDecoration(color: C.foret50, borderRadius: BorderRadius.circular(12)),
                child: Icon(icone, color: C.foret600, size: 20),
              ),
              const SizedBox(width: 12),
              Expanded(child: Text(titre, style: Theme.of(context).textTheme.bodyMedium?.copyWith(fontWeight: FontWeight.w600))),
              const SizedBox(width: 8),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 3),
                decoration: BoxDecoration(color: C.sable50, borderRadius: BorderRadius.circular(7), border: Border.all(color: C.sable200)),
                child: Text(badge, style: const TextStyle(fontSize: 10, fontWeight: FontWeight.w800, color: C.foret700)),
              ),
            ]),
          ),
        ),
      );
}

class _Reflexion extends ConsumerWidget {
  const _Reflexion();
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(trProvider);
    return Row(children: [
      const _Avatar(),
      const SizedBox(width: 10),
      Container(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 11),
        decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(18), border: Border.all(color: C.sable100)),
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          Text(t('assistant.reflexion'), style: Theme.of(context).textTheme.bodySmall?.copyWith(color: C.texteDoux)),
          const SizedBox(width: 8),
          for (var i = 0; i < 3; i++)
            Container(width: 6, height: 6, margin: const EdgeInsets.symmetric(horizontal: 1.5), decoration: const BoxDecoration(color: C.eau500, shape: BoxShape.circle))
                .animate(onPlay: (c) => c.repeat(reverse: true), delay: (180 * i).ms)
                .fade(begin: 0.25, end: 1, duration: 500.ms),
        ]),
      ),
    ]).animate().fadeIn();
  }
}

class _Avatar extends StatelessWidget {
  const _Avatar();
  @override
  Widget build(BuildContext context) => Container(
        width: 32,
        height: 32,
        decoration: BoxDecoration(gradient: const LinearGradient(colors: [C.foret600, C.eau600]), borderRadius: BorderRadius.circular(11)),
        child: const Icon(Icons.auto_awesome_rounded, color: Colors.white, size: 17),
      );
}

/// **gras** et puces « • » : le seul formatage que le LLM a le droit d'utiliser.
class _TexteRiche extends StatelessWidget {
  const _TexteRiche(this.texte, {this.couleur = C.texte});
  final String texte;
  final Color couleur;

  @override
  Widget build(BuildContext context) {
    final base = Theme.of(context).textTheme.bodyMedium?.copyWith(color: couleur, height: 1.45);
    final puce = RegExp(r'^\s*[•\-*]\s+');
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      for (final l in texte.split('\n'))
        if (l.trim().isEmpty)
          const SizedBox(height: 4)
        else
          Padding(
            padding: const EdgeInsets.only(bottom: 3),
            child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              if (puce.hasMatch(l))
                Container(
                  width: 5,
                  height: 5,
                  margin: const EdgeInsetsDirectional.only(top: 8, end: 8, start: 2),
                  decoration: const BoxDecoration(color: C.foret400, shape: BoxShape.circle),
                ),
              Expanded(
                child: Text.rich(TextSpan(style: base, children: [
                  for (final (i, m) in l.replaceFirst(puce, '').split('**').indexed)
                    TextSpan(text: m, style: i.isOdd ? const TextStyle(fontWeight: FontWeight.w800, color: C.foret950) : null),
                ])),
              ),
            ]),
          ),
    ]);
  }
}

class _Bulle extends ConsumerWidget {
  const _Bulle({required this.m, required this.dernier, required this.envoyer});
  final MessageAssistant m;
  final bool dernier;
  final _Envoyer envoyer;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(trProvider);
    final txt = Theme.of(context).textTheme;
    if (m.utilisateur) {
      return Align(
        alignment: AlignmentDirectional.centerEnd,
        child: Container(
          constraints: BoxConstraints(maxWidth: MediaQuery.of(context).size.width * 0.78),
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
          decoration: const BoxDecoration(
            gradient: LinearGradient(colors: [C.foret700, C.eau700]),
            borderRadius: BorderRadiusDirectional.only(
              topStart: Radius.circular(18),
              topEnd: Radius.circular(18),
              bottomStart: Radius.circular(18),
              bottomEnd: Radius.circular(6),
            ),
          ),
          child: Text(m.texte, style: txt.bodyMedium?.copyWith(color: Colors.white)),
        ),
      ).animate().fadeIn(duration: 250.ms).slideX(begin: 0.08);
    }

    final r = m.reponse;
    final demande = r?['demande'] as DonneesAssistant?;
    final fiches = ((r?['fiches'] as List?) ?? const []).cast<DonneesAssistant>();
    final suggestions = ((r?['suggestions'] as List?) ?? const []).cast<DonneesAssistant>();
    return Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
      const _Avatar(),
      const SizedBox(width: 10),
      Expanded(
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Container(
            padding: const EdgeInsets.all(14),
            decoration: BoxDecoration(
              color: m.erreur ? const Color(0xFFFEF3F2) : Colors.white,
              borderRadius: const BorderRadiusDirectional.only(
                topStart: Radius.circular(6),
                topEnd: Radius.circular(18),
                bottomStart: Radius.circular(18),
                bottomEnd: Radius.circular(18),
              ),
              border: Border.all(color: m.erreur ? const Color(0xFFFECDCA) : C.sable100),
            ),
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              _TexteRiche(m.texte, couleur: m.erreur ? C.alerte : C.texte),
              if (demande != null && dernier) _Choix(demande: demande, envoyer: envoyer),
            ]),
          ),
          for (final f in fiches) Padding(padding: const EdgeInsets.only(top: 10), child: _CarteFiche(fiche: f)),
          if (r != null && demande == null && fiches.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Row(children: [
                Icon(r['source'] == 'llm' ? Icons.smart_toy_outlined : Icons.verified_user_outlined, size: 14, color: C.texteDoux),
                const SizedBox(width: 5),
                Flexible(
                  child: Text(
                    '${r['source'] == 'llm' ? t('assistant.redigePar') : t('assistant.resumeAuto')} · ${t.nombre(((r['duree_ms'] as num?) ?? 0) / 1000)} s',
                    style: txt.labelSmall?.copyWith(color: C.texteDoux),
                  ),
                ),
              ]),
            ),
          if (dernier && suggestions.isNotEmpty) ...[
            const SizedBox(height: 10),
            Text(t('assistant.suite').toUpperCase(), style: txt.labelSmall?.copyWith(color: C.texteDoux, fontWeight: FontWeight.w700, letterSpacing: 1)),
            const SizedBox(height: 6),
            Wrap(spacing: 6, runSpacing: 6, children: [
              for (final s in suggestions)
                ActionChip(
                  avatar: const Icon(Icons.arrow_forward_rounded, size: 15, color: C.eau700),
                  label: Text(s['libelle'] as String, style: const TextStyle(color: C.eau800, fontSize: 12.5, fontWeight: FontWeight.w600)),
                  backgroundColor: C.eau50,
                  side: const BorderSide(color: C.eau200),
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
                  onPressed: () => envoyer(s['libelle'] as String, action: {'outil': s['outil'], 'parametres': s['parametres'] ?? <String, Object?>{}}),
                ),
            ]),
          ],
        ]),
      ),
    ]).animate().fadeIn(duration: 300.ms).slideY(begin: 0.06);
  }
}

/// Choix d'une information manquante : boutons, recherche (longues listes), date ou année.
class _Choix extends ConsumerStatefulWidget {
  const _Choix({required this.demande, required this.envoyer});
  final DonneesAssistant demande;
  final _Envoyer envoyer;
  @override
  ConsumerState<_Choix> createState() => _ChoixState();
}

class _ChoixState extends ConsumerState<_Choix> {
  String _filtre = '';

  static String _simple(String s) => s
      .toLowerCase()
      .replaceAll(RegExp('[éèêë]'), 'e')
      .replaceAll(RegExp('[àâä]'), 'a')
      .replaceAll(RegExp('[îï]'), 'i')
      .replaceAll(RegExp('[ôö]'), 'o')
      .replaceAll(RegExp('[ûüù]'), 'u');

  void _choisir(Object valeur, String libelle) {
    final d = widget.demande;
    widget.envoyer(libelle, action: {
      'outil': d['outil'],
      'parametres': {...(d['parametres'] as Map? ?? const {}), d['champ'] as String: valeur},
    });
  }

  Future<void> _autre() async {
    final d = widget.demande;
    final t = ref.read(trProvider);
    if (d['genre'] == 'date') {
      final mini = DateTime.tryParse('${d['minimum'] ?? ''}'.split(' ').first) ?? DateTime(1981);
      final maxi = DateTime.tryParse('${d['maximum'] ?? ''}'.split(' ').first) ?? DateTime.now();
      final choisi = await showDatePicker(context: context, firstDate: mini, lastDate: maxi, initialDate: maxi);
      if (choisi != null) {
        final iso = choisi.toIso8601String().substring(0, 10);
        _choisir(iso, t.date(iso));
      }
      return;
    }
    final mini = int.tryParse('${d['minimum']}') ?? 1967, maxi = int.tryParse('${d['maximum']}') ?? 2024;
    if (!mounted) return;
    final annee = await showDialog<int>(
      context: context,
      builder: (c) => SimpleDialog(
        title: Text(t('assistant.autreAnnee')),
        children: [
          SizedBox(
            height: 320,
            width: 260,
            child: ListView(children: [
              for (var a = maxi; a >= mini; a--) ListTile(title: Text('$a-${a + 1}'), onTap: () => Navigator.of(c).pop(a)),
            ]),
          ),
        ],
      ),
    );
    if (annee != null) _choisir(annee, '$annee-${annee + 1}');
  }

  @override
  Widget build(BuildContext context) {
    final t = ref.watch(trProvider);
    final opts = ((widget.demande['options'] as List?) ?? const []).cast<DonneesAssistant>();
    final longue = opts.length > 10;
    final f = _simple(_filtre.trim());
    final visibles = (f.isEmpty ? opts : opts.where((o) => _simple(o['libelle'] as String).contains(f))).take(longue ? 18 : opts.length).toList();
    final libre = widget.demande['genre'] == 'date' || widget.demande['genre'] == 'annee';

    return Padding(
      padding: const EdgeInsets.only(top: 12),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        if (longue) ...[
          TextField(
            onChanged: (v) => setState(() => _filtre = v),
            decoration: InputDecoration(hintText: t('assistant.chercher'), prefixIcon: const Icon(Icons.search_rounded), isDense: true),
          ),
          const SizedBox(height: 10),
        ],
        Wrap(spacing: 8, runSpacing: 8, children: [
          for (final o in visibles)
            ActionChip(
              label: Text(o['libelle'] as String, style: const TextStyle(color: C.foret800, fontWeight: FontWeight.w600)),
              backgroundColor: Colors.white,
              side: const BorderSide(color: C.foret200),
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
              onPressed: () => _choisir(o['valeur'] as Object, o['libelle'] as String),
            ),
          if (libre)
            ActionChip(
              avatar: const Icon(Icons.calendar_month_rounded, size: 16, color: C.eau700),
              label: Text(widget.demande['genre'] == 'date' ? t('assistant.autreDate') : t('assistant.autreAnnee'),
                  style: const TextStyle(color: C.eau800, fontWeight: FontWeight.w600)),
              backgroundColor: C.eau50,
              side: const BorderSide(color: C.eau200),
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
              onPressed: _autre,
            ),
        ]),
      ]),
    ).animate().fadeIn(duration: 300.ms);
  }
}

/// Résultat d'un modèle en petite carte : lignes, barres et répartition sèche / normale / humide.
class _CarteFiche extends ConsumerWidget {
  const _CarteFiche({required this.fiche});
  final DonneesAssistant fiche;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = ref.watch(trProvider);
    final txt = Theme.of(context).textTheme;
    final lignes = ((fiche['lignes'] as List?) ?? const []).cast<DonneesAssistant>();
    final repartition = lignes.map((l) => l['segments'] as List?).whereType<List>().firstOrNull?.cast<DonneesAssistant>();
    final onglet = switch (fiche['lien']) { '/saison' => 1, '/eau' => 2, '/rendement' => 3, '/alertes' => 4, _ => null };

    return Container(
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: C.sable100),
        boxShadow: [BoxShadow(color: C.foret900.withValues(alpha: 0.06), blurRadius: 16, offset: const Offset(0, 6))],
      ),
      clipBehavior: Clip.antiAlias,
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Container(
          padding: const EdgeInsets.fromLTRB(14, 12, 12, 12),
          decoration: const BoxDecoration(gradient: LinearGradient(colors: [C.foret50, C.eau50])),
          child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(fiche['titre'] as String, style: txt.titleSmall?.copyWith(fontWeight: FontWeight.w700, color: C.foret900)),
                if (fiche['sous_titre'] != null) Text(fiche['sous_titre'] as String, style: txt.bodySmall?.copyWith(color: C.texteDoux)),
              ]),
            ),
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
              decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(8), border: Border.all(color: C.foret200)),
              child: Text(fiche['modele'] as String, style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w800, color: C.foret700)),
            ),
          ]),
        ),
        Padding(
          padding: const EdgeInsets.fromLTRB(14, 10, 14, 12),
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            for (final l in lignes) ...[
              Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(l['libelle'] as String, style: txt.bodySmall?.copyWith(color: C.texteDoux, fontWeight: FontWeight.w600)),
                const SizedBox(width: 10),
                Expanded(
                  child: Text(l['valeur'] as String, textAlign: TextAlign.end, style: txt.bodyMedium?.copyWith(color: _ton(l['ton']), fontWeight: FontWeight.w800)),
                ),
              ]),
              if (l['segments'] != null)
                Padding(
                  padding: const EdgeInsets.only(top: 6),
                  child: ClipRRect(
                    borderRadius: BorderRadius.circular(6),
                    child: SizedBox(
                      height: 9,
                      child: Row(children: [
                        for (final s in (l['segments'] as List).cast<DonneesAssistant>())
                          Expanded(
                            flex: math.max(1, (((s['part'] as num?) ?? 0) * 1000).round()),
                            child: Container(margin: const EdgeInsets.symmetric(horizontal: 1), color: _ton(s['ton'])),
                          ),
                      ]),
                    ),
                  ),
                )
              else if (l['part'] != null)
                Padding(
                  padding: const EdgeInsets.only(top: 6),
                  child: ClipRRect(
                    borderRadius: BorderRadius.circular(6),
                    child: TweenAnimationBuilder<double>(
                      tween: Tween(begin: 0, end: (l['part'] as num).toDouble().clamp(0, 1)),
                      duration: 800.ms,
                      curve: Curves.easeOutCubic,
                      builder: (_, v, _) => LinearProgressIndicator(value: v, minHeight: 8, backgroundColor: C.sable100, color: _ton(l['ton'])),
                    ),
                  ),
                ),
              if (l['detail'] != null)
                Padding(padding: const EdgeInsets.only(top: 3), child: Text(l['detail'] as String, style: txt.labelSmall?.copyWith(color: C.texteDoux))),
              const SizedBox(height: 10),
            ],
            if (repartition != null)
              Wrap(spacing: 12, children: [
                for (final s in repartition)
                  Row(mainAxisSize: MainAxisSize.min, children: [
                    Container(width: 8, height: 8, decoration: BoxDecoration(color: _ton(s['ton']), shape: BoxShape.circle)),
                    const SizedBox(width: 4),
                    Text(s['libelle'] as String, style: txt.labelSmall?.copyWith(color: C.texteDoux)),
                  ]),
              ]),
          ]),
        ),
        if (fiche['note'] != null || onglet != null)
          Container(
            color: C.sable50,
            padding: const EdgeInsets.fromLTRB(14, 8, 6, 8),
            child: Row(children: [
              Expanded(child: Text((fiche['note'] as String?) ?? '', style: txt.labelSmall?.copyWith(color: C.texteDoux, height: 1.35))),
              if (onglet != null)
                TextButton(
                  onPressed: () {
                    Navigator.of(context).pop();
                    ref.read(ongletProvider.notifier).aller(onglet);
                  },
                  child: Text(t('assistant.voir'), style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w700)),
                ),
            ]),
          ),
      ]),
    ).animate().fadeIn(duration: 350.ms).slideY(begin: 0.08);
  }
}

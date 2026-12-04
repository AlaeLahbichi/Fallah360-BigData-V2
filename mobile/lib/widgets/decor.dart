// Décor animé : vagues d'eau, collines et soleil, logo goutte + feuille, bandeau d'en-tête des onglets.
import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../theme.dart';

/// Trois vagues qui défilent à des vitesses différentes (immobiles si l'utilisateur réduit les animations).
class Vagues extends StatefulWidget {
  const Vagues({super.key, this.hauteur = 56, this.couleurs = const [Color(0x3334A3D4), Color(0x4D6CC2E6), Color(0xFFFAF7F0)]});
  final double hauteur;
  final List<Color> couleurs;

  @override
  State<Vagues> createState() => _VaguesState();
}

class _VaguesState extends State<Vagues> with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController(vsync: this, duration: const Duration(seconds: 9));

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (MediaQuery.of(context).disableAnimations) {
      _c.stop();
    } else if (!_c.isAnimating) {
      _c.repeat();
    }
  }

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => SizedBox(
        height: widget.hauteur,
        width: double.infinity,
        child: AnimatedBuilder(
          animation: _c,
          builder: (_, _) => CustomPaint(painter: _PeintreVagues(_c.value, widget.couleurs)),
        ),
      );
}

class _PeintreVagues extends CustomPainter {
  _PeintreVagues(this.t, this.couleurs);
  final double t;
  final List<Color> couleurs;

  @override
  void paint(Canvas canvas, Size s) {
    for (var i = 0; i < couleurs.length; i++) {
      final amplitude = s.height * (0.16 - i * 0.03);
      final base = s.height * (0.35 + i * 0.2);
      final vitesse = i.isEven ? 1.0 : -1.0;
      final phase = i * 1.7;
      final p = Path()..moveTo(0, s.height);
      for (double x = 0; x <= s.width; x += 4) {
        final y = base + amplitude * math.sin(2 * math.pi * (x / s.width * 1.3 + t * vitesse) + phase);
        p.lineTo(x, y);
      }
      p
        ..lineTo(s.width, s.height)
        ..close();
      canvas.drawPath(p, Paint()..color = couleurs[i]);
    }
  }

  @override
  bool shouldRepaint(_PeintreVagues old) => old.t != t;
}

/// L'emblème du logo (le fermier et ses champs) sur une pastille blanche.
class Logo extends StatelessWidget {
  const Logo({super.key, this.largeur = 64});
  final double largeur;

  @override
  Widget build(BuildContext context) => Container(
        width: largeur,
        padding: EdgeInsets.all(largeur * 0.06),
        decoration: BoxDecoration(
          color: Colors.white,
          borderRadius: BorderRadius.circular(largeur * 0.22),
          boxShadow: [BoxShadow(color: C.foret900.withValues(alpha: 0.18), blurRadius: largeur * 0.25, offset: Offset(0, largeur * 0.06))],
        ),
        child: Image.asset('assets/images/embleme.png', fit: BoxFit.contain),
      );
}

/// Le logo complet, avec le nom et la devise : à poser sur un fond clair.
class LogoComplet extends StatelessWidget {
  const LogoComplet({super.key, this.hauteur = 150});
  final double hauteur;
  @override
  Widget build(BuildContext context) =>
      Image.asset('assets/images/logo.png', height: hauteur, fit: BoxFit.contain, semanticLabel: 'Fallah 360');
}

/// Collines, soleil qui respire et épis : l'illustration de l'écran de connexion.
class Paysage extends StatefulWidget {
  const Paysage({super.key, this.hauteur = 170});
  final double hauteur;
  @override
  State<Paysage> createState() => _PaysageState();
}

class _PaysageState extends State<Paysage> with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController(vsync: this, duration: const Duration(seconds: 6));

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (MediaQuery.of(context).disableAnimations) {
      _c.stop();
    } else if (!_c.isAnimating) {
      _c.repeat(reverse: true);
    }
  }

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => SizedBox(
        height: widget.hauteur,
        width: double.infinity,
        child: AnimatedBuilder(
          animation: _c,
          builder: (_, _) => CustomPaint(painter: _PeintrePaysage(Curves.easeInOut.transform(_c.value))),
        ),
      );
}

class _PeintrePaysage extends CustomPainter {
  _PeintrePaysage(this.t);
  final double t;

  @override
  void paint(Canvas canvas, Size s) {
    final soleil = Offset(s.width * 0.78, s.height * (0.3 - 0.04 * t));
    canvas.drawCircle(soleil, 34 + 4 * t, Paint()..color = C.ble400.withValues(alpha: 0.18));
    canvas.drawCircle(soleil, 22, Paint()..color = C.ble400);
    void colline(double base, double h, Color c, double decalage) {
      final p = Path()..moveTo(0, s.height);
      for (double x = 0; x <= s.width; x += 6) {
        p.lineTo(x, s.height * base - h * math.sin(math.pi * (x / s.width + decalage)));
      }
      p
        ..lineTo(s.width, s.height)
        ..close();
      canvas.drawPath(p, Paint()..color = c);
    }

    colline(0.78, 46, C.foret400.withValues(alpha: 0.55), 0.1);
    colline(0.9, 38, C.foret600.withValues(alpha: 0.8), -0.25);
    final tige = Paint()
      ..color = C.ble400
      ..strokeWidth = 2
      ..strokeCap = StrokeCap.round;
    for (var i = 0; i < 9; i++) {
      final x = s.width * (0.06 + i * 0.035);
      final pied = Offset(x, s.height * 0.97);
      final balance = math.sin(t * math.pi + i) * 5;
      final tete = Offset(x + balance, s.height * (0.7 - (i % 3) * 0.04));
      canvas.drawLine(pied, tete, tige);
      canvas.drawOval(Rect.fromCenter(center: tete, width: 5, height: 12), Paint()..color = C.ble400);
    }
  }

  @override
  bool shouldRepaint(_PeintrePaysage old) => old.t != t;
}

/// Bandeau en dégradé en haut de chaque onglet, avec les vagues en bas.
class EnTete extends StatelessWidget {
  const EnTete({super.key, required this.titre, this.intro, this.action, this.icone, this.bas});
  final String titre;
  final String? intro;
  final Widget? action;
  final IconData? icone;
  final Widget? bas;

  @override
  Widget build(BuildContext context) {
    final txt = Theme.of(context).textTheme;
    return Container(
      decoration: const BoxDecoration(
        gradient: LinearGradient(begin: Alignment.topLeft, end: Alignment.bottomRight, colors: [C.foret800, C.foret700, C.eau700]),
      ),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        SafeArea(
          bottom: false,
          child: Padding(
            padding: const EdgeInsetsDirectional.fromSTEB(20, 12, 12, 0),
            child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              if (icone != null) ...[
                Container(
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(color: Colors.white.withValues(alpha: 0.14), borderRadius: BorderRadius.circular(14)),
                  child: Icon(icone, color: Colors.white, size: 24),
                ),
                const SizedBox(width: 14),
              ],
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(titre, style: txt.headlineSmall?.copyWith(color: Colors.white)),
                  if (intro != null) ...[
                    const SizedBox(height: 6),
                    Text(intro!, style: txt.bodyMedium?.copyWith(color: Colors.white.withValues(alpha: 0.85), height: 1.4)),
                  ],
                ]),
              ),
              ?action,
            ]),
          ),
        ),
        if (bas != null) Padding(padding: const EdgeInsets.fromLTRB(16, 16, 16, 0), child: bas),
        const SizedBox(height: 8),
        const Vagues(hauteur: 34),
      ]),
    );
  }
}

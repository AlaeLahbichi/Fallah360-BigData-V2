// Graphiques : probabilités de saison, historique, jauge de crue, réservoir animé, courbes de débit,
// de réserve et barres de rendement. Les courbes restent de gauche à droite (axe du temps), même en arabe.
import 'dart:math' as math;

import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';

import '../api/modeles.dart';
import '../i18n.dart';
import '../theme.dart';

/// Demi-cercle animé : probabilité de crue.
class JaugeCrue extends StatelessWidget {
  const JaugeCrue({super.key, required this.p, required this.libelle, required this.t});
  final double p;
  final String libelle;
  final Tr t;

  @override
  Widget build(BuildContext context) {
    final couleur = p >= 0.5 ? C.alerte : (p >= 0.25 ? C.attention : C.eau500);
    return TweenAnimationBuilder<double>(
      tween: Tween(begin: 0, end: p),
      duration: const Duration(milliseconds: 1100),
      curve: Curves.easeOutCubic,
      builder: (context, v, _) => SizedBox(
        width: 220,
        height: 130,
        child: CustomPaint(
          painter: _PeintreJauge(v, couleur),
          child: Align(
            alignment: const Alignment(0, 0.9),
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              Text(t.pct(v), style: Theme.of(context).textTheme.displaySmall?.copyWith(color: couleur, fontSize: 34)),
              Text(libelle, style: Theme.of(context).textTheme.labelLarge?.copyWith(color: C.texteDoux)),
            ]),
          ),
        ),
      ),
    );
  }
}

class _PeintreJauge extends CustomPainter {
  _PeintreJauge(this.v, this.couleur);
  final double v;
  final Color couleur;

  @override
  void paint(Canvas canvas, Size s) {
    final r = Rect.fromCircle(center: Offset(s.width / 2, s.height - 6), radius: s.width / 2 - 12);
    final trait = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 16
      ..strokeCap = StrokeCap.round;
    canvas.drawArc(r, math.pi, math.pi, false, trait..color = C.sable100);
    canvas.drawArc(r, math.pi, math.pi * v.clamp(0.0, 1.0), false, trait..color = couleur);
  }

  @override
  bool shouldRepaint(_PeintreJauge old) => old.v != v || old.couleur != couleur;
}

/// Réservoir : l'eau monte jusqu'au taux de remplissage, avec une vague à la surface (ocre sous 20 %).
class Reservoir extends StatefulWidget {
  const Reservoir({super.key, required this.taux, this.largeur = 90, this.hauteur = 110, this.texte = true});
  final double taux; // en %
  final double largeur, hauteur;
  final bool texte;
  @override
  State<Reservoir> createState() => _ReservoirState();
}

class _ReservoirState extends State<Reservoir> with SingleTickerProviderStateMixin {
  late final AnimationController _vague = AnimationController(vsync: this, duration: const Duration(seconds: 3));

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (MediaQuery.of(context).disableAnimations) {
      _vague.stop();
    } else if (!_vague.isAnimating) {
      _vague.repeat();
    }
  }

  @override
  void dispose() {
    _vague.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final bas = widget.taux < 20;
    final couleur = bas ? C.ble500 : C.eau500;
    return TweenAnimationBuilder<double>(
      tween: Tween(begin: 0, end: (widget.taux / 100).clamp(0.0, 1.0)),
      duration: const Duration(milliseconds: 1200),
      curve: Curves.easeOutCubic,
      builder: (context, niveau, _) => Container(
        width: widget.largeur,
        height: widget.hauteur,
        decoration: BoxDecoration(
          color: C.eau50,
          borderRadius: BorderRadius.circular(widget.largeur * 0.22),
          border: Border.all(color: bas ? C.ble400 : C.eau200, width: 2),
        ),
        clipBehavior: Clip.antiAlias,
        child: Stack(children: [
          Positioned.fill(
            child: AnimatedBuilder(
              animation: _vague,
              builder: (_, _) => CustomPaint(painter: _PeintreEau(niveau, _vague.value, couleur)),
            ),
          ),
          if (widget.texte)
            Center(
              child: Text(
                '${widget.taux.round()} %',
                style: Theme.of(context).textTheme.titleLarge?.copyWith(
                  color: niveau > 0.5 ? Colors.white : C.foret900,
                  shadows: niveau > 0.5 ? [const Shadow(blurRadius: 6, color: Color(0x55000000))] : null,
                ),
              ),
            ),
        ]),
      ),
    );
  }
}

class _PeintreEau extends CustomPainter {
  _PeintreEau(this.niveau, this.t, this.couleur);
  final double niveau, t;
  final Color couleur;

  @override
  void paint(Canvas canvas, Size s) {
    final surface = s.height * (1 - niveau);
    for (final (i, alpha) in [(0, 0.45), (1, 1.0)].indexed) {
      final p = Path()..moveTo(0, s.height);
      for (double x = 0; x <= s.width; x += 3) {
        p.lineTo(x, surface + 4 * math.sin(2 * math.pi * (x / s.width + t + i * 0.4)));
      }
      p
        ..lineTo(s.width, s.height)
        ..close();
      canvas.drawPath(p, Paint()..color = couleur.withValues(alpha: alpha.$2));
    }
  }

  @override
  bool shouldRepaint(_PeintreEau old) => old.niveau != niveau || old.t != t || old.couleur != couleur;
}

// --- courbes (fl_chart) -----------------------------------------------------------------------------------------
FlTitlesData _titres(List<String> dates, Tr t, {String unite = ''}) => FlTitlesData(
      topTitles: const AxisTitles(),
      rightTitles: const AxisTitles(),
      leftTitles: AxisTitles(
        sideTitles: SideTitles(
          showTitles: true,
          reservedSize: 40,
          getTitlesWidget: (v, meta) => SideTitleWidget(
            meta: meta,
            child: Text('${t.nombre(v, decimales: v.abs() < 10 && v != v.roundToDouble() ? 1 : 0)}$unite', style: const TextStyle(fontSize: 10, color: C.texteDoux)),
          ),
        ),
      ),
      bottomTitles: AxisTitles(
        sideTitles: SideTitles(
          showTitles: true,
          reservedSize: 26,
          interval: 1,
          getTitlesWidget: (v, meta) {
            final i = v.toInt();
            if (i < 0 || i >= dates.length || (dates.length - 1 - i) % (dates.length > 14 ? 5 : 3) != 0) return const SizedBox();
            final p = dates[i].split('-');
            return SideTitleWidget(meta: meta, child: Text('${int.parse(p[2])}/${int.parse(p[1])}', style: const TextStyle(fontSize: 10, color: C.texteDoux)));
          },
        ),
      ),
    );

FlGridData get _grille => FlGridData(
      drawVerticalLine: false,
      getDrawingHorizontalLine: (_) => const FlLine(color: C.sable100, strokeWidth: 1),
    );

LineChartBarData _ligne(List<FlSpot> pts, Color c, {double largeur = 2.5, bool courbe = true, bool points = false}) => LineChartBarData(
      spots: pts,
      isCurved: courbe,
      preventCurveOverShooting: true,
      color: c,
      barWidth: largeur,
      dotData: FlDotData(
        show: points,
        getDotPainter: (_, _, _, _) => FlDotCirclePainter(radius: 4, color: C.foret900, strokeWidth: 2, strokeColor: Colors.white),
      ),
    );

/// Débit des 14 derniers jours : fourchette q10–q90, médiane, débit observé.
class CourbeDebit extends StatelessWidget {
  const CourbeDebit({super.key, required this.donnees, required this.t});
  final List<ReponseDebit> donnees;
  final Tr t;

  @override
  Widget build(BuildContext context) {
    FlSpot pt(int i, double? y) => y == null ? FlSpot.nullSpot : FlSpot(i.toDouble(), y);
    final obs = [for (final (i, d) in donnees.indexed) pt(i, d.observe)];
    return Directionality(
      textDirection: TextDirection.ltr,
      child: SizedBox(
        height: 210,
        child: LineChart(
          LineChartData(
            minY: 0,
            gridData: _grille,
            borderData: FlBorderData(show: false),
            titlesData: _titres([for (final d in donnees) d.datePrevue], t),
            lineBarsData: [
              _ligne([for (final (i, d) in donnees.indexed) pt(i, d.q10)], Colors.transparent, largeur: 0),
              _ligne([for (final (i, d) in donnees.indexed) pt(i, d.q90)], Colors.transparent, largeur: 0),
              _ligne([for (final (i, d) in donnees.indexed) pt(i, d.q50)], C.eau600),
              _ligne(obs, Colors.transparent, largeur: 0, courbe: false, points: true),
            ],
            betweenBarsData: [BetweenBarsData(fromIndex: 0, toIndex: 1, color: C.eau300.withValues(alpha: 0.35))],
            lineTouchData: LineTouchData(
              touchTooltipData: LineTouchTooltipData(
                getTooltipColor: (_) => C.foret900,
                getTooltipItems: (spots) => [
                  for (final s in spots)
                    s.barIndex == 2
                        ? LineTooltipItem('${t.date(donnees[s.x.toInt()].datePrevue, court: true)}\n${t.nombre(s.y, decimales: 2)} m³/s',
                            const TextStyle(color: Colors.white, fontWeight: FontWeight.w600, fontSize: 12))
                        : (s.barIndex == 3
                            ? LineTooltipItem('${t('commun.observe')} ${t.nombre(s.y, decimales: 2)}', const TextStyle(color: C.eau200, fontSize: 11))
                            : null),
                ],
              ),
            ),
          ),
          duration: const Duration(milliseconds: 500),
        ),
      ),
    );
  }
}

/// Réserve d'un barrage sur 3 semaines : réserve prévue à J+7, fourchette et réserve observée.
class CourbeReserve extends StatelessWidget {
  const CourbeReserve({super.key, required this.donnees, required this.t});
  final List<ReponseBarrage> donnees;
  final Tr t;

  @override
  Widget build(BuildContext context) {
    FlSpot pt(int i, double? y) => y == null ? FlSpot.nullSpot : FlSpot(i.toDouble(), y);
    final valeurs = [for (final d in donnees) ...[d.bas, d.haut, d.reserveJ7, ?d.observeJ7]];
    final mini = valeurs.reduce(math.min), maxi = valeurs.reduce(math.max);
    final marge = math.max((maxi - mini) * 0.15, 0.5);
    return Directionality(
      textDirection: TextDirection.ltr,
      child: SizedBox(
        height: 210,
        child: LineChart(
          LineChartData(
            minY: math.max(0, mini - marge),
            maxY: maxi + marge,
            gridData: _grille,
            borderData: FlBorderData(show: false),
            titlesData: _titres([for (final d in donnees) d.datePrevue], t),
            lineBarsData: [
              _ligne([for (final (i, d) in donnees.indexed) pt(i, d.bas)], Colors.transparent, largeur: 0),
              _ligne([for (final (i, d) in donnees.indexed) pt(i, d.haut)], Colors.transparent, largeur: 0),
              _ligne([for (final (i, d) in donnees.indexed) pt(i, d.reserveJ7)], C.eau600),
              _ligne([for (final (i, d) in donnees.indexed) pt(i, d.observeJ7)], Colors.transparent, largeur: 0, courbe: false, points: true),
            ],
            betweenBarsData: [BetweenBarsData(fromIndex: 0, toIndex: 1, color: C.eau300.withValues(alpha: 0.35))],
            lineTouchData: LineTouchData(
              touchTooltipData: LineTouchTooltipData(
                getTooltipColor: (_) => C.foret900,
                getTooltipItems: (spots) => [
                  for (final s in spots)
                    s.barIndex == 2
                        ? LineTooltipItem('${t.date(donnees[s.x.toInt()].datePrevue, court: true)}\n${t.nombre(s.y, decimales: 2)} Mm³',
                            const TextStyle(color: Colors.white, fontWeight: FontWeight.w600, fontSize: 12))
                        : (s.barIndex == 3
                            ? LineTooltipItem('${t('commun.observe')} ${t.nombre(s.y, decimales: 2)}', const TextStyle(color: C.eau200, fontSize: 11))
                            : null),
                ],
              ),
            ),
          ),
          duration: const Duration(milliseconds: 500),
        ),
      ),
    );
  }
}

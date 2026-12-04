// Saison en cours (M3) : lecture de la réponse de l'API, et écran « Ma saison » (pluie, 3 scénarios, production).
import 'package:fellah360/api/modeles.dart';
import 'package:fellah360/ecrans/rendement_en_cours.dart';
import 'package:fellah360/etat.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:shared_preferences/shared_preferences.dart';

Json scenario(String nom, double ecart, double t) => {
      'scenario': nom,
      'pluie_saison_mm': 180.0,
      'ecart_rendement_pct': ecart,
      'fourchette_pct': {'bas': ecart - 37, 'haut': ecart + 38},
      'rendement_t_ha': t,
    };

final reponse = <String, dynamic>{
  'modele': {'nom': 'm3_rendement', 'version': '1', 'outil': 'flaml', 'execution': 'flaml-lgbm-300', 'porte_qualite': 'ok'},
  'produit': 'Blé tendre',
  'filiere': 'Céréales',
  'type_culture': 'pluviale',
  'saison': 2026,
  'date': '2026-12-03',
  'derniere_saison_connue': 2021,
  'rendement_moyen_t_ha': 1.989,
  'hypotheses': {'ecart_surface_pct': 0, 'ecart_n_1': null},
  'climat': {
    'source': 'NASA POWER',
    'observe_jusqu_au': '2026-11-30',
    'pluie_observee_mm': 53.8,
    'pluie_normale_a_date_mm': 105.5,
    'periodes': {
      'automne': {'observe_mm': 53.8, 'part_observee': 1.0, 'normale_mm': 105.5},
      'hiver': {'observe_mm': null, 'part_observee': 0.0, 'normale_mm': 64.0},
      'printemps': {'observe_mm': null, 'part_observee': 0.0, 'normale_mm': 63.9},
    },
  },
  'scenarios': [scenario('seche', -1.77, 1.954), scenario('normale', -0.55, 1.978), scenario('humide', 3.74, 2.063)],
  'avertissement': '…',
};

void main() {
  setUpAll(() => GoogleFonts.config.allowRuntimeFetching = false);

  test('lecture de la réponse saison en cours', () {
    final r = ReponseRendementEnCours.fromJson(reponse);
    expect(r.saison, 2026);
    expect(r.scenarios.map((s) => s.scenario), ['seche', 'normale', 'humide']);
    expect(r.periodes['hiver']!.observe, isNull);
    expect(r.periodes['automne']!.part, 1.0);
    expect(r.scenarios.last.rendement, 2.063);
  });

  testWidgets('écran Ma saison : pluie, trois scénarios, production pour ma surface', (tester) async {
    SharedPreferences.setMockInitialValues({'f360.langue': 'fr'});
    final prefs = await SharedPreferences.getInstance();
    await tester.binding.setSurfaceSize(const Size(420, 2600));
    await tester.pumpWidget(ProviderScope(
      overrides: [
        prefsProvider.overrideWithValue(prefs),
        rendementEnCoursProvider.overrideWith((ref, _) async => ReponseRendementEnCours.fromJson(reponse)),
      ],
      child: const MaterialApp(home: Scaffold(body: SingleChildScrollView(child: RendementEnCours(produit: 'Blé tendre', libelle: 'Blé tendre')))),
    ));
    await tester.pump(const Duration(seconds: 2));

    expect(find.text('Pluie depuis le 1er septembre'), findsOneWidget);
    for (final s in ['Sèche', 'Normale', 'Humide']) {
      expect(find.text(s), findsOneWidget);
    }
    expect(find.text('Production attendue'), findsNothing);
    await tester.enterText(find.byType(TextField), '5');
    await tester.pump(const Duration(seconds: 2));
    expect(find.text('Production attendue'), findsNWidgets(3));
    expect(find.text('≈ 9,9 t'), findsOneWidget);            // 1,978 t/ha × 5 ha (scénario normal)

    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(seconds: 2));
  });
}

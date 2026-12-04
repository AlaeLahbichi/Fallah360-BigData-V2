// Saison 2026-2027 : lecture des réponses M1 et M4 « saison en cours », et les deux écrans (scénarios, choix du mois).
import 'package:fellah360/api/modeles.dart';
import 'package:fellah360/ecrans/barrage_en_cours.dart';
import 'package:fellah360/ecrans/saison_en_cours.dart';
import 'package:fellah360/etat.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:shared_preferences/shared_preferences.dart';

const modele = {'nom': 'm1_saison', 'version': '1', 'outil': 'flaml', 'execution': null, 'porte_qualite': 'ok'};

Json scenarioSaison(String nom, int? annee, String classe) => {
      'scenario': nom,
      'annee_analogue': annee,
      'cumul_nasa_mm': 120.0,
      'classe_prevue': classe,
      'probabilites': {'seche': 0.3, 'normale': 0.36, 'humide': 0.34},
    };

final saison = <String, dynamic>{
  'modele': modele,
  'station': 'agadir',
  'saison': 2026,
  'date_decision': '03-01',
  'date': '2026-12-04',
  'etat': 'projection',
  'climat': {'source': 'NASA POWER', 'observe_jusqu_au': '2026-12-03', 'pluie_observee_mm': 40.2, 'pluie_normale_a_date_mm': 55.0},
  'etalonnage': {'facteur_sol_nasa': 1.12, 'seuil_jour_pluie_nasa_mm': 4.0},
  'scenarios': [scenarioSaison('seche', 2016, 'seche'), scenarioSaison('normale', 2011, 'normale'), scenarioSaison('humide', 2009, 'humide')],
  'avertissement': 'Avertissement saison',
};

Json scenarioBarrage(String nom, int? annee, double r) => {
      'scenario': nom,
      'annee_analogue': annee,
      'pluie_mm': 30.0,
      'reserve_mm3': r,
      'fourchette_mm3': {'bas': r - 4, 'haut': r + 4},
      'taux_remplissage_pct': 100 * r / 68.0,
      'trajectoire': [
        {'date': '2026-10-31', 'reserve_mm3': 30.3},
        {'date': '2026-11-07', 'reserve_mm3': 30.9},
        {'date': '2026-11-14', 'reserve_mm3': r},
      ],
    };

final barrage = <String, dynamic>{
  'modele': {...modele, 'nom': 'm4_barrages'},
  'barrage': 'lalla_takerkoust',
  'groupe': 'tensift',
  'capacite_mm3': 68.0,
  'saison': 2026,
  'mois': 1,
  'date_cible': '2027-01-31',
  'date': '2026-12-04',
  'etat': 'projection',
  'derniere_reserve': {'date': '2026-10-31', 'reserve_mm3': 30.3},
  'climat': {'source': 'NASA POWER', 'observe_jusqu_au': '2026-12-03'},
  'scenarios': [scenarioBarrage('seche', 2016, 31.5), scenarioBarrage('normale', 2011, 33.2), scenarioBarrage('humide', 2009, 35.0)],
  'avertissement': 'Avertissement barrage',
};

Future<void> monter(WidgetTester tester, List overrides, Widget enfant) async {
  SharedPreferences.setMockInitialValues({'f360.langue': 'fr'});
  final prefs = await SharedPreferences.getInstance();
  await tester.binding.setSurfaceSize(const Size(420, 2600));
  await tester.pumpWidget(ProviderScope(
    overrides: [prefsProvider.overrideWithValue(prefs), ...overrides.cast()],
    child: MaterialApp(home: Scaffold(body: SingleChildScrollView(child: enfant))),
  ));
  await tester.pump(const Duration(seconds: 2));
  await tester.pump(const Duration(seconds: 2)); // fin des animations lancées à l'arrivée des données
}

Future<void> demonter(WidgetTester tester) async {
  await tester.pumpWidget(const SizedBox());
  await tester.pump(const Duration(seconds: 2));
}

void main() {
  setUpAll(() => GoogleFonts.config.allowRuntimeFetching = false);

  test('lecture des réponses saison en cours (M1, M4)', () {
    final s = ReponseSaisonEnCours.fromJson(saison);
    expect(s.etat, 'projection');
    expect(s.scenarios.map((x) => x.anneeAnalogue), [2016, 2011, 2009]);
    expect(s.facteurSol, 1.12);
    final b = ReponseBarrageEnCours.fromJson(barrage);
    expect(b.derniereReserve.reserve, 30.3);
    expect(b.scenarios[1].trajectoire.length, 3);
    expect(b.scenarios[2].haut, 39.0);
  });

  test('mois de la saison 2026-2027', () {
    expect(moisParDefaut(DateTime(2026, 12, 4)), 12);
    expect(moisParDefaut(DateTime(2026, 5, 1)), 9);
    expect(moisParDefaut(DateTime(2027, 10, 1)), 8);
    expect(moisSaison.first, 9);
    expect(moisSaison.last, 8);
  });

  testWidgets('écran saison 2026-2027 : pluie observée et trois scénarios', (tester) async {
    await monter(tester, [saisonEnCoursProvider.overrideWith((ref, _) async => ReponseSaisonEnCours.fromJson(saison))],
        const SaisonEnCours(station: 'agadir', date: '03-01'));
    expect(find.text('Pluie depuis le 1er septembre'), findsOneWidget);
    expect(find.text('Observé + scénarios'), findsOneWidget);
    expect(find.text('40 mm'), findsOneWidget);
    expect(find.text('comme en 2016–2017'), findsOneWidget);
    for (final c in ['Sèche', 'Normale', 'Humide']) {
      expect(find.text(c), findsNWidgets(5)); // pastille du scénario + classe prévue + une barre par carte (3)
    }
    expect(find.text('Avertissement saison'), findsOneWidget);
    await demonter(tester);
  });

  testWidgets('écran barrages 2026-2027 : réserve fin de mois, scénarios, choix du mois', (tester) async {
    int? choisi;
    await monter(tester, [barrageEnCoursProvider.overrideWith((ref, _) async => ReponseBarrageEnCours.fromJson(barrage))],
        BarrageEnCours(barrage: 'lalla_takerkoust', mois: 1, surMois: (m) => choisi = m));
    expect(find.text('Réserve prévue fin janvier 2027'), findsOneWidget);
    expect(find.text('33,2 Mm³'), findsNWidgets(2)); // chiffre principal (scénario normal) + sa tuile
    for (final c in ['Sèche', 'Normale', 'Humide']) {
      expect(find.text(c), findsWidgets);
    }
    expect(find.text('Avertissement barrage'), findsOneWidget);
    await tester.tap(find.text('octobre 2026'));
    expect(choisi, 10);
    await demonter(tester);
  });
}

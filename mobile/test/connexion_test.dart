// Test d'écran : sans session, l'application ouvre la connexion (logo, trois profils, mot de passe obligatoire).
import 'package:fellah360/etat.dart';
import 'package:fellah360/main.dart';
import 'package:fellah360/widgets/decor.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  setUpAll(() => GoogleFonts.config.allowRuntimeFetching = false);

  Future<void> lancer(WidgetTester tester, {String langue = 'fr'}) async {
    SharedPreferences.setMockInitialValues({'f360.langue': langue});
    final prefs = await SharedPreferences.getInstance();
    await tester.binding.setSurfaceSize(const Size(420, 1000));
    await tester.pumpWidget(ProviderScope(overrides: [prefsProvider.overrideWithValue(prefs)], child: const Fellah360()));
    await tester.pump(const Duration(seconds: 2));
  }

  // les animations en boucle laissent des minuteries : on démonte l'écran avant la fin du test
  Future<void> demonter(WidgetTester tester) async {
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(seconds: 2));
  }

  testWidgets('écran de connexion en français', (tester) async {
    await lancer(tester);
    expect(find.byType(LogoComplet), findsOneWidget);
    expect(find.text('Agriculteur'), findsOneWidget);
    expect(find.text('Conseiller agricole'), findsOneWidget);
    expect(find.text('Administrateur'), findsOneWidget);

    await tester.tap(find.text('Se connecter'));
    await tester.pump(const Duration(milliseconds: 500));
    expect(find.text('Saisissez votre mot de passe.'), findsOneWidget);
    await demonter(tester);
  });

  testWidgets('en arabe, l\'écran est de droite à gauche', (tester) async {
    await lancer(tester, langue: 'ar');
    expect(find.text('دخول'), findsOneWidget);
    expect(Directionality.of(tester.element(find.text('دخول'))), TextDirection.rtl);
    await demonter(tester);
  });
}

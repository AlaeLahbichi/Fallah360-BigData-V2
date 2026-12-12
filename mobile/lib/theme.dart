// Couleurs et typographie de Fellah360, reprises du site web (web/src/app/globals.css) :
// forêt (vert), eau (bleu), sable et blé ; trois couleurs de saison validées pour les daltoniens.
import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';

abstract final class C {
  static const creme = Color(0xFFFAF7F0);
  static const sable50 = Color(0xFFF8F4EA);
  static const sable100 = Color(0xFFF1E9D6);
  static const sable200 = Color(0xFFE5D7B5);
  static const foret50 = Color(0xFFEEF7F1);
  static const foret100 = Color(0xFFD6ECDD);
  static const foret200 = Color(0xFFAED8BC);
  static const foret300 = Color(0xFF7CBD95);
  static const foret400 = Color(0xFF4D9E70);
  static const foret500 = Color(0xFF2F8155);
  static const foret600 = Color(0xFF216744);
  static const foret700 = Color(0xFF1B5237);
  static const foret800 = Color(0xFF16412D);
  static const foret900 = Color(0xFF0F2E20);
  static const foret950 = Color(0xFF081A12);
  static const eau50 = Color(0xFFECF7FC);
  static const eau100 = Color(0xFFD3EDF8);
  static const eau200 = Color(0xFFA7DBF1);
  static const eau300 = Color(0xFF6CC2E6);
  static const eau400 = Color(0xFF34A3D4);
  static const eau500 = Color(0xFF1684B8);
  static const eau600 = Color(0xFF0F6A97);
  static const eau700 = Color(0xFF10557A);
  static const eau800 = Color(0xFF134864);
  static const ble400 = Color(0xFFF0A83A);
  static const ble500 = Color(0xFFD97706);
  static const ble600 = Color(0xFFB45F05);
  static const seche = Color(0xFFD97706);
  static const normale = Color(0xFF0D9488);
  static const humide = Color(0xFF1D4ED8);
  static const alerte = Color(0xFFB42318);
  static const attention = Color(0xFFB54708);
  static const info = Color(0xFF1D5FA8);
  static const texte = foret950;
  static const texteDoux = Color(0xFF4B5B52);
}

/// Trois tons (sec, normal, humide) réutilisés par les fiches de l'assistant.
const couleurClasse = {'seche': C.seche, 'normale': C.normale, 'humide': C.humide};
const fondClasse = {'seche': Color(0xFFFDF3E2), 'normale': Color(0xFFE3F5F3), 'humide': Color(0xFFE6ECFC)};
const iconeClasse = {'seche': Icons.wb_sunny_rounded, 'normale': Icons.cloud_rounded, 'humide': Icons.thunderstorm_rounded};

ThemeData construireTheme(String langue) {
  final schema = ColorScheme.fromSeed(
    seedColor: C.foret600,
    primary: C.foret700,
    secondary: C.eau600,
    surface: Colors.white,
    error: C.alerte,
  );
  final base = ThemeData(useMaterial3: true, colorScheme: schema, scaffoldBackgroundColor: C.creme);
  final corps = langue == 'ar'
      ? GoogleFonts.ibmPlexSansArabicTextTheme(base.textTheme)
      : GoogleFonts.plusJakartaSansTextTheme(base.textTheme);
  TextStyle titre(TextStyle? s) => langue == 'ar'
      ? GoogleFonts.ibmPlexSansArabic(textStyle: s, fontWeight: FontWeight.w700)
      : GoogleFonts.bricolageGrotesque(textStyle: s, fontWeight: FontWeight.w700);
  final textes = corps
      .copyWith(
        displaySmall: titre(corps.displaySmall),
        headlineMedium: titre(corps.headlineMedium),
        headlineSmall: titre(corps.headlineSmall),
        titleLarge: titre(corps.titleLarge),
        titleMedium: corps.titleMedium?.copyWith(fontWeight: FontWeight.w700),
      )
      .apply(bodyColor: C.texte, displayColor: C.texte);

  return base.copyWith(
    textTheme: textes,
    appBarTheme: const AppBarTheme(backgroundColor: Colors.transparent, foregroundColor: C.texte, elevation: 0),
    cardTheme: CardThemeData(
      color: Colors.white,
      elevation: 0,
      margin: EdgeInsets.zero,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(22), side: const BorderSide(color: C.sable100)),
    ),
    navigationBarTheme: NavigationBarThemeData(
      backgroundColor: Colors.white,
      indicatorColor: C.foret100,
      elevation: 0,
      height: 68,
      labelTextStyle: WidgetStateProperty.resolveWith(
        (s) => textes.labelSmall?.copyWith(
          fontWeight: s.contains(WidgetState.selected) ? FontWeight.w700 : FontWeight.w500,
          color: s.contains(WidgetState.selected) ? C.foret800 : C.texteDoux,
        ),
      ),
      iconTheme: WidgetStateProperty.resolveWith(
        (s) => IconThemeData(color: s.contains(WidgetState.selected) ? C.foret700 : C.texteDoux),
      ),
    ),
    chipTheme: ChipThemeData(
      backgroundColor: Colors.white,
      selectedColor: C.foret700,
      side: const BorderSide(color: C.sable200),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
      labelStyle: textes.labelLarge,
      secondaryLabelStyle: textes.labelLarge?.copyWith(color: Colors.white),
      checkmarkColor: Colors.white,
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: Colors.white,
      contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(16), borderSide: const BorderSide(color: C.sable200)),
      enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(16), borderSide: const BorderSide(color: C.sable200)),
      focusedBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(16), borderSide: const BorderSide(color: C.eau500, width: 2)),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        backgroundColor: C.foret700,
        foregroundColor: Colors.white,
        minimumSize: const Size.fromHeight(52),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
        textStyle: textes.titleMedium,
      ),
    ),
    snackBarTheme: SnackBarThemeData(
      behavior: SnackBarBehavior.floating,
      backgroundColor: C.foret900,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
    ),
  );
}

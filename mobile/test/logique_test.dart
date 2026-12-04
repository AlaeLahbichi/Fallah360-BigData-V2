// Tests de la logique (sans réseau) : traductions, dates, messages d'erreur, lecture des réponses de l'API.
import 'package:fellah360/api/client.dart';
import 'package:fellah360/api/modeles.dart';
import 'package:fellah360/ecrans/alertes.dart';
import 'package:fellah360/i18n.dart';
import 'package:fellah360/lieux.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('traductions', () {
    test('le français et l\'arabe ont les mêmes clés', () {
      expect(textesAr.keys.toSet(), textesFr.keys.toSet());
    });
    test('les mêmes variables {x} dans les deux langues', () {
      final variable = RegExp(r'\{(\w+)\}');
      for (final cle in textesFr.keys) {
        Set<String> vars(String s) => variable.allMatches(s).map((m) => m[1]!).toSet();
        expect(vars(textesAr[cle]!), vars(textesFr[cle]!), reason: cle);
      }
    });
    test('remplacement des variables et repli sur le français', () {
      expect(const Tr('fr')('saison.saisonDe', {'a': 2023, 'b': 2024}), 'Saison 2023–2024');
      expect(const Tr('ar')('cle.inconnue'), 'cle.inconnue');
    });
  });

  group('dates et nombres', () {
    test('ajouterJours traverse les mois et les années', () {
      expect(ajouterJours('2024-08-30', 2), '2024-09-01');
      expect(ajouterJours('2024-01-01', -1), '2023-12-31');
    });
    test('libellés de date', () {
      expect(const Tr('fr').dateDecision('11-01'), '1er novembre');
      expect(const Tr('fr').date('2024-08-30'), '30 août 2024');
      expect(const Tr('ar').dateDecision('03-01'), '1 مارس');
    });
    test('pourcentages et décimales à la française', () {
      expect(const Tr('fr').pct(0.625), '63 %');
      expect(const Tr('fr').nombre(34.84), '34,8');
      expect(const Tr('ar').nombre(34.84), '34.8');
    });
  });

  group('messages d\'erreur', () {
    test('detail de FastAPI', () => expect(messageErreur(401, {'detail': 'identifiant ou mot de passe incorrect'}), 'identifiant ou mot de passe incorrect'));
    test('erreur et liste de champs', () {
      expect(
        messageErreur(422, {
          'erreur': 'demande invalide',
          'details': [
            {'champ': 'date', 'message': 'format attendu AAAA-MM-JJ'},
          ],
        }),
        'demande invalide : date (format attendu AAAA-MM-JJ)',
      );
    });
    test('corps inconnu', () => expect(messageErreur(500, 'oups'), 'erreur 500'));
  });

  test('embellir remplace la clé de station par son nom', () {
    expect(embellir('ait_melloul : saison sèche prévue', 'fr'), 'Aït Melloul : saison sèche prévue');
    expect(embellir('agadir : x', 'ar'), 'أكادير : x');
    expect(embellir('message libre', 'fr'), 'message libre');
  });

  test('coordonnées des lieux dans la région (Souss-Massa et Tensift)', () {
    for (final l in [...stations.values, ...barrages.values]) {
      expect(l.lat, inInclusiveRange(29, 32));
      expect(l.lon, inInclusiveRange(-10, -7.5));
    }
  });

  group('lecture des réponses de l\'API', () {
    final modele = {'nom': 'm2_debit', 'version': 3, 'outil': 'h2o', 'execution': null, 'porte_qualite': 'ok'};
    test('débit, avec observation', () {
      final d = ReponseDebit.fromJson({
        'modele': modele,
        'station': 'ait_melloul',
        'date': '2024-08-29',
        'date_prevue': '2024-08-30',
        'crue_prevue': 'non',
        'probabilite_crue': 0.02,
        'debit_m3s': {'q10': 0, 'q50': 0.4, 'q90': 1.2},
        'observe': {'debit_m3s': 0.3, 'crue': 'non'},
      });
      expect(d.crue, isFalse);
      expect(d.q10, 0.0);
      expect(d.observe, 0.3);
      expect(d.modele.version, '3');
    });
    test('catalogue des périodes', () {
      final c = Catalogue({
        'saison': {
          'stations': {
            'agadir': {'debut': '1986', 'fin': '2024'},
          },
        },
        'debit': {
          'stations': {
            'talaint': {'debut': '1993-09-01', 'fin': '2024-08-30'},
          },
        },
        'barrages': {'barrages': <String, dynamic>{}},
        'rendement': {
          'saisons': {'debut': 2010, 'fin': 2021},
          'produits': ['Orge'],
        },
      });
      expect(c.saisons('agadir'), (1986, 2024));
      expect(c.periodeDebit('talaint').$2, '2024-08-30');
      expect(c.saisonsRendement, (2010, 2021));
      expect(c.produits, ['Orge']);
    });
  });
}

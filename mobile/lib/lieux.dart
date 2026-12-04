// Lieux suivis : noms lisibles et coordonnées (copiés de web/src/lib/lieux.ts, eux-mêmes tirés de params.yaml).
// Les clés sont celles de l'API (api/schemas.py).

class Lieu {
  const Lieu(this.nom, this.nomAr, this.lat, this.lon, this.detail, this.detailAr);
  final String nom, nomAr, detail, detailAr;
  final double lat, lon;
  String nomEn(String langue) => langue == 'ar' ? nomAr : nom;
  String detailEn(String langue) => langue == 'ar' ? detailAr : detail;
}

const stations = <String, Lieu>{
  'agadir': Lieu('Agadir', 'أكادير', 30.42, -9.58, 'Pluviomètre · Souss-Massa', 'مقياس المطر · سوس ماسة'),
  'ait_melloul': Lieu('Aït Melloul', 'أيت ملول', 30.3602, -9.4906, 'Oued Souss · pluie et débit', 'واد سوس · المطر والصبيب'),
  'talaint': Lieu('Talaint', 'تالعينت', 29.5214, -9.6942, 'Oued Massa · pluie et débit', 'واد ماسة · المطر والصبيب'),
  'ybt': Lieu('Youssef Ben Tachfine', 'يوسف بن تاشفين', 29.8026, -9.4464, 'Pluviomètre du barrage', 'مقياس مطر السد'),
};

const stationsDebit = ['ait_melloul', 'talaint'];

const barrages = <String, Lieu>{
  'yacoub_el_mansour': Lieu('Yacoub El Mansour', 'يعقوب المنصور', 31.14, -8.13, "Wirgane · oued N'Fis", 'ويركان · واد نفيس'),
  'lalla_takerkoust': Lieu('Lalla Takerkoust', 'للا تكركوست', 31.36, -8.13, "Oued N'Fis, aval", 'واد نفيس، السافلة'),
  'sidi_m_ben_slimane': Lieu('Sidi M. Ben Slimane', 'سيدي محمد بن سليمان', 31.3, -8.6, 'Tensift', 'تانسيفت'),
  'abou_el_abbass_sebti': Lieu('Abou El Abbass Sebti', 'أبو العباس السبتي', 31.1, -8.85, 'Chichaoua', 'شيشاوة'),
  'moulay_abderrahmane': Lieu('Moulay Abderrahmane', 'مولاي عبد الرحمن', 31.4, -9.45, 'Oued Ksob · Essaouira', 'واد القصب · الصويرة'),
};

const datesDecision = ['11-01', '12-01', '01-01', '02-01', '03-01'];

String nomLieu(String cle, String langue) => (stations[cle] ?? barrages[cle])?.nomEn(langue) ?? cle;

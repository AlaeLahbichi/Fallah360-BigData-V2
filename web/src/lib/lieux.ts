// Lieux suivis : noms lisibles et coordonnées (copiées de params.yaml : nasa_power.stations et
// nasa_power_tensift.stations). Les clés sont celles de l'API (api/schemas.py).

export type StationPluie = "agadir" | "ait_melloul" | "talaint" | "ybt";
export type StationDebit = "ait_melloul" | "talaint";
export type Barrage =
  | "abou_el_abbass_sebti"
  | "lalla_takerkoust"
  | "moulay_abderrahmane"
  | "sidi_m_ben_slimane"
  | "yacoub_el_mansour";
export type DateDecision = "11-01" | "12-01" | "01-01" | "02-01" | "03-01";

type Lieu = { nom: string; nomAr: string; lat: number; lon: number; detail: string; detailAr: string };

export const STATIONS: Record<StationPluie, Lieu> = {
  agadir: { nom: "Agadir", nomAr: "أكادير", lat: 30.42, lon: -9.58, detail: "Pluviomètre · Souss-Massa", detailAr: "مقياس المطر · سوس ماسة" },
  ait_melloul: { nom: "Aït Melloul", nomAr: "أيت ملول", lat: 30.3602, lon: -9.4906, detail: "Oued Souss · pluie et débit", detailAr: "واد سوس · المطر والصبيب" },
  talaint: { nom: "Talaint", nomAr: "تالعينت", lat: 29.5214, lon: -9.6942, detail: "Oued Massa · pluie et débit", detailAr: "واد ماسة · المطر والصبيب" },
  ybt: { nom: "Youssef Ben Tachfine", nomAr: "يوسف بن تاشفين", lat: 29.8026, lon: -9.4464, detail: "Pluviomètre du barrage", detailAr: "مقياس مطر السد" },
};

export const STATIONS_DEBIT: StationDebit[] = ["ait_melloul", "talaint"];
export const STATIONS_PLUIE = Object.keys(STATIONS) as StationPluie[];

export const BARRAGES: Record<Barrage, Lieu> = {
  yacoub_el_mansour: { nom: "Yacoub El Mansour", nomAr: "يعقوب المنصور", lat: 31.14, lon: -8.13, detail: "Wirgane · oued N'Fis", detailAr: "ويركان · واد نفيس" },
  lalla_takerkoust: { nom: "Lalla Takerkoust", nomAr: "للا تكركوست", lat: 31.36, lon: -8.13, detail: "Oued N'Fis, aval", detailAr: "واد نفيس، السافلة" },
  sidi_m_ben_slimane: { nom: "Sidi M. Ben Slimane", nomAr: "سيدي محمد بن سليمان", lat: 31.3, lon: -8.6, detail: "Tensift", detailAr: "تانسيفت" },
  abou_el_abbass_sebti: { nom: "Abou El Abbass Sebti", nomAr: "أبو العباس السبتي", lat: 31.1, lon: -8.85, detail: "Chichaoua", detailAr: "شيشاوة" },
  moulay_abderrahmane: { nom: "Moulay Abderrahmane", nomAr: "مولاي عبد الرحمن", lat: 31.4, lon: -9.45, detail: "Oued Ksob · Essaouira", detailAr: "واد القصب · الصويرة" },
};
export const LISTE_BARRAGES = Object.keys(BARRAGES) as Barrage[];

export const DATES_DECISION: DateDecision[] = ["11-01", "12-01", "01-01", "02-01", "03-01"];

export function nomLieu(cle: string, langue: "fr" | "ar" = "fr"): string {
  const l = (STATIONS as Record<string, Lieu>)[cle] ?? (BARRAGES as Record<string, Lieu>)[cle];
  if (!l) return cle;
  return langue === "ar" ? l.nomAr : l.nom;
}

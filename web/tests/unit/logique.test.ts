import { describe, expect, it } from "vitest";
import { messageErreur } from "@/lib/api/client";
import { TEXTES_AR, TEXTES_FR } from "@/lib/i18n";
import { BARRAGES, STATIONS } from "@/lib/lieux";
import { ajouterJours, libelleDecision, pct } from "@/lib/utils";

describe("traductions", () => {
  it("l'arabe a exactement les clés du français, sans texte vide", () => {
    expect(Object.keys(TEXTES_AR).sort()).toEqual(Object.keys(TEXTES_FR).sort());
    for (const [cle, texte] of Object.entries(TEXTES_AR)) expect(texte.trim(), cle).not.toBe("");
  });

  it("les variables {x} sont les mêmes dans les deux langues", () => {
    const vars = (s: string) => (s.match(/\{\w+\}/g) ?? []).sort();
    for (const cle of Object.keys(TEXTES_FR) as (keyof typeof TEXTES_FR)[]) expect(vars(TEXTES_AR[cle]), cle).toEqual(vars(TEXTES_FR[cle]));
  });
});

describe("messages d'erreur de l'API", () => {
  it("422 de validation : champ et message", () => {
    const m = messageErreur(422, {
      erreur: "demande invalide",
      details: [{ champ: "station", message: "Input should be 'ait_melloul' or 'talaint'", recu: "casablanca" }],
    });
    expect(m).toBe("demande invalide : station (Input should be 'ait_melloul' or 'talaint')");
  });
  it("422 donnée introuvable : période disponible", () => {
    expect(messageErreur(422, { erreur: "donnée introuvable", details: "aucune donnée pour agadir, saison 1900" })).toBe(
      "donnée introuvable : aucune donnée pour agadir, saison 1900",
    );
  });
  it("401 / 403 : le détail de l'API", () => {
    expect(messageErreur(403, { detail: "accès réservé : conseiller, admin (vous êtes « agriculteur »)" })).toContain("accès réservé");
  });
  it("API arrêtée", () => {
    expect(messageErreur(502, { detail: "API injoignable" })).toBe("API injoignable");
  });
});

describe("dates et nombres", () => {
  it("ajouterJours passe les fins de mois et d'année", () => {
    expect(ajouterJours("2023-02-28", 1)).toBe("2023-03-01");
    expect(ajouterJours("2024-12-31", 1)).toBe("2025-01-01");
    expect(ajouterJours("2026-10-24", -13)).toBe("2026-10-11");
  });
  it("libellé d'une date de décision", () => {
    expect(libelleDecision("11-01")).toBe("1 novembre");
  });
  it("pourcentage arrondi", () => {
    expect(pct(0.3616).replace(/\s/g, " ")).toBe("36 %");
  });
});

describe("lieux", () => {
  it("coordonnées dans le Souss-Massa et le Tensift", () => {
    for (const l of [...Object.values(STATIONS), ...Object.values(BARRAGES)]) {
      expect(l.lat).toBeGreaterThan(29);
      expect(l.lat).toBeLessThan(32);
      expect(l.lon).toBeGreaterThan(-10.5);
      expect(l.lon).toBeLessThan(-7.5);
    }
  });
});

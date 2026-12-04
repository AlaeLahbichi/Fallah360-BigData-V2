import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...classes: ClassValue[]) {
  return twMerge(clsx(classes));
}

/** « 2023-02-10 » + n jours, en UTC (pas de décalage d'heure d'été). */
export function ajouterJours(iso: string, n: number): string {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

export function formatDate(iso: string, langue: "fr" | "ar" = "fr", court = false): string {
  const d = new Date(`${iso}T00:00:00Z`);
  return d.toLocaleDateString(langue === "ar" ? "ar-MA" : "fr-FR", {
    day: "numeric",
    month: court ? "short" : "long",
    year: court ? undefined : "numeric",
    timeZone: "UTC",
  });
}

export function formatNombre(n: number, chiffres = 1, langue: "fr" | "ar" = "fr"): string {
  return n.toLocaleString(langue === "ar" ? "ar-MA" : "fr-FR", { minimumFractionDigits: chiffres, maximumFractionDigits: chiffres });
}

export function pct(p: number, langue: "fr" | "ar" = "fr"): string {
  return `${formatNombre(p * 100, 0, langue)} %`;
}

/** « 11-01 » → « 1er novembre » */
export function libelleDecision(d: string, langue: "fr" | "ar" = "fr"): string {
  const [mois, jour] = d.split("-").map(Number);
  const date = new Date(Date.UTC(2000, mois - 1, jour));
  return date.toLocaleDateString(langue === "ar" ? "ar-MA" : "fr-FR", { day: "numeric", month: "long", timeZone: "UTC" });
}

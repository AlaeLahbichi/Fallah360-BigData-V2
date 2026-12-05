"use client";

// Toutes les lectures de l'API passent par TanStack Query : cache, nouvelle tentative, états de chargement.
import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import type { Barrage, DateDecision, StationDebit, StationPluie } from "@/lib/lieux";
import type { Role } from "@/lib/session";
import { ajouterJours } from "@/lib/utils";
import { api, deballer, ErreurApi, type Catalogue, type ModeleCharge } from "./client";

export type Session = { utilisateur: string; role: Role };

export function useSession() {
  return useQuery({
    queryKey: ["session"],
    queryFn: async (): Promise<Session> => {
      const r = await fetch("/api/session", { cache: "no-store" });
      if (!r.ok) throw new ErreurApi(r.status, "non connecté");
      return r.json();
    },
    staleTime: 5 * 60_000,
  });
}

export function useCatalogue() {
  return useQuery({
    queryKey: ["catalogue"],
    queryFn: () => deballer(api.GET("/stations")) as Promise<Catalogue>,
    staleTime: Infinity,
  });
}

// --- M1 · saison ---------------------------------------------------------------------------------------------
const cleSaison = (station: StationPluie, saison: number, date: DateDecision) => ["saison", station, saison, date];
const lireSaison = (station: StationPluie, saison: number, date_decision: DateDecision) =>
  deballer(api.POST("/predict/saison", { body: { station, saison, date_decision } }));

export function useSaison(station?: StationPluie, saison?: number, date?: DateDecision) {
  return useQuery({
    queryKey: cleSaison(station!, saison!, date!),
    queryFn: () => lireSaison(station!, saison!, date!),
    enabled: Boolean(station && saison && date),
  });
}

/** Saison 2026-2027 à une date de décision : observé jusqu'à hier, puis trois scénarios. */
export function useSaisonEnCours(station?: StationPluie, date?: DateDecision) {
  return useQuery({
    queryKey: ["saison", "en-cours", station, date],
    queryFn: () => deballer(api.POST("/predict/saison/saison-en-cours", { body: { station: station!, date_decision: date! } })),
    enabled: Boolean(station && date),
    placeholderData: (avant) => avant,
  });
}

/** Les saisons de [debut, fin] pour une station ; les saisons absentes des données sont ignorées. */
export function useHistoriqueSaison(station: StationPluie | undefined, date: DateDecision, debut?: number, fin?: number) {
  const annees = station && debut && fin ? Array.from({ length: fin - debut + 1 }, (_, i) => debut + i) : [];
  return useQueries({
    queries: annees.map((a) => ({
      queryKey: cleSaison(station!, a, date),
      queryFn: () => lireSaison(station!, a, date),
      retry: false,
    })),
    combine: (rs) => ({
      donnees: rs.flatMap((r) => (r.data ? [r.data] : [])),
      chargement: rs.some((r) => r.isPending),
    }),
  });
}

// --- M2 · débit ------------------------------------------------------------------------------------------------
const lireDebit = (station: StationDebit, date: string) => deballer(api.POST("/predict/debit", { body: { station, date } }));

export function useDebit(station?: StationDebit, date?: string) {
  return useQuery({
    queryKey: ["debit", station, date],
    queryFn: () => lireDebit(station!, date!),
    enabled: Boolean(station && date),
  });
}

export function useSerieDebit(station: StationDebit | undefined, fin: string | undefined, jours = 14) {
  const dates = station && fin ? Array.from({ length: jours }, (_, i) => ajouterJours(fin, i - jours + 1)) : [];
  return useQueries({
    queries: dates.map((d) => ({ queryKey: ["debit", station, d], queryFn: () => lireDebit(station!, d), retry: false })),
    combine: (rs) => ({ donnees: rs.flatMap((r) => (r.data ? [r.data] : [])), chargement: rs.some((r) => r.isPending) }),
  });
}

// --- M3 · rendement --------------------------------------------------------------------------------------------
const lireRendement = (produit: string, saison: number) =>
  deballer(api.POST("/predict/rendement", { body: { produit, saison } }));

export function useRendement(produit?: string, saison?: number) {
  return useQuery({
    queryKey: ["rendement", produit, saison],
    queryFn: () => lireRendement(produit!, saison!),
    enabled: Boolean(produit && saison),
  });
}

/** Saison en cours : pluie observée + trois scénarios (sèche, normale, humide) pour la suite. */
export function useRendementEnCours(produit?: string, ecartSurface: number = 0, ecartN1: number | null = null) {
  return useQuery({
    queryKey: ["rendement", "en-cours", produit, ecartSurface, ecartN1],
    queryFn: () =>
      deballer(
        api.POST("/predict/rendement/saison-en-cours", {
          body: { produit: produit!, ecart_surface_pct: ecartSurface, ecart_n_1: ecartN1 },
        }),
      ),
    enabled: Boolean(produit),
    placeholderData: (avant) => avant,
  });
}

export function useSerieRendement(produit: string | undefined, debut?: number, fin?: number) {
  const annees = produit && debut && fin ? Array.from({ length: fin - debut + 1 }, (_, i) => debut + i) : [];
  return useQueries({
    queries: annees.map((a) => ({
      queryKey: ["rendement", produit, a],
      queryFn: () => lireRendement(produit!, a),
      retry: false,
    })),
    combine: (rs) => ({ donnees: rs.flatMap((r) => (r.data ? [r.data] : [])), chargement: rs.some((r) => r.isPending) }),
  });
}

// --- M4 · barrages ---------------------------------------------------------------------------------------------
const lireBarrage = (barrage: Barrage, date: string) => deballer(api.POST("/predict/barrages", { body: { barrage, date } }));

export function useBarrage(barrage?: Barrage, date?: string) {
  return useQuery({
    queryKey: ["barrage", barrage, date],
    queryFn: () => lireBarrage(barrage!, date!),
    enabled: Boolean(barrage && date),
  });
}

/** Réserve d'un barrage à la fin d'un mois de la saison 2026-2027 (M4 enchaîné de 7 en 7 jours). */
export function useBarrageEnCours(barrage?: Barrage, mois?: number) {
  return useQuery({
    queryKey: ["barrage", "en-cours", barrage, mois],
    queryFn: () => deballer(api.POST("/predict/barrages/saison-en-cours", { body: { barrage: barrage!, mois: mois! } })),
    enabled: Boolean(barrage && mois),
    placeholderData: (avant) => avant,
  });
}

export function useBarrages(barrages: Barrage[], date?: string) {
  return useQueries({
    queries: barrages.map((b) => ({ queryKey: ["barrage", b, date], queryFn: () => lireBarrage(b, date!), enabled: Boolean(date) })),
    combine: (rs) => ({ donnees: rs.map((r) => r.data), chargement: rs.some((r) => r.isPending), erreur: rs.find((r) => r.error)?.error }),
  });
}

export function useSerieBarrage(barrage: Barrage | undefined, fin: string | undefined, jours = 21) {
  const dates = barrage && fin ? Array.from({ length: jours }, (_, i) => ajouterJours(fin, i - jours + 1)) : [];
  return useQueries({
    queries: dates.map((d) => ({ queryKey: ["barrage", barrage, d], queryFn: () => lireBarrage(barrage!, d), retry: false })),
    combine: (rs) => ({ donnees: rs.flatMap((r) => (r.data ? [r.data] : [])), chargement: rs.some((r) => r.isPending) }),
  });
}

// --- alertes, modèles ------------------------------------------------------------------------------------------
export function useAlertes() {
  return useQuery({ queryKey: ["alertes"], queryFn: () => deballer(api.GET("/alertes")), refetchInterval: 5 * 60_000 });
}

export function useModeles(actif: boolean) {
  return useQuery({ queryKey: ["modeles"], queryFn: () => deballer(api.GET("/modeles")), enabled: actif });
}

export function useExplication(actif: boolean) {
  return useQuery({ queryKey: ["explication"], queryFn: () => deballer(api.GET("/explication")), enabled: actif });
}

export type Metriques = Record<string, { n: number; p50_ms: number; p95_ms: number; max_ms: number }>;
export function useMetriques(actif: boolean) {
  return useQuery({
    queryKey: ["metriques"],
    queryFn: () => deballer(api.GET("/metriques")) as Promise<Metriques>,
    enabled: actif,
    refetchInterval: 15_000,
  });
}

export function useRecharger() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => deballer(api.POST("/modeles/recharger")) as Promise<ModeleCharge[]>,
    onSuccess: (modeles) => {
      qc.setQueryData(["modeles"], modeles);
      // les prévisions déjà en cache viennent peut-être de l'ancienne version
      qc.invalidateQueries({ predicate: (q) => ["saison", "debit", "rendement", "barrage", "alertes"].includes(q.queryKey[0] as string) });
    },
  });
}

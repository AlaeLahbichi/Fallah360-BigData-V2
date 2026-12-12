"use client";

// Toutes les lectures de l'API passent par TanStack Query : cache, nouvelle tentative, états de chargement.
import { useQueries, useQuery } from "@tanstack/react-query";
import type { Barrage, StationDebit } from "@/lib/lieux";
import type { Role } from "@/lib/session";
import { ajouterJours } from "@/lib/utils";
import { api, deballer, ErreurApi, type Catalogue } from "./client";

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

// --- M4 · barrages ---------------------------------------------------------------------------------------------
const lireBarrage = (barrage: Barrage, date: string) => deballer(api.POST("/predict/barrages", { body: { barrage, date } }));

export function useBarrage(barrage?: Barrage, date?: string) {
  return useQuery({
    queryKey: ["barrage", barrage, date],
    queryFn: () => lireBarrage(barrage!, date!),
    enabled: Boolean(barrage && date),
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
  return useQuery({ queryKey: ["alertes"], queryFn: () => deballer(api.GET("/alertes")), refetchInterval: 15_000 });
}

export function useModeles(actif = true) {
  return useQuery({ queryKey: ["modeles"], queryFn: () => deballer(api.GET("/modeles")), enabled: actif });
}

// --- flux (Spark Structured Streaming → gold) ---------------------------------------------------------------------
export function useFlux() {
  return useQuery({ queryKey: ["flux"], queryFn: () => deballer(api.GET("/flux")), refetchInterval: 5_000 });
}

export function usePrevisions(modele: "M2" | "M4", lieu: string | undefined, limite = 150) {
  return useQuery({
    queryKey: ["previsions", modele, lieu, limite],
    queryFn: () => deballer(api.GET("/previsions", { params: { query: { modele, lieu: lieu!, limite } } })),
    enabled: Boolean(lieu),
    refetchInterval: 10_000,
  });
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

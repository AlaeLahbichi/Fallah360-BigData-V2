// Client typé de l'API, généré depuis api/openapi.json (npm run api:types) : un changement du contrat
// casse la compilation au lieu de casser l'écran.
import createClient from "openapi-fetch";
import type { components, paths } from "./schema";

export const api = createClient<paths>({ baseUrl: "/api/f360" });

export type S = components["schemas"];
export type ReponseSaison = S["ReponseSaison"];
export type ReponseDebit = S["ReponseDebit"];
export type ReponseRendement = S["ReponseRendement"];
export type ReponseRendementEnCours = S["ReponseRendementEnCours"];
export type ReponseSaisonEnCours = S["ReponseSaisonEnCours"];
export type ReponseBarrageEnCours = S["ReponseBarrageEnCours"];
export type ReponseBarrage = S["ReponseBarrage"];
export type Alerte = S["Alerte"];
export type ModeleCharge = S["ModeleCharge"];
export type Explication = S["Explication"];

type Periode = { debut: string; fin: string };
/** Réponse de GET /stations (non typée dans le contrat OpenAPI). */
export type Catalogue = {
  saison: { stations: Record<string, Periode>; dates_decision: string[] };
  debit: { stations: Record<string, Periode> };
  rendement: { saisons: { debut: number; fin: number }; produits: string[] };
  barrages: { barrages: Record<string, Periode> };
};

/** Erreur de l'API avec un message lisible (les 422 de l'API donnent le champ en cause). */
export class ErreurApi extends Error {
  constructor(public statut: number, message: string) {
    super(message);
  }
}

export function messageErreur(statut: number, corps: unknown): string {
  const c = corps as { detail?: unknown; erreur?: string; details?: unknown } | undefined;
  if (statut === 502) return "API injoignable";
  if (typeof c?.detail === "string") return c.detail;
  if (c?.erreur) {
    if (typeof c.details === "string") return `${c.erreur} : ${c.details}`;
    if (Array.isArray(c.details))
      return `${c.erreur} : ${c.details.map((d: { champ: string; message: string }) => `${d.champ} (${d.message})`).join(", ")}`;
    return c.erreur;
  }
  return `erreur ${statut}`;
}

/** Déballe la réponse d'openapi-fetch : la donnée, ou une ErreurApi. */
export async function deballer<T>(p: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<T> {
  const { data, error, response } = await p;
  if (error !== undefined || data === undefined) throw new ErreurApi(response.status, messageErreur(response.status, error));
  return data;
}

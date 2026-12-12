// Relais vers l'API de prévision : /api/f360/<chemin> → API_URL/<chemin>, avec le jeton du cookie.
// Le navigateur ne voit jamais le jeton, et il n'y a pas de CORS à configurer (même origine).
import { cookies } from "next/headers";
import { NextResponse, type NextRequest } from "next/server";
import { API_URL, COOKIE_JETON } from "@/lib/session";

const CHEMINS_PERMIS = /^(health|stations|alertes|assistant|modeles|metriques|flux|previsions|predict\/(debit|barrages)|agregats\/(crues_annuelles|debits_mensuels|barrages_saisons))$/;

async function relayer(req: NextRequest, ctx: { params: Promise<{ chemin: string[] }> }) {
  const chemin = (await ctx.params).chemin.join("/");
  if (!CHEMINS_PERMIS.test(chemin)) return NextResponse.json({ detail: "chemin inconnu" }, { status: 404 });

  const jeton = (await cookies()).get(COOKIE_JETON)?.value;
  const entetes: Record<string, string> = { accept: "application/json" };
  if (jeton) entetes.authorization = `Bearer ${jeton}`;
  const avecCorps = req.method !== "GET" && req.method !== "HEAD";
  if (avecCorps) entetes["content-type"] = "application/json";

  let reponse: Response;
  try {
    reponse = await fetch(`${API_URL}/${chemin}${req.nextUrl.search}`, {
      method: req.method,
      headers: entetes,
      body: avecCorps ? await req.text() : undefined,
      cache: "no-store",
    });
  } catch {
    return NextResponse.json({ detail: "API injoignable" }, { status: 502 });
  }
  const sortie = new NextResponse(await reponse.text(), { status: reponse.status });
  sortie.headers.set("content-type", reponse.headers.get("content-type") ?? "application/json");
  const temps = reponse.headers.get("x-temps-ms");
  if (temps) sortie.headers.set("x-temps-ms", temps);
  return sortie;
}

export const GET = relayer;
export const POST = relayer;

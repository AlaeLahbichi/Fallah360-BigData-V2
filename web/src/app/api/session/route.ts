// POST /api/session   {utilisateur, mot_de_passe} → demande un jeton à l'API (POST /token) et le garde en cookie
// GET  /api/session   → {utilisateur, role} si connecté, sinon 401
// DELETE /api/session → déconnexion
import { cookies } from "next/headers";
import { NextResponse, type NextRequest } from "next/server";
import { API_URL, COOKIE_JETON, COOKIE_ROLE, ROLES, type Role } from "@/lib/session";

export async function POST(req: NextRequest) {
  let corps: unknown;
  try {
    corps = await req.json();
  } catch {
    return NextResponse.json({ detail: "demande invalide" }, { status: 400 });
  }
  let reponse: Response;
  try {
    reponse = await fetch(`${API_URL}/token`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(corps),
      cache: "no-store",
    });
  } catch {
    return NextResponse.json({ detail: "API injoignable" }, { status: 502 });
  }
  const j = await reponse.json().catch(() => ({}));
  if (!reponse.ok) return NextResponse.json(j, { status: reponse.status });

  const { access_token, role, expire_dans_s } = j as { access_token: string; role: Role; expire_dans_s: number };
  const pot = await cookies();
  const options = { path: "/", sameSite: "lax" as const, maxAge: expire_dans_s, secure: process.env.NODE_ENV === "production" };
  pot.set(COOKIE_JETON, access_token, { ...options, httpOnly: true });
  pot.set(COOKIE_ROLE, role, options);
  return NextResponse.json({ role, expire_dans_s });
}

export async function GET() {
  const pot = await cookies();
  const jeton = pot.get(COOKIE_JETON)?.value;
  const role = pot.get(COOKIE_ROLE)?.value as Role | undefined;
  if (!jeton || !role || !ROLES.includes(role)) return NextResponse.json({ detail: "non connecté" }, { status: 401 });
  // le nom d'utilisateur est le « sub » du jeton (lecture seule, sans vérifier la signature : c'est l'API qui vérifie)
  let utilisateur = role as string;
  try {
    utilisateur = JSON.parse(Buffer.from(jeton.split(".")[1], "base64url").toString()).sub ?? role;
  } catch {}
  return NextResponse.json({ utilisateur, role });
}

export async function DELETE() {
  const pot = await cookies();
  pot.delete(COOKIE_JETON);
  pot.delete(COOKIE_ROLE);
  return NextResponse.json({ ok: true });
}

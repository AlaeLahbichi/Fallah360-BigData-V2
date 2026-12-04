// Contrôle rapide avant chaque page : sans cookie de session, on renvoie vers /connexion.
// (La vraie vérification du jeton est faite par l'API à chaque appel.)
import { NextResponse, type NextRequest } from "next/server";
import { COOKIE_JETON } from "@/lib/session";

export function proxy(req: NextRequest) {
  const connecte = Boolean(req.cookies.get(COOKIE_JETON)?.value);
  const surConnexion = req.nextUrl.pathname.startsWith("/connexion");
  if (!connecte && !surConnexion) return NextResponse.redirect(new URL("/connexion", req.url));
  if (connecte && surConnexion) return NextResponse.redirect(new URL("/", req.url));
  return NextResponse.next();
}

export const config = {
  // tout sauf l'API interne, les fichiers de Next.js et les images
  matcher: ["/((?!api|_next|favicon.ico|.*\\.(?:svg|png|jpg|ico|webp)$).*)"],
};

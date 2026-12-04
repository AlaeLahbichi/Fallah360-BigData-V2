// Session côté serveur Next.js : le jeton JWT de l'API reste dans un cookie httpOnly (le JavaScript du
// navigateur ne peut pas le lire) ; le rôle est dans un second cookie, lisible, pour adapter le menu.
export const API_URL = process.env.API_URL ?? "http://127.0.0.1:8000";
export const COOKIE_JETON = "f360_jeton";
export const COOKIE_ROLE = "f360_role";

export type Role = "agriculteur" | "conseiller" | "admin";
export const ROLES: Role[] = ["agriculteur", "conseiller", "admin"];

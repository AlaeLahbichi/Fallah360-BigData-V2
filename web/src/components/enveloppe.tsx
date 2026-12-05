"use client";

// Enveloppe des pages connectées : menu latéral (ordinateur) ou tiroir (téléphone), langue, déconnexion.
import { BellRing, BrainCircuit, ChartBarBig, CloudSun, Droplets, Languages, LayoutDashboard, LogOut, Menu, Wheat, X } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState, type ReactNode } from "react";
import { useAlertes, useSession } from "@/lib/api/requetes";
import { useLangue, type Cle } from "@/lib/i18n";
import type { Role } from "@/lib/session";
import { cn } from "@/lib/utils";
import { Assistant } from "./assistant";
import { Logo } from "./decor";

type Lien = { href: string; cle: Cle; icone: typeof LayoutDashboard; roles?: Role[] };
const LIENS: Lien[] = [
  { href: "/", cle: "nav.accueil", icone: LayoutDashboard },
  { href: "/saison", cle: "nav.saison", icone: CloudSun },
  { href: "/eau", cle: "nav.eau", icone: Droplets },
  { href: "/rendement", cle: "nav.rendement", icone: Wheat },
  { href: "/alertes", cle: "nav.alertes", icone: BellRing },
  { href: "/modeles", cle: "nav.modeles", icone: BrainCircuit, roles: ["conseiller", "admin"] },
  { href: "/explication", cle: "nav.explication", icone: ChartBarBig, roles: ["admin"] },
];

function Navigation({ fermer }: { fermer?: () => void }) {
  const { t, langue, changer } = useLangue();
  const chemin = usePathname();
  const session = useSession();
  const alertes = useAlertes();
  const nbAlertes = alertes.data?.filter((a) => a.niveau !== "info").length ?? 0;
  const role = session.data?.role;

  async function deconnecter() {
    await fetch("/api/session", { method: "DELETE" });
    window.location.assign("/connexion");
  }

  return (
    <div className="relative flex h-full flex-col overflow-hidden bg-foret-900 text-white">
      {/* lueurs décoratives */}
      <div className="pointer-events-none absolute -top-24 -start-20 size-64 rounded-full bg-foret-500/30 blur-3xl" />
      <div className="pointer-events-none absolute bottom-10 -end-24 size-64 rounded-full bg-eau-500/25 blur-3xl" />

      <div className="relative flex items-center gap-3 px-5 pt-6 pb-8">
        <Logo clair className="h-14 w-20 rounded-2xl" />
        <div>
          <p className="titre text-lg font-bold leading-tight">{t("app.nom")}</p>
          <p className="text-[11px] leading-tight text-foret-200/80">{t("app.sousTitre")}</p>
        </div>
        {fermer && (
          <button onClick={fermer} className="ms-auto rounded-lg p-2 text-white/70 hover:bg-white/10" aria-label="Fermer">
            <X className="size-5" />
          </button>
        )}
      </div>

      <nav className="relative flex-1 space-y-1 px-3">
        {LIENS.filter((l) => !l.roles || (role && l.roles.includes(role))).map((l) => {
          const actif = l.href === "/" ? chemin === "/" : chemin.startsWith(l.href);
          const Icone = l.icone;
          return (
            <Link
              key={l.href}
              href={l.href}
              onClick={fermer}
              className={cn("relative flex items-center gap-3 rounded-xl px-3.5 py-3 text-sm font-medium transition-colors", actif ? "text-foret-950" : "text-white/75 hover:bg-white/5 hover:text-white")}
            >
              {actif && <motion.span layoutId="nav-actif" className="absolute inset-0 rounded-xl bg-gradient-to-r from-foret-100 to-eau-100" transition={{ type: "spring", bounce: 0.18, duration: 0.5 }} />}
              <Icone className="relative size-[18px]" />
              <span className="relative">{t(l.cle)}</span>
              {l.href === "/alertes" && nbAlertes > 0 && (
                <span className="relative ms-auto grid min-w-5 place-items-center rounded-full bg-ble-500 px-1.5 text-[11px] font-bold text-white">{nbAlertes}</span>
              )}
            </Link>
          );
        })}
      </nav>

      <div className="relative space-y-3 p-4">
        <button
          onClick={() => changer(langue === "fr" ? "ar" : "fr")}
          className="flex w-full items-center gap-3 rounded-xl px-3.5 py-2.5 text-sm text-white/80 ring-1 ring-white/10 transition hover:bg-white/5"
        >
          <Languages className="size-4" /> {t("nav.langue")}
        </button>
        <div className="flex items-center gap-3 rounded-2xl bg-white/6 p-3 ring-1 ring-white/10">
          <span className="grid size-10 place-items-center rounded-xl bg-gradient-to-br from-ble-400 to-ble-500 text-sm font-bold uppercase text-foret-950">
            {session.data?.utilisateur.slice(0, 2) ?? "··"}
          </span>
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-semibold capitalize">{session.data?.utilisateur ?? "…"}</p>
            <p className="truncate text-xs text-white/60">{role ? t(`role.${role}` as Cle) : ""}</p>
          </div>
          <button onClick={deconnecter} className="rounded-lg p-2 text-white/60 transition hover:bg-white/10 hover:text-white" title={t("nav.deconnexion")} aria-label={t("nav.deconnexion")}>
            <LogOut className="size-4 rtl:rotate-180" />
          </button>
        </div>
      </div>
    </div>
  );
}

export function Enveloppe({ children }: { children: ReactNode }) {
  const [ouvert, setOuvert] = useState(false);
  const { t, langue } = useLangue();
  const cache = langue === "ar" ? "100%" : "-100%"; // le tiroir sort du côté du menu
  return (
    <div className="min-h-dvh lg:ps-72">
      <aside className="fixed inset-y-0 start-0 z-30 hidden w-72 lg:block">
        <Navigation />
      </aside>

      {/* barre du haut sur téléphone et tablette */}
      <header className="sticky top-0 z-20 flex items-center gap-3 border-b border-sable-200/60 bg-creme/85 px-4 py-3 backdrop-blur lg:hidden">
        <button onClick={() => setOuvert(true)} className="rounded-xl p-2 text-foret-800 hover:bg-sable-100" aria-label="Menu">
          <Menu className="size-5" />
        </button>
        <Logo className="h-9 w-12 rounded-xl p-0.5" />
        <span className="titre font-bold text-foret-900">{t("app.nom")}</span>
      </header>
      <AnimatePresence>
        {ouvert && (
          <>
            <motion.div className="fixed inset-0 z-40 bg-foret-950/40 backdrop-blur-sm lg:hidden" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={() => setOuvert(false)} />
            <motion.aside
              className="fixed inset-y-0 start-0 z-50 w-72 lg:hidden"
              initial={{ x: cache }}
              animate={{ x: 0 }}
              exit={{ x: cache }}
              transition={{ type: "spring", bounce: 0, duration: 0.35 }}
            >
              <Navigation fermer={() => setOuvert(false)} />
            </motion.aside>
          </>
        )}
      </AnimatePresence>

      <main className="mx-auto w-full max-w-7xl px-4 py-6 pb-28 sm:px-6 lg:px-10 lg:py-8 lg:pb-28">{children}</main>
      <Assistant />
    </div>
  );
}

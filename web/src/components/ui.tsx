"use client";

// Briques d'interface partagées par toutes les pages.
import { AlertTriangle, Inbox, RotateCw } from "lucide-react";
import { motion } from "motion/react";
import type { ButtonHTMLAttributes, ReactNode } from "react";
import { useLangue } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export function Carte({ className, children, delai = 0 }: { className?: string; children: ReactNode; delai?: number }) {
  return (
    <motion.section
      initial={{ opacity: 0, y: 14 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.45, delay: delai, ease: [0.22, 1, 0.36, 1] }}
      className={cn(
        "rounded-3xl border border-sable-200/70 bg-white/80 p-5 shadow-[0_1px_0_rgb(255_255_255),0_12px_32px_-18px_rgb(15_46_32/0.25)] backdrop-blur sm:p-6",
        className,
      )}
    >
      {children}
    </motion.section>
  );
}

export function TitreCarte({ titre, sousTitre, icone, action }: { titre: string; sousTitre?: string; icone?: ReactNode; action?: ReactNode }) {
  return (
    <header className="mb-4 flex items-start justify-between gap-3">
      <div className="flex items-start gap-3">
        {icone && <span className="mt-0.5 grid size-9 shrink-0 place-items-center rounded-xl bg-foret-50 text-foret-600">{icone}</span>}
        <div>
          <h2 className="text-lg font-semibold text-foret-900">{titre}</h2>
          {sousTitre && <p className="mt-0.5 text-sm text-foret-800/65">{sousTitre}</p>}
        </div>
      </div>
      {action}
    </header>
  );
}

export function EnTetePage({ titre, intro, icone, illustration }: { titre: string; intro: string; icone: ReactNode; illustration?: ReactNode }) {
  return (
    <motion.header
      initial={{ opacity: 0, y: -8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.4 }}
      className="relative mb-6 overflow-hidden rounded-3xl bg-gradient-to-br from-foret-800 via-foret-700 to-eau-700 px-6 py-7 text-white sm:px-8"
    >
      <div className="relative z-10 flex max-w-2xl items-start gap-4">
        <span className="grid size-12 shrink-0 place-items-center rounded-2xl bg-white/12 ring-1 ring-white/20">{icone}</span>
        <div>
          <h1 className="text-2xl font-bold sm:text-3xl">{titre}</h1>
          <p className="mt-1.5 text-sm leading-relaxed text-white/80 sm:text-base">{intro}</p>
        </div>
      </div>
      {illustration}
    </motion.header>
  );
}

type VarianteBouton = "plein" | "doux" | "contour";
export function Bouton({ variante = "plein", className, ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { variante?: VarianteBouton }) {
  return (
    <button
      {...props}
      className={cn(
        "inline-flex items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-sm font-semibold transition active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-60",
        variante === "plein" && "bg-foret-700 text-white shadow-sm hover:bg-foret-800",
        variante === "doux" && "bg-foret-50 text-foret-700 hover:bg-foret-100",
        variante === "contour" && "border border-sable-200 bg-white text-foret-800 hover:border-foret-300",
        className,
      )}
    />
  );
}

/** Choix entre quelques options (dates de décision, onglets). */
export function Segments<T extends string>({
  options,
  valeur,
  onChange,
  id,
  className,
}: {
  options: { valeur: T; libelle: ReactNode }[];
  valeur: T;
  onChange: (v: T) => void;
  id: string;
  className?: string;
}) {
  return (
    <div role="tablist" className={cn("inline-flex flex-wrap gap-1 rounded-2xl bg-sable-100 p-1", className)}>
      {options.map((o) => {
        const actif = o.valeur === valeur;
        return (
          <button
            key={o.valeur}
            role="tab"
            aria-selected={actif}
            onClick={() => onChange(o.valeur)}
            className={cn("relative rounded-xl px-3.5 py-2 text-sm font-medium transition-colors", actif ? "text-foret-900" : "text-foret-800/60 hover:text-foret-900")}
          >
            {actif && (
              <motion.span layoutId={`segment-${id}`} className="absolute inset-0 rounded-xl bg-white shadow-sm" transition={{ type: "spring", bounce: 0.2, duration: 0.45 }} />
            )}
            <span className="relative z-10 inline-flex items-center gap-1.5">{o.libelle}</span>
          </button>
        );
      })}
    </div>
  );
}

export function Champ({ libelle, children, className }: { libelle: string; children: ReactNode; className?: string }) {
  return (
    <label className={cn("flex flex-col gap-1.5", className)}>
      <span className="text-xs font-semibold uppercase tracking-wide text-foret-800/60">{libelle}</span>
      {children}
    </label>
  );
}

export const classeSaisie =
  "h-11 w-full rounded-xl border border-sable-200 bg-white px-3.5 text-sm text-foret-900 shadow-sm outline-none transition focus:border-eau-400 focus:ring-4 focus:ring-eau-100";

export function Badge({ children, ton = "neutre", className }: { children: ReactNode; ton?: "neutre" | "vert" | "eau" | "ble" | "rouge"; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-semibold",
        ton === "neutre" && "bg-sable-100 text-foret-800",
        ton === "vert" && "bg-foret-50 text-foret-700",
        ton === "eau" && "bg-eau-50 text-eau-700",
        ton === "ble" && "bg-amber-50 text-attention",
        ton === "rouge" && "bg-red-50 text-alerte",
        className,
      )}
    >
      {children}
    </span>
  );
}

export function Squelette({ className }: { className?: string }) {
  return <div className={cn("squelette rounded-2xl", className)} />;
}

export function EtatErreur({ erreur, reessayer }: { erreur: unknown; reessayer?: () => void }) {
  const { t } = useLangue();
  const message = erreur instanceof Error ? erreur.message : String(erreur);
  return (
    <div role="alert" className="flex flex-col items-start gap-3 rounded-2xl border border-red-200 bg-red-50/70 p-4 text-sm text-alerte">
      <div className="flex items-start gap-2.5">
        <AlertTriangle className="mt-0.5 size-4 shrink-0" />
        <div>
          <p className="font-semibold">{t("erreur.titre")}</p>
          <p className="mt-0.5 text-red-800/80">{message === "API injoignable" ? t("commun.horsLigne") : message}</p>
        </div>
      </div>
      {reessayer && (
        <Bouton variante="contour" onClick={reessayer} className="h-9 px-3 text-xs">
          <RotateCw className="size-3.5" /> {t("commun.reessayer")}
        </Bouton>
      )}
    </div>
  );
}

export function EtatVide({ message }: { message: string }) {
  return (
    <div className="flex flex-col items-center gap-2 py-10 text-center text-sm text-foret-800/60">
      <Inbox className="size-8 text-sable-300" />
      {message}
    </div>
  );
}

/** Nombre qui s'anime de 0 à sa valeur. */
export function Compteur({ valeur, decimales = 0, suffixe = "" }: { valeur: number; decimales?: number; suffixe?: string }) {
  return (
    <motion.span key={valeur} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.4 }}>
      {valeur.toLocaleString("fr-FR", { minimumFractionDigits: decimales, maximumFractionDigits: decimales })}
      {suffixe}
    </motion.span>
  );
}

export function BlocAide({ children }: { children: ReactNode }) {
  const { t } = useLangue();
  return (
    <details className="group rounded-2xl bg-eau-50/70 px-4 py-3 text-sm text-eau-900">
      <summary className="cursor-pointer list-none font-semibold text-eau-700 marker:hidden">
        <span className="inline-flex items-center gap-2">
          <span className="grid size-5 place-items-center rounded-full bg-eau-100 text-xs transition group-open:rotate-45">+</span>
          {t("commun.commentLire")}
        </span>
      </summary>
      <div className="mt-2 leading-relaxed text-eau-900/80">{children}</div>
    </details>
  );
}

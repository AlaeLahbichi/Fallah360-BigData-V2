"use client";

import { AlertOctagon, Droplets, Info, ShieldAlert, TrendingDown, Waves } from "lucide-react";
import { motion } from "motion/react";
import type { Alerte } from "@/lib/api/client";
import { useLangue, type Cle } from "@/lib/i18n";
import { nomLieu } from "@/lib/lieux";
import { cn } from "@/lib/utils";

const ICONE_TYPE = { crue: Waves, reserve_basse: Droplets, baisse_rapide: TrendingDown };
const STYLE_NIVEAU = {
  critique: { bord: "border-s-alerte", fond: "bg-red-50", texte: "text-alerte", icone: AlertOctagon },
  vigilance: { bord: "border-s-attention", fond: "bg-amber-50", texte: "text-attention", icone: ShieldAlert },
  information: { bord: "border-s-info", fond: "bg-blue-50", texte: "text-info", icone: Info },
};

/** Rend le message de l'API plus lisible : « agadir : … » → « Agadir : … ». */
function embellir(message: string, langue: "fr" | "ar") {
  return message.replace(/^([a-z_]+) :/, (_, cle: string) => `${nomLieu(cle, langue)} :`);
}

export function LigneAlerte({ alerte, index = 0 }: { alerte: Alerte; index?: number }) {
  const { t, langue } = useLangue();
  const s = STYLE_NIVEAU[alerte.niveau];
  const IconeType = ICONE_TYPE[alerte.type];
  return (
    <motion.li
      initial={{ opacity: 0, x: -10 }}
      animate={{ opacity: 1, x: 0 }}
      transition={{ delay: index * 0.05 }}
      className={cn("flex items-start gap-3 rounded-2xl border border-sable-200/70 border-s-4 bg-white p-4", s.bord)}
    >
      <span className={cn("grid size-10 shrink-0 place-items-center rounded-xl", s.fond, s.texte)}>
        <IconeType className="size-5" />
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className={cn("inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-bold uppercase tracking-wide", s.fond, s.texte)}>
            <s.icone className="size-3" />
            {t(`alertes.niveau.${alerte.niveau}` as Cle)}
          </span>
          <span className="text-xs font-semibold text-foret-800/60">{t(`alertes.${alerte.type}` as Cle)}</span>
          {alerte.date && <span className="text-xs text-foret-800/50">· {alerte.date}</span>}
          {alerte.source && <span className="text-xs text-foret-800/50">· {t(`alertes.source.${alerte.source}` as Cle)}</span>}
        </div>
        <p className="mt-1 text-sm leading-relaxed text-foret-900">{embellir(alerte.message, langue)}</p>
      </div>
    </motion.li>
  );
}

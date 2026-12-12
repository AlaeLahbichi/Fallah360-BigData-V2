"use client";

import { BadgeAlert, BadgeCheck, Cpu } from "lucide-react";
import type { S } from "@/lib/api/client";
import { useLangue } from "@/lib/i18n";

/** Pied de carte : quel modèle a produit la prévision, et s'il passe la porte de qualité. */
export function PiedModele({ modele }: { modele: S["InfoModele"] }) {
  const { t } = useLangue();
  const ok = modele.porte_qualite && !modele.porte_qualite.startsWith("échec");
  return (
    <>
      <div className="mt-5 flex flex-wrap items-center gap-2 border-t border-sable-100 pt-4 text-xs text-foret-800/60">
        <span className="inline-flex items-center gap-1.5 rounded-full bg-sable-100 px-2.5 py-1 font-medium text-foret-800">
          <Cpu className="size-3.5" />
          {modele.nom} · {t("commun.version")} {modele.version} · {modele.outil}
        </span>
        {modele.porte_qualite && (
          <span
            title={modele.porte_qualite}
            className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 font-medium ${ok ? "bg-foret-50 text-foret-700" : "bg-amber-50 text-attention"}`}
          >
            {ok ? (
              <BadgeCheck className="size-3.5" />
            ) : (
              <BadgeAlert className="size-3.5" />
            )}
            {ok ? t("commun.porteOk") : t("commun.porteEchec")}
          </span>
        )}
      </div>
    </>
  );
}

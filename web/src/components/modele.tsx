"use client";

import {
  ArrowDownRight,
  ArrowUpRight,
  BadgeCheck,
  BadgeAlert,
  Cpu,
  Lightbulb,
} from "lucide-react";
import type { S } from "@/lib/api/client";
import { useLangue } from "@/lib/i18n";

/** « Pourquoi ? » : les 3 variables qui ont le plus pesé sur cette prévision (SHAP approché, calculé par l'API). */
export function Pourquoi({ p }: { p: S["Pourquoi"] }) {
  const { t, langue } = useLangue();
  const nf = new Intl.NumberFormat(langue === "ar" ? "ar-MA" : "fr-FR", {
    maximumFractionDigits: 2,
    signDisplay: "exceptZero",
  });
  return (
    <div className="mt-5 rounded-2xl bg-eau-50/70 p-4 text-sm ring-1 ring-eau-100">
      <p className="mb-2 inline-flex items-center gap-1.5 font-semibold text-foret-900">
        <Lightbulb className="size-4 text-eau-700" />
        {t("pourquoi.titre")}
      </p>
      {langue === "fr" && (
        <p className="mb-3 leading-relaxed text-foret-800">
          {p.phrase.replace(/^Pourquoi \? /, "")}
        </p>
      )}
      <ul className="flex flex-wrap gap-2">
        {p.facteurs.map((f) => {
          const haut = f.contribution > 0;
          const Fleche = haut ? ArrowUpRight : ArrowDownRight;
          return (
            <li
              key={f.nom}
              className="inline-flex items-center gap-1 rounded-full bg-white px-2.5 py-1 text-xs ring-1 ring-sable-200"
            >
              <Fleche
                className={`size-3.5 ${haut ? "text-eau-700" : "text-attention"}`}
              />
              <span className="font-medium text-foret-900">{f.libelle}</span>
              <span className="tabular-nums text-foret-800/70" dir="ltr">
                {nf.format(f.contribution)} {p.unite}
              </span>
            </li>
          );
        })}
      </ul>
      <p className="mt-2 text-[11px] text-foret-800/50">{t("pourquoi.note")}</p>
    </div>
  );
}

/** Pied de carte : quel modèle a produit la prévision, et s'il passe la porte de qualité. */
export function PiedModele({
  modele,
  pourquoi,
}: {
  modele: S["InfoModele"];
  pourquoi?: S["Pourquoi"] | null;
}) {
  const { t } = useLangue();
  const ok = modele.porte_qualite && !modele.porte_qualite.startsWith("échec");
  return (
    <>
      {pourquoi && <Pourquoi p={pourquoi} />}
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

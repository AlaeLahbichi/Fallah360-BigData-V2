"use client";

import { BellRing } from "lucide-react";
import { useState } from "react";
import { LigneAlerte } from "@/components/alerte";
import { Carte, EnTetePage, EtatErreur, EtatVide, Segments, Squelette } from "@/components/ui";
import type { Alerte } from "@/lib/api/client";
import { useAlertes } from "@/lib/api/requetes";
import { useLangue, type Cle } from "@/lib/i18n";

type Filtre = "tous" | Alerte["type"];
const FILTRES: Filtre[] = ["tous", "crue", "reserve_basse", "baisse_rapide"];
const ORDRE = { critique: 0, vigilance: 1, information: 2 };

export default function PageAlertes() {
  const { t } = useLangue();
  const alertes = useAlertes();
  const [filtre, setFiltre] = useState<Filtre>("tous");
  const liste = (alertes.data ?? []).filter((a) => filtre === "tous" || a.type === filtre).sort((a, b) => ORDRE[a.niveau] - ORDRE[b.niveau]);
  const compte = (f: Filtre) => (alertes.data ?? []).filter((a) => f === "tous" || a.type === f).length;

  return (
    <>
      <EnTetePage titre={t("alertes.titre")} intro={t("alertes.intro")} icone={<BellRing className="size-6" />} />
      <Segments
        id="filtre-alertes"
        className="mb-6"
        valeur={filtre}
        onChange={setFiltre}
        options={FILTRES.map((f) => ({
          valeur: f,
          libelle: (
            <>
              {t(f === "tous" ? "alertes.tous" : (`alertes.${f}` as Cle))}
              <span className="rounded-full bg-sable-200/70 px-1.5 text-[11px] tabular-nums">{compte(f)}</span>
            </>
          ),
        }))}
      />
      <Carte>
        {alertes.isPending ? (
          <div className="space-y-3">
            {[0, 1, 2].map((i) => (
              <Squelette key={i} className="h-20" />
            ))}
          </div>
        ) : alertes.error ? (
          <EtatErreur erreur={alertes.error} reessayer={() => alertes.refetch()} />
        ) : liste.length === 0 ? (
          <EtatVide message={t("alertes.aucune")} />
        ) : (
          <ul className="space-y-3">
            {liste.map((a, i) => (
              <LigneAlerte key={a.id ?? `${a.type}-${a.message}`} alerte={a} index={i} />
            ))}
          </ul>
        )}
      </Carte>
    </>
  );
}

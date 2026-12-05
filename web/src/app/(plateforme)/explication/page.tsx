"use client";

// Explicabilité (admin) : SHAP de chaque champion, calculé par `make shap` et servi par GET /explication.
import { ArrowDownRight, ArrowUpRight, ChartBarBig, Lock, Shuffle, Tags } from "lucide-react";
import { motion } from "motion/react";
import { useState } from "react";
import { BlocAide, Carte, EnTetePage, EtatErreur, EtatVide, Segments, Squelette, TitreCarte } from "@/components/ui";
import type { Explication } from "@/lib/api/client";
import { useExplication, useSession } from "@/lib/api/requetes";
import { useLangue, type Cle } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const NOMS: Record<string, Cle> = {
  m1_saison: "modeles.m1",
  m2_debit: "modeles.m2",
  m3_rendement: "modeles.m3",
  m4_barrages: "modeles.m4",
};

const SENS = {
  hausse: { cle: "explication.hausse", icone: ArrowUpRight },
  baisse: { cle: "explication.baisse", icone: ArrowDownRight },
  variable: { cle: "explication.variable", icone: Shuffle },
  categorie: { cle: "explication.categorie", icone: Tags },
} as const;

/** « pts » = points de probabilité : la prévision s'affiche en %, une contribution en points. */
function formater(v: number, unite: string, langue: string, signe = false) {
  const nf = new Intl.NumberFormat(langue === "ar" ? "ar-MA" : "fr-FR", {
    maximumFractionDigits: unite === "Mm³" ? 2 : 1,
    minimumFractionDigits: unite === "Mm³" ? 2 : 1,
    signDisplay: signe ? "exceptZero" : "auto",
  });
  return `${nf.format(v)} ${unite === "pts" ? (signe ? "pts" : "%") : unite}`;
}

export default function PageExplication() {
  const { t } = useLangue();
  const session = useSession();
  const admin = session.data?.role === "admin";
  const explication = useExplication(admin);
  const [choix, setChoix] = useState("m1_saison");

  if (session.data && !admin)
    return (
      <Carte className="mx-auto mt-10 max-w-lg text-center">
        <Lock className="mx-auto mb-3 size-10 text-sable-300" />
        <p className="text-foret-900">{t("explication.reserve")}</p>
      </Carte>
    );

  const liste = explication.data ?? [];
  const e = liste.find((x) => x.modele.nom === choix) ?? liste[0];

  return (
    <>
      <EnTetePage titre={t("explication.titre")} intro={t("explication.intro")} icone={<ChartBarBig className="size-6" />} />

      {explication.isPending ? (
        <Squelette className="h-96" />
      ) : explication.error ? (
        <EtatErreur erreur={explication.error} reessayer={() => explication.refetch()} />
      ) : !e ? (
        <EtatVide message={t("explication.absente")} />
      ) : (
        <>
          <Segments
            id="explication"
            className="mb-6"
            valeur={e.modele.nom}
            onChange={setChoix}
            options={liste.map((x) => ({ valeur: x.modele.nom, libelle: NOMS[x.modele.nom] ? t(NOMS[x.modele.nom]) : x.modele.nom }))}
          />
          {e.disponible ? <Detail e={e} /> : <EtatVide message={e.message ?? t("explication.absente")} />}
        </>
      )}
    </>
  );
}

function Detail({ e }: { e: Explication }) {
  const { t, langue } = useLangue();
  const unite = e.cible?.unite ?? "";
  const variables = (e.variables ?? []).slice(0, 10);
  const max = Math.max(...variables.map((v) => v.part_pct), 1);

  return (
    <div className="grid gap-6 xl:grid-cols-2">
      <Carte>
        <TitreCarte
          titre={t("explication.importance")}
          sousTitre={t("explication.importanceIntro", { modele: e.modele.nom, version: e.modele.version, n: e.n ?? 0 })}
        />
        <p className="mb-4 text-sm font-medium text-foret-800">{t("explication.cible", { cible: e.cible?.libelle ?? "" })}</p>
        <ol className="space-y-3">
          {variables.map((v, i) => {
            const s = SENS[v.sens];
            return (
              <li key={v.nom}>
                <div className="mb-1 flex items-baseline justify-between gap-3 text-sm">
                  <span className="font-medium text-foret-900">{v.libelle}</span>
                  <span className="tabular-nums font-semibold text-foret-900">{v.part_pct.toLocaleString(langue === "ar" ? "ar-MA" : "fr-FR")} %</span>
                </div>
                <div className="h-2.5 overflow-hidden rounded-full bg-sable-100" title={`${v.part_pct} %`}>
                  <motion.div
                    className="h-full rounded-full bg-foret-600"
                    initial={{ width: 0 }}
                    animate={{ width: `${(100 * v.part_pct) / max}%` }}
                    transition={{ delay: i * 0.04, duration: 0.5 }}
                  />
                </div>
                <p className="mt-1 inline-flex items-center gap-1 text-xs text-foret-800/60">
                  <s.icone className="size-3.5" />
                  {t(s.cle)}
                </p>
              </li>
            );
          })}
        </ol>
      </Carte>

      {e.exemple && (
        <Carte delai={0.1}>
          <TitreCarte titre={t("explication.exemple")} sousTitre={t("explication.exempleIntro")} />
          <p className="mb-4 text-sm font-semibold text-foret-900">{e.exemple.description}</p>
          <Cascade e={e} unite={unite} />
        </Carte>
      )}

      <div className="space-y-3 xl:col-span-2">
        <BlocAide>{t("explication.aide")}</BlocAide>
        {e.avertissement && <p className="rounded-2xl bg-amber-50 p-4 text-sm leading-relaxed text-attention">{e.avertissement}</p>}
        <p className="text-xs text-foret-800/55">
          {t("explication.methode")} : {e.methode} · {t("explication.calcule", { d: e.date ?? "—" })}
        </p>
      </div>
    </div>
  );
}

/** Cascade : de la prévision moyenne à la prévision du modèle, une ligne par variable. */
function Cascade({ e, unite }: { e: Explication; unite: string }) {
  const { t, langue } = useLangue();
  const ex = e.exemple!;
  const lignes = ex.contributions.map((c, i) => {
    const debut = ex.valeur_moyenne + ex.contributions.slice(0, i).reduce((s, x) => s + x.contribution, 0);
    return { ...c, debut, fin: debut + c.contribution };
  });
  const bornes = [ex.valeur_moyenne, ex.valeur_prevue, ...lignes.flatMap((l) => [l.debut, l.fin])];
  const marge = (Math.max(...bornes) - Math.min(...bornes)) * 0.08 || 1;
  const min = Math.min(...bornes) - marge;
  const etendue = Math.max(...bornes) + marge - min;
  const x = (v: number) => (100 * (v - min)) / etendue;

  const total = (libelle: string, valeur: number) => (
    <div className="flex items-center justify-between rounded-xl bg-sable-50 px-3 py-2 text-sm">
      <span className="font-semibold text-foret-900">{libelle}</span>
      <span className="tabular-nums font-bold text-foret-900" dir="ltr">{formater(valeur, unite, langue)}</span>
    </div>
  );

  return (
    <div className="space-y-2">
      {total(t("explication.moyenne"), ex.valeur_moyenne)}
      {lignes.map((l, i) => {
        const positif = l.contribution >= 0;
        const gauche = Math.min(x(l.debut), x(l.fin));
        const largeur = Math.max(Math.abs(x(l.fin) - x(l.debut)), 0.8);
        return (
          <div key={l.nom} className="grid grid-cols-[minmax(0,11rem)_1fr_5.5rem] items-center gap-3 text-sm">
            <div className="min-w-0">
              <p className="truncate font-medium text-foret-900" title={l.libelle}>{l.libelle}</p>
              {l.valeur !== null && l.valeur !== undefined && (
                <p className="truncate text-xs text-foret-800/55" dir="auto">{t("explication.valeur", { v: typeof l.valeur === "number" ? l.valeur.toLocaleString(langue === "ar" ? "ar-MA" : "fr-FR") : l.valeur })}</p>
              )}
            </div>
            <div className="relative h-5 rounded bg-sable-50" dir="ltr">
              <motion.span
                className={cn("absolute inset-y-0 rounded", positif ? "bg-eau-600" : "bg-amber-500")}
                style={{ left: `${gauche}%` }}
                initial={{ width: 0 }}
                animate={{ width: `${largeur}%` }}
                transition={{ delay: i * 0.05, duration: 0.45 }}
              />
            </div>
            <span className={cn("text-end tabular-nums font-semibold", positif ? "text-eau-700" : "text-attention")} dir="ltr">
              {formater(l.contribution, unite, langue, true)}
            </span>
          </div>
        );
      })}
      {total(t("explication.prevue"), ex.valeur_prevue)}
    </div>
  );
}

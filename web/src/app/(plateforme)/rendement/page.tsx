"use client";

import {
  BarChart3,
  CalendarClock,
  History,
  Search,
  Sprout,
  TrendingDown,
  TrendingUp,
  Wheat,
} from "lucide-react";
import { motion } from "motion/react";
import { useMemo, useState } from "react";
import { PiedModele } from "@/components/modele";
import { SerieRendement } from "@/components/graphiques/rendement";
import { RendementEnCours } from "@/components/rendement-en-cours";
import {
  Badge,
  Carte,
  Champ,
  classeSaisie,
  EnTetePage,
  EtatErreur,
  EtatVide,
  Segments,
  Squelette,
  TitreCarte,
} from "@/components/ui";
import {
  useCatalogue,
  useRendement,
  useSerieRendement,
} from "@/lib/api/requetes";
import { useLangue } from "@/lib/i18n";
import { cn, formatNombre } from "@/lib/utils";

const POPULAIRES = [
  "Blé tendre",
  "Blé dur",
  "Orge",
  "Tomate",
  "Pomme de terre",
  "Olivier",
  "Orange_Navel",
  "Petit fruit_Clémentine",
];

/** « Orange_Navel » → « Orange · Navel » */
const libelle = (p: string) => p.replace("_", " · ");

function sansAccents(s: string) {
  return s
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase();
}

export default function PageRendement() {
  const { t, langue } = useLangue();
  const catalogue = useCatalogue();
  const [produit, setProduit] = useState("Blé tendre");
  const [recherche, setRecherche] = useState("");
  const [choixSaison, setChoixSaison] = useState<number>();
  const [mode, setMode] = useState<"enCours" | "passees">("enCours");

  const produits = useMemo(
    () => catalogue.data?.rendement.produits ?? [],
    [catalogue.data],
  );
  const populaires = POPULAIRES.filter((p) => produits.includes(p));
  const trouves = recherche
    ? produits
        .filter((p) => sansAccents(p).includes(sansAccents(recherche)))
        .slice(0, 12)
    : [];
  const s = catalogue.data?.rendement.saisons;
  const saison = choixSaison ?? s?.fin;

  const passees = mode === "passees";
  const prevision = useRendement(produit, passees ? saison : undefined);
  const serie = useSerieRendement(
    passees ? produit : undefined,
    s?.debut,
    s?.fin,
  );
  const d = prevision.data;
  const signe = (v: number) =>
    `${v > 0 ? "+" : ""}${formatNombre(v, 1, langue)} %`;

  return (
    <>
      <EnTetePage
        titre={t("rendement.titre")}
        intro={t("rendement.intro")}
        icone={<Wheat className="size-6" />}
      />

      <Segments
        id="mode-rendement"
        className="mb-5"
        valeur={mode}
        onChange={setMode}
        options={[
          {
            valeur: "enCours",
            libelle: (
              <>
                <CalendarClock className="size-4" />{" "}
                {t("rendement.modeEnCours")}
              </>
            ),
          },
          {
            valeur: "passees",
            libelle: (
              <>
                <History className="size-4" /> {t("rendement.modePassees")}
              </>
            ),
          },
        ]}
      />

      <Carte className="mb-6">
        <div className="grid gap-5 lg:grid-cols-[1fr_auto]">
          <div>
            <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-foret-800/60">
              {t("rendement.produit")}
            </p>
            <div className="relative">
              <Search className="pointer-events-none absolute start-3.5 top-1/2 size-4 -translate-y-1/2 text-foret-800/40" />
              <input
                className={cn(classeSaisie, "ps-10")}
                placeholder={t("rendement.chercher")}
                value={recherche}
                onChange={(e) => setRecherche(e.target.value)}
              />
            </div>
            <div className="mt-3 flex flex-wrap gap-2">
              {(trouves.length ? trouves : populaires).map((p) => (
                <button
                  key={p}
                  onClick={() => {
                    setProduit(p);
                    setRecherche("");
                  }}
                  className={cn(
                    "inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-sm transition",
                    p === produit
                      ? "border-foret-500 bg-foret-600 text-white"
                      : "border-sable-200 bg-white text-foret-800 hover:border-foret-300",
                  )}
                >
                  <Sprout className="size-3.5" /> {libelle(p)}
                </button>
              ))}
              {recherche && trouves.length === 0 && (
                <p className="text-sm text-foret-800/60">{t("commun.aucun")}</p>
              )}
            </div>
          </div>
          {passees && (
            <Champ libelle={t("commun.saison")} className="lg:w-52">
              <select
                className={classeSaisie}
                value={saison ?? ""}
                onChange={(e) => setChoixSaison(Number(e.target.value))}
              >
                {s &&
                  Array.from(
                    { length: s.fin - s.debut + 1 },
                    (_, i) => s.fin - i,
                  ).map((a) => (
                    <option key={a} value={a}>
                      {t("saison.saisonDe", { a, b: a + 1 })}
                    </option>
                  ))}
              </select>
            </Champ>
          )}
        </div>
      </Carte>

      {!passees ? (
        <RendementEnCours produit={produit} libelle={libelle(produit)} />
      ) : (
        <div className="grid gap-6 xl:grid-cols-[1fr_1.4fr]">
          <Carte delai={0.05}>
            <TitreCarte
              titre={libelle(produit)}
              sousTitre={
                saison
                  ? t("saison.saisonDe", { a: saison, b: saison + 1 })
                  : undefined
              }
              icone={<Wheat className="size-4.5" />}
            />
            {prevision.isPending ? (
              <Squelette className="h-56" />
            ) : prevision.error ? (
              <EtatErreur
                erreur={prevision.error}
                reessayer={() => prevision.refetch()}
              />
            ) : (
              d && (
                <>
                  <div className="mb-4 flex flex-wrap gap-2">
                    <Badge ton="vert">
                      {t("rendement.filiere")} : {d.filiere}
                    </Badge>
                    <Badge ton="eau">
                      {t("rendement.type")} : {d.type_culture}
                    </Badge>
                  </div>
                  <p className="text-xs font-semibold uppercase tracking-wide text-foret-800/60">
                    {t("rendement.ecart")}
                  </p>
                  <motion.div
                    key={`${produit}-${saison}`}
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    className="mt-2 flex items-center gap-4"
                  >
                    <span
                      className={cn(
                        "grid size-16 place-items-center rounded-2xl",
                        d.ecart_rendement_pct >= 0
                          ? "bg-foret-50 text-foret-600"
                          : "bg-amber-50 text-ble-500",
                      )}
                    >
                      {d.ecart_rendement_pct >= 0 ? (
                        <TrendingUp className="size-8" />
                      ) : (
                        <TrendingDown className="size-8" />
                      )}
                    </span>
                    <div>
                      <p
                        className={cn(
                          "titre text-4xl font-bold tabular-nums",
                          d.ecart_rendement_pct >= 0
                            ? "text-foret-700"
                            : "text-ble-600",
                        )}
                      >
                        {signe(d.ecart_rendement_pct)}
                      </p>
                      <p className="text-sm text-foret-800/60">
                        {d.ecart_rendement_pct >= 0
                          ? t("rendement.audessus")
                          : t("rendement.endessous")}
                      </p>
                    </div>
                  </motion.div>

                  {/* fourchette sur une échelle de -100 % à +100 % */}
                  <div className="mt-6">
                    <div className="mb-1 flex justify-between text-xs text-foret-800/60">
                      <span>{signe(d.fourchette_pct.bas)}</span>
                      <span>{t("commun.fourchette")}</span>
                      <span>{signe(d.fourchette_pct.haut)}</span>
                    </div>
                    <div
                      className="relative h-3 rounded-full bg-sable-100"
                      dir="ltr"
                    >
                      <span className="absolute inset-y-0 left-1/2 w-px bg-foret-900/30" />
                      <motion.span
                        className="absolute inset-y-0 rounded-full bg-gradient-to-r from-ble-400 via-sable-300 to-foret-400"
                        initial={{ opacity: 0 }}
                        animate={{ opacity: 1 }}
                        style={{
                          left: `${Math.max(0, 50 + d.fourchette_pct.bas / 2)}%`,
                          right: `${Math.max(0, 50 - d.fourchette_pct.haut / 2)}%`,
                        }}
                      />
                      <motion.span
                        className="absolute top-1/2 size-4 -translate-x-1/2 -translate-y-1/2 rounded-full border-[3px] border-white bg-foret-900 shadow"
                        initial={{ left: "50%" }}
                        animate={{
                          left: `${Math.min(100, Math.max(0, 50 + d.ecart_rendement_pct / 2))}%`,
                        }}
                        transition={{ duration: 0.9, ease: [0.22, 1, 0.36, 1] }}
                      />
                    </div>
                  </div>

                  {d.observe && (
                    <div className="mt-5 grid grid-cols-2 gap-2 text-sm">
                      <div className="rounded-xl bg-sable-50 p-3">
                        <p className="text-xs text-foret-800/60">
                          {t("commun.observe")}
                        </p>
                        <p className="font-semibold text-foret-900">
                          {signe(d.observe.ecart_rendement_pct)}
                        </p>
                      </div>
                      {d.observe.rendement_t_ha != null && (
                        <div className="rounded-xl bg-sable-50 p-3">
                          <p className="text-xs text-foret-800/60">
                            {t("rendement.rendementObserve")}
                          </p>
                          <p className="font-semibold text-foret-900">
                            {formatNombre(d.observe.rendement_t_ha, 2, langue)}{" "}
                            t/ha
                          </p>
                        </div>
                      )}
                    </div>
                  )}
                  <PiedModele modele={d.modele} pourquoi={d.pourquoi} />
                </>
              )
            )}
          </Carte>

          <Carte delai={0.1}>
            <TitreCarte
              titre={t("rendement.serie")}
              sousTitre={t("rendement.serieIntro")}
              icone={<BarChart3 className="size-4.5" />}
            />
            {serie.chargement && serie.donnees.length === 0 ? (
              <Squelette className="h-72" />
            ) : serie.donnees.length === 0 ? (
              <EtatVide message={t("commun.aucun")} />
            ) : (
              <SerieRendement donnees={serie.donnees} />
            )}
            <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-foret-800/70">
              <span className="inline-flex items-center gap-1.5">
                <span className="size-2.5 rounded-sm bg-foret-500" />{" "}
                {t("rendement.audessus")}
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="size-2.5 rounded-sm bg-ble-500" />{" "}
                {t("rendement.endessous")}
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="size-2.5 rounded-full bg-foret-950" />{" "}
                {t("commun.observe")}
              </span>
            </div>
          </Carte>
        </div>
      )}
    </>
  );
}

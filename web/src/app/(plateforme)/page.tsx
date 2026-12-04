"use client";

import { ArrowUpRight, BellRing, CloudSun, Droplets, MapPinned, Waves, Wheat } from "lucide-react";
import { motion } from "motion/react";
import dynamic from "next/dynamic";
import Link from "next/link";
import type { ReactNode } from "react";
import { LigneAlerte } from "@/components/alerte";
import { Vagues } from "@/components/decor";
import { Reservoir } from "@/components/graphiques/eau";
import { COULEUR, IconeClasse, type Classe } from "@/components/graphiques/saison";
import { Carte, EtatErreur, EtatVide, Squelette, TitreCarte } from "@/components/ui";
import { useAlertes, useBarrages, useCatalogue, useDebit, useSaison, useSession } from "@/lib/api/requetes";
import { useLangue, type Cle } from "@/lib/i18n";
import { BARRAGES, LISTE_BARRAGES, STATIONS, type DateDecision, type StationPluie } from "@/lib/lieux";
import { formatDate, formatNombre, pct } from "@/lib/utils";
import type { InfoLieu } from "@/components/graphiques/carte";

const CarteRegion = dynamic(() => import("@/components/graphiques/carte"), { ssr: false, loading: () => <Squelette className="h-full w-full" /> });

function Kpi({ titre, icone, children, lien, delai, accent }: { titre: string; icone: ReactNode; children: ReactNode; lien: string; delai: number; accent: string }) {
  return (
    <motion.div initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: delai, duration: 0.5, ease: [0.22, 1, 0.36, 1] }}>
      <Link
        href={lien}
        className="group relative flex h-full flex-col overflow-hidden rounded-3xl border border-sable-200/70 bg-white p-5 shadow-[0_12px_32px_-20px_rgb(15_46_32/0.3)] transition hover:-translate-y-0.5 hover:shadow-[0_18px_40px_-20px_rgb(15_46_32/0.4)]"
      >
        <span className="pointer-events-none absolute -end-8 -top-8 size-28 rounded-full opacity-15 blur-2xl transition group-hover:opacity-30" style={{ background: accent }} />
        <div className="flex items-center justify-between">
          <span className="text-xs font-semibold uppercase tracking-wide text-foret-800/60">{titre}</span>
          <span className="grid size-9 place-items-center rounded-xl text-white" style={{ background: accent }}>
            {icone}
          </span>
        </div>
        <div className="mt-3 flex-1">{children}</div>
        <ArrowUpRight className="absolute end-4 bottom-4 size-4 text-foret-800/30 transition group-hover:text-foret-700 rtl:-scale-x-100" />
      </Link>
    </motion.div>
  );
}

export default function TableauDeBord() {
  const { t, langue } = useLangue();
  const session = useSession();
  const catalogue = useCatalogue();
  const alertes = useAlertes();

  const c = catalogue.data;
  const derniereSaison = c ? Number(c.saison.stations.agadir?.fin) : undefined;
  const derniereDecision = (c?.saison.dates_decision.at(-1) ?? "03-01") as DateDecision;
  const finDebit = c?.debit.stations.ait_melloul?.fin;
  const finBarrage = c?.barrages.barrages.lalla_takerkoust?.fin;

  const saisons = {
    agadir: useSaison("agadir", derniereSaison, derniereDecision),
    ait_melloul: useSaison("ait_melloul", derniereSaison, derniereDecision),
    talaint: useSaison("talaint", derniereSaison, derniereDecision),
    ybt: useSaison("ybt", derniereSaison, derniereDecision),
  };
  const debit = useDebit("ait_melloul", finDebit);
  const barrages = useBarrages(LISTE_BARRAGES, finBarrage);
  const takerkoust = barrages.donnees[LISTE_BARRAGES.indexOf("lalla_takerkoust")];

  const nbAlertes = alertes.data?.filter((a) => a.niveau !== "info").length;
  const agadir = saisons.agadir.data;

  const infos: Partial<Record<string, InfoLieu>> = {};
  for (const s of Object.keys(saisons) as StationPluie[]) {
    const d = saisons[s].data;
    if (d) infos[s] = { titre: STATIONS[s].nom, ligne: `${t(`classe.${d.classe_prevue}` as Cle)} · ${pct(d.probabilites[d.classe_prevue], langue)}`, couleur: COULEUR[d.classe_prevue] };
  }
  LISTE_BARRAGES.forEach((b, i) => {
    const d = barrages.donnees[i];
    if (d) infos[b] = { titre: BARRAGES[b].nom, ligne: `${t("eau.remplissage")} J+7 : ${formatNombre(d.taux_remplissage_j7_pct, 0, langue)} %` };
  });

  const RACCOURCIS = [
    { href: "/saison", cle: "nav.saison" as Cle, icone: CloudSun, couleur: "#d97706" },
    { href: "/eau", cle: "nav.eau" as Cle, icone: Droplets, couleur: "#1684b8" },
    { href: "/rendement", cle: "nav.rendement" as Cle, icone: Wheat, couleur: "#2f8155" },
    { href: "/alertes", cle: "nav.alertes" as Cle, icone: BellRing, couleur: "#b42318" },
  ];

  return (
    <div className="space-y-6">
      {/* --- accueil ------------------------------------------------------------------------------ */}
      <motion.header
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-foret-800 via-foret-700 to-eau-700 px-6 pt-8 pb-16 text-white sm:px-10"
      >
        <div className="pointer-events-none absolute -top-20 end-10 size-72 rounded-full bg-ble-400/25 blur-3xl" />
        <p className="relative text-sm text-white/70">{formatDate(new Date().toISOString().slice(0, 10), langue)}</p>
        <h1 className="relative mt-1 text-3xl font-bold capitalize sm:text-4xl">
          {t("accueil.bonjour")}, {session.data?.utilisateur ?? "…"} 🌱
        </h1>
        <p className="relative mt-2 max-w-xl text-white/80">{t("accueil.intro")}</p>
        <Vagues className="h-16" couleurs={["#a7dbf1", "#6cc2e6", "#faf7f0"]} />
      </motion.header>

      {/* --- indicateurs -------------------------------------------------------------------------- */}
      <div className="-mt-14 grid gap-4 px-2 sm:grid-cols-2 xl:grid-cols-4">
        <Kpi titre={t("accueil.kpiSaison")} icone={<CloudSun className="size-4.5" />} lien="/saison" delai={0.05} accent="#d97706">
          {agadir ? (
            <div className="flex items-center gap-3">
              <IconeClasse classe={agadir.classe_prevue as Classe} className="size-10" />
              <div>
                <p className="titre text-2xl font-bold text-foret-900">{t(`classe.${agadir.classe_prevue}` as Cle)}</p>
                <p className="text-sm text-foret-800/60">
                  {pct(agadir.probabilites[agadir.classe_prevue], langue)} · {t("saison.saisonDe", { a: agadir.saison, b: agadir.saison + 1 })}
                </p>
              </div>
            </div>
          ) : (
            <Squelette className="h-12" />
          )}
        </Kpi>
        <Kpi titre={t("accueil.kpiCrue")} icone={<Waves className="size-4.5" />} lien="/eau" delai={0.12} accent="#1684b8">
          {debit.data ? (
            <div>
              <p className="titre text-2xl font-bold text-foret-900">{debit.data.crue_prevue === "oui" ? t("eau.crueOui") : t("eau.crueNon")}</p>
              <p className="text-sm text-foret-800/60">
                {pct(debit.data.probabilite_crue, langue)} · {formatNombre(debit.data.debit_m3s.q50, 2, langue)} m³/s · {formatDate(debit.data.date_prevue, langue, true)}
              </p>
            </div>
          ) : debit.error ? (
            <EtatErreur erreur={debit.error} />
          ) : (
            <Squelette className="h-12" />
          )}
        </Kpi>
        <Kpi titre={t("accueil.kpiBarrage")} icone={<Droplets className="size-4.5" />} lien="/eau?onglet=barrages" delai={0.19} accent="#216744">
          {takerkoust ? (
            <div className="flex items-center gap-4">
              <Reservoir taux={takerkoust.taux_remplissage_j7_pct} petit className="-my-1 scale-[0.6] origin-left rtl:origin-right" />
              <div className="-ms-10">
                <p className="titre text-2xl font-bold text-foret-900">{formatNombre(takerkoust.reserve_j7_mm3, 1, langue)} Mm³</p>
                <p className="text-sm text-foret-800/60">
                  / {formatNombre(takerkoust.capacite_mm3, 1, langue)} Mm³ · {formatDate(takerkoust.date_prevue, langue, true)}
                </p>
              </div>
            </div>
          ) : (
            <Squelette className="h-12" />
          )}
        </Kpi>
        <Kpi titre={t("accueil.kpiAlertes")} icone={<BellRing className="size-4.5" />} lien="/alertes" delai={0.26} accent="#b42318">
          {nbAlertes !== undefined ? (
            <p className="titre text-4xl font-bold text-foret-900">{nbAlertes}</p>
          ) : alertes.error ? (
            <EtatErreur erreur={alertes.error} reessayer={() => alertes.refetch()} />
          ) : (
            <Squelette className="h-12" />
          )}
        </Kpi>
      </div>

      {/* --- carte + alertes ---------------------------------------------------------------------- */}
      <div className="grid gap-6 xl:grid-cols-[1.6fr_1fr]">
        <Carte delai={0.2} className="flex flex-col">
          <TitreCarte titre={t("accueil.carte")} sousTitre={t("accueil.carteIntro")} icone={<MapPinned className="size-4.5" />} />
          <div className="h-[420px] flex-1">
            <CarteRegion infos={infos} />
          </div>
        </Carte>

        <div className="space-y-6">
          <Carte delai={0.25}>
            <TitreCarte
              titre={t("accueil.dernieresAlertes")}
              icone={<BellRing className="size-4.5" />}
              action={
                <Link href="/alertes" className="text-sm font-semibold text-eau-600 hover:underline">
                  {t("commun.voirTout")}
                </Link>
              }
            />
            {alertes.isPending ? (
              <div className="space-y-2">
                <Squelette className="h-20" />
                <Squelette className="h-20" />
              </div>
            ) : alertes.error ? (
              <EtatErreur erreur={alertes.error} reessayer={() => alertes.refetch()} />
            ) : alertes.data.length === 0 ? (
              <EtatVide message={t("alertes.aucune")} />
            ) : (
              <ul className="space-y-2">
                {[...alertes.data]
                  .sort((a, b) => (a.niveau === "info" ? 1 : 0) - (b.niveau === "info" ? 1 : 0))
                  .slice(0, 3)
                  .map((a, i) => (
                    <LigneAlerte key={i} alerte={a} index={i} />
                  ))}
              </ul>
            )}
          </Carte>

          <Carte delai={0.3}>
            <TitreCarte titre={t("accueil.raccourcis")} />
            <div className="grid grid-cols-2 gap-3">
              {RACCOURCIS.map((r) => (
                <Link
                  key={r.href}
                  href={r.href}
                  className="group flex flex-col gap-3 rounded-2xl border border-sable-200/70 bg-sable-50 p-4 transition hover:-translate-y-0.5 hover:border-foret-200 hover:bg-white"
                >
                  <span className="grid size-10 place-items-center rounded-xl text-white transition group-hover:scale-110" style={{ background: r.couleur }}>
                    <r.icone className="size-5" />
                  </span>
                  <span className="text-sm font-semibold text-foret-900">{t(r.cle)}</span>
                </Link>
              ))}
            </div>
          </Carte>
        </div>
      </div>
    </div>
  );
}

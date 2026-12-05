"use client";

import { Activity, CalendarDays, Droplets, Waves } from "lucide-react";
import { motion } from "motion/react";
import { useEffect, useState } from "react";
import {
  CourbeDebit,
  CourbeReserve,
  JaugeCrue,
  LegendeSerie,
  Reservoir,
} from "@/components/graphiques/eau";
import { BarrageEnCours, moisParDefaut } from "@/components/barrage-en-cours";
import { PiedModele } from "@/components/modele";
import {
  BlocAide,
  Carte,
  Champ,
  classeSaisie,
  EnTetePage,
  EtatErreur,
  Segments,
  Squelette,
  TitreCarte,
} from "@/components/ui";
import {
  useBarrage,
  useBarrages,
  useCatalogue,
  useDebit,
  useSerieBarrage,
  useSerieDebit,
} from "@/lib/api/requetes";
import { useLangue } from "@/lib/i18n";
import {
  BARRAGES,
  LISTE_BARRAGES,
  STATIONS_DEBIT,
  nomLieu,
  type Barrage,
  type StationDebit,
} from "@/lib/lieux";
import { cn, formatDate, formatNombre } from "@/lib/utils";

type Onglet = "debit" | "barrages";

/** Date choisie, ramenée dans [min, max] ; la plus récente par défaut. */
function borner(choix: string | undefined, min?: string, max?: string) {
  if (!max) return undefined;
  if (!choix || choix > max || (min && choix < min)) return max;
  return choix;
}

function Tuile({
  libelle,
  valeur,
  unite,
  accent = false,
}: {
  libelle: string;
  valeur: string;
  unite: string;
  accent?: boolean;
}) {
  return (
    <div
      className={cn(
        "rounded-2xl p-4",
        accent ? "bg-eau-600 text-white" : "bg-eau-50 text-eau-900",
      )}
    >
      <p
        className={cn(
          "text-xs font-semibold uppercase tracking-wide",
          accent ? "text-white/70" : "text-eau-700/70",
        )}
      >
        {libelle}
      </p>
      <p className="titre mt-1 text-2xl font-bold tabular-nums">
        {valeur} <span className="text-sm font-medium opacity-70">{unite}</span>
      </p>
    </div>
  );
}

function OngletDebit() {
  const { t, langue } = useLangue();
  const catalogue = useCatalogue();
  const [station, setStation] = useState<StationDebit>("ait_melloul");
  const [choix, setChoix] = useState<string>();
  const periode = catalogue.data?.debit.stations[station];
  const date = borner(choix, periode?.debut, periode?.fin);
  const prevision = useDebit(station, date);
  const serie = useSerieDebit(station, date);
  const d = prevision.data;

  return (
    <>
      <Carte className="mb-6">
        <div className="flex flex-col gap-5 md:flex-row md:items-end">
          <div>
            <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-foret-800/60">
              {t("commun.station")}
            </p>
            <Segments
              id="station-debit"
              valeur={station}
              onChange={setStation}
              options={STATIONS_DEBIT.map((s) => ({
                valeur: s,
                libelle: nomLieu(s, langue),
              }))}
            />
          </div>
          <Champ libelle={t("commun.date")} className="md:w-56">
            <input
              type="date"
              className={classeSaisie}
              value={date ?? ""}
              min={periode?.debut}
              max={periode?.fin}
              onChange={(e) => setChoix(e.target.value)}
            />
          </Champ>
        </div>
      </Carte>

      <div className="grid gap-6 xl:grid-cols-[1fr_1.4fr]">
        <Carte delai={0.05}>
          <TitreCarte
            titre={t("eau.risqueCrue")}
            sousTitre={
              d
                ? `${nomLieu(station, langue)} · ${formatDate(d.date_prevue, langue)}`
                : undefined
            }
            icone={<Waves className="size-4.5" />}
          />
          {prevision.isPending ? (
            <Squelette className="h-64" />
          ) : prevision.error ? (
            <EtatErreur
              erreur={prevision.error}
              reessayer={() => prevision.refetch()}
            />
          ) : (
            d && (
              <>
                <JaugeCrue p={d.probabilite_crue} />
                <p
                  className={cn(
                    "mt-2 text-center font-semibold",
                    d.crue_prevue === "oui" ? "text-alerte" : "text-eau-700",
                  )}
                >
                  {d.crue_prevue === "oui"
                    ? `⚠️ ${t("eau.crueOui")}`
                    : t("eau.crueNon")}
                </p>
                <p className="mt-6 mb-2 text-xs font-semibold uppercase tracking-wide text-foret-800/60">
                  {t("eau.debitPrevu", {
                    d: formatDate(d.date_prevue, langue),
                  })}
                </p>
                <div className="grid grid-cols-3 gap-2">
                  <Tuile
                    libelle="10 %"
                    valeur={formatNombre(d.debit_m3s.q10, 2, langue)}
                    unite="m³/s"
                  />
                  <Tuile
                    libelle={t("eau.debitMedian")}
                    valeur={formatNombre(d.debit_m3s.q50, 2, langue)}
                    unite="m³/s"
                    accent
                  />
                  <Tuile
                    libelle="90 %"
                    valeur={formatNombre(d.debit_m3s.q90, 2, langue)}
                    unite="m³/s"
                  />
                </div>
                {d.observe && (
                  <p className="mt-3 text-sm text-foret-800/70">
                    {t("commun.observe")} :{" "}
                    <b className="text-foret-900">
                      {formatNombre(d.observe.debit_m3s, 2, langue)} m³/s
                    </b>
                  </p>
                )}
                <PiedModele modele={d.modele} pourquoi={d.pourquoi} />
              </>
            )
          )}
        </Carte>

        <Carte delai={0.1}>
          <TitreCarte
            titre={t("eau.serie")}
            sousTitre={t("eau.serieIntro")}
            icone={<Activity className="size-4.5" />}
          />
          {serie.chargement && serie.donnees.length === 0 ? (
            <Squelette className="h-64" />
          ) : (
            <CourbeDebit donnees={serie.donnees} />
          )}
          <div className="mt-3">
            <LegendeSerie couleur="#0f6a97" bande="#a7dbf1" />
          </div>
        </Carte>
      </div>
    </>
  );
}

function OngletBarrages() {
  const { t, langue } = useLangue();
  const [mode, setMode] = useState<"enCours" | "passees">("enCours");
  const [choisi, setChoisi] = useState<Barrage>("lalla_takerkoust");
  const [mois, setMois] = useState<number>(() => moisParDefaut());
  return (
    <>
      <Segments
        id="mode-barrages"
        className="mb-6"
        valeur={mode}
        onChange={setMode}
        options={[
          { valeur: "enCours", libelle: t("projection.modeEnCours") },
          { valeur: "passees", libelle: t("projection.modePassees") },
        ]}
      />
      {mode === "enCours" ? (
        <>
          <Carte className="mb-6">
            <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-foret-800/60">
              {t("eau.choisirBarrage")}
            </p>
            <Segments
              id="barrage-en-cours"
              valeur={choisi}
              onChange={setChoisi}
              options={LISTE_BARRAGES.map((b) => ({
                valeur: b,
                libelle: nomLieu(b, langue),
              }))}
            />
          </Carte>
          <BarrageEnCours barrage={choisi} mois={mois} setMois={setMois} />
        </>
      ) : (
        <BarragesPasses choisi={choisi} setChoisi={setChoisi} />
      )}
    </>
  );
}

function BarragesPasses({
  choisi,
  setChoisi,
}: {
  choisi: Barrage;
  setChoisi: (b: Barrage) => void;
}) {
  const { t, langue } = useLangue();
  const catalogue = useCatalogue();
  const [choix, setChoix] = useState<string>();
  const periode = catalogue.data?.barrages.barrages[choisi];
  const date = borner(choix, periode?.debut, periode?.fin);
  const tous = useBarrages(LISTE_BARRAGES, date);
  const detail = useBarrage(choisi, date);
  const serie = useSerieBarrage(choisi, date);
  const d = detail.data;

  return (
    <>
      <Carte className="mb-6">
        <div className="flex flex-col gap-4 md:flex-row md:items-end md:justify-between">
          <p className="max-w-xl text-sm text-foret-800/70">
            {t("eau.choisirBarrage")}
          </p>
          <Champ libelle={t("commun.date")} className="md:w-56">
            <input
              type="date"
              className={classeSaisie}
              value={date ?? ""}
              min={periode?.debut}
              max={periode?.fin}
              onChange={(e) => setChoix(e.target.value)}
            />
          </Champ>
        </div>
        <div className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-5">
          {LISTE_BARRAGES.map((b, i) => {
            const r = tous.donnees[i];
            const actif = b === choisi;
            return (
              <motion.button
                key={b}
                onClick={() => setChoisi(b)}
                whileHover={{ y: -3 }}
                className={cn(
                  "flex flex-col items-center gap-3 rounded-2xl border p-4 text-center transition",
                  actif
                    ? "border-eau-400 bg-eau-50 ring-2 ring-eau-300/50"
                    : "border-sable-200 bg-white hover:border-eau-300",
                )}
              >
                {r ? (
                  <Reservoir taux={r.taux_remplissage_j7_pct} petit />
                ) : (
                  <Squelette className="h-28 w-24" />
                )}
                <div>
                  <p className="text-sm font-semibold leading-tight text-foret-900">
                    {nomLieu(b, langue)}
                  </p>
                  <p className="mt-0.5 text-xs text-foret-800/55">
                    {r
                      ? `${formatNombre(r.reserve_j7_mm3, 1, langue)} / ${formatNombre(r.capacite_mm3, 0, langue)} Mm³`
                      : "…"}
                  </p>
                </div>
              </motion.button>
            );
          })}
        </div>
        {tous.erreur ? (
          <div className="mt-4">
            <EtatErreur erreur={tous.erreur} />
          </div>
        ) : null}
      </Carte>

      <div className="grid gap-6 xl:grid-cols-[1fr_1.4fr]">
        <Carte delai={0.05}>
          <TitreCarte
            titre={nomLieu(choisi, langue)}
            sousTitre={
              langue === "ar"
                ? BARRAGES[choisi].detailAr
                : BARRAGES[choisi].detail
            }
            icone={<Droplets className="size-4.5" />}
          />
          {detail.isPending ? (
            <Squelette className="h-64" />
          ) : detail.error ? (
            <EtatErreur
              erreur={detail.error}
              reessayer={() => detail.refetch()}
            />
          ) : (
            d && (
              <>
                <div className="flex flex-col items-center gap-6 sm:flex-row">
                  <Reservoir taux={d.taux_remplissage_j7_pct} />
                  <div className="w-full space-y-3">
                    <div className="rounded-2xl bg-foret-50 p-4">
                      <p className="text-xs font-semibold uppercase tracking-wide text-foret-700/70">
                        {t("eau.reserveJ7", {
                          d: formatDate(d.date_prevue, langue),
                        })}
                      </p>
                      <p className="titre mt-1 text-3xl font-bold text-foret-900 tabular-nums">
                        {formatNombre(d.reserve_j7_mm3, 2, langue)}{" "}
                        <span className="text-base font-medium text-foret-800/60">
                          Mm³
                        </span>
                      </p>
                      <p className="mt-1 text-xs text-foret-800/60">
                        {t("commun.fourchette")} :{" "}
                        {formatNombre(d.fourchette_mm3.bas, 2, langue)} –{" "}
                        {formatNombre(d.fourchette_mm3.haut, 2, langue)} Mm³
                      </p>
                    </div>
                    <div className="grid grid-cols-2 gap-2 text-sm">
                      <div className="rounded-xl bg-sable-50 p-3">
                        <p className="text-xs text-foret-800/60">
                          {t("eau.aujourdhui")}
                        </p>
                        <p className="font-semibold text-foret-900">
                          {formatNombre(d.reserve_j_mm3, 2, langue)} Mm³
                        </p>
                      </div>
                      <div className="rounded-xl bg-sable-50 p-3">
                        <p className="text-xs text-foret-800/60">
                          {t("eau.capacite")}
                        </p>
                        <p className="font-semibold text-foret-900">
                          {formatNombre(d.capacite_mm3, 2, langue)} Mm³
                        </p>
                      </div>
                    </div>
                    {d.reserve_j7_observee_mm3 != null && (
                      <p className="text-sm text-foret-800/70">
                        {t("commun.observe")} :{" "}
                        <b className="text-foret-900">
                          {formatNombre(d.reserve_j7_observee_mm3, 2, langue)}{" "}
                          Mm³
                        </b>
                      </p>
                    )}
                  </div>
                </div>
                <PiedModele modele={d.modele} pourquoi={d.pourquoi} />
              </>
            )
          )}
        </Carte>
        <Carte delai={0.1}>
          <TitreCarte
            titre={t("eau.serieBarrage")}
            icone={<CalendarDays className="size-4.5" />}
          />
          {serie.chargement && serie.donnees.length === 0 ? (
            <Squelette className="h-64" />
          ) : (
            <CourbeReserve donnees={serie.donnees} />
          )}
          <div className="mt-3 flex flex-col gap-4">
            <LegendeSerie couleur="#216744" bande="#aed8bc" />
            <BlocAide>{t("eau.serieIntro")}</BlocAide>
          </div>
        </Carte>
      </div>
    </>
  );
}

export default function PageEau() {
  const { t } = useLangue();
  const [onglet, setOnglet] = useState<Onglet>("debit");
  useEffect(() => {
    const demande = new URLSearchParams(window.location.search).get("onglet");
    // eslint-disable-next-line react-hooks/set-state-in-effect -- onglet demandé dans l'adresse (lien du tableau de bord)
    if (demande === "barrages") setOnglet("barrages");
  }, []);

  return (
    <>
      <EnTetePage
        titre={t("eau.titre")}
        intro={t("eau.intro")}
        icone={<Droplets className="size-6" />}
      />
      <Segments
        id="onglet-eau"
        className="mb-6"
        valeur={onglet}
        onChange={setOnglet}
        options={[
          {
            valeur: "debit",
            libelle: (
              <>
                <Waves className="size-4" /> {t("eau.ongletDebit")}
              </>
            ),
          },
          {
            valeur: "barrages",
            libelle: (
              <>
                <Droplets className="size-4" /> {t("eau.ongletBarrages")}
              </>
            ),
          },
        ]}
      />
      {onglet === "debit" ? <OngletDebit /> : <OngletBarrages />}
    </>
  );
}

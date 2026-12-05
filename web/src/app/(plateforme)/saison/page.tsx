"use client";

import { CalendarClock, CloudSun, History, MapPin } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";
import { PiedModele } from "@/components/modele";
import { SaisonEnCours } from "@/components/saison-en-cours";
import {
  BarresProbabilites,
  COULEUR,
  FOND,
  HistoriqueSaison,
  IconeClasse,
  Legende,
  type Classe,
} from "@/components/graphiques/saison";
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
  useCatalogue,
  useHistoriqueSaison,
  useSaison,
} from "@/lib/api/requetes";
import { useLangue, type Cle } from "@/lib/i18n";
import {
  DATES_DECISION,
  STATIONS,
  STATIONS_PLUIE,
  nomLieu,
  type DateDecision,
  type StationPluie,
} from "@/lib/lieux";
import { cn, libelleDecision, pct } from "@/lib/utils";

export default function PageSaison() {
  const { t, langue } = useLangue();
  const catalogue = useCatalogue();
  const [station, setStation] = useState<StationPluie>("agadir");
  const [choixSaison, setChoixSaison] = useState<number>();
  const [date, setDate] = useState<DateDecision>("01-01");
  const [mode, setMode] = useState<"enCours" | "passees">("enCours");
  const enCours = mode === "enCours";

  const periode = catalogue.data?.saison.stations[station];
  const debut = periode ? Number(periode.debut) : undefined;
  const fin = periode ? Number(periode.fin) : undefined;
  // saison choisie, ramenée dans la période de la station (sinon la plus récente)
  const saison =
    choixSaison && debut && fin && choixSaison >= debut && choixSaison <= fin
      ? choixSaison
      : fin;

  const prevision = useSaison(station, enCours ? undefined : saison, date);
  const histo = useHistoriqueSaison(
    station,
    date,
    !enCours && fin && debut ? Math.max(debut, fin - 14) : undefined,
    fin,
  );
  const d = prevision.data;
  const classe = d?.classe_prevue as Classe | undefined;

  return (
    <>
      <EnTetePage
        titre={t("saison.titre")}
        intro={t("saison.intro")}
        icone={<CloudSun className="size-6" />}
      />
      <Segments
        id="mode-saison"
        className="mb-6"
        valeur={mode}
        onChange={setMode}
        options={[
          { valeur: "enCours", libelle: t("projection.modeEnCours") },
          { valeur: "passees", libelle: t("projection.modePassees") },
        ]}
      />

      {/* --- choix ----------------------------------------------------------------------------------- */}
      <Carte className="mb-6">
        <div className="grid gap-5 lg:grid-cols-[1fr_auto]">
          <div>
            <p className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-foret-800/60">
              <MapPin className="size-3.5" /> {t("commun.station")}
            </p>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {STATIONS_PLUIE.map((s) => (
                <button
                  key={s}
                  onClick={() => setStation(s)}
                  className={cn(
                    "rounded-2xl border px-3 py-3 text-start transition",
                    s === station
                      ? "border-foret-500 bg-foret-50 shadow-sm ring-2 ring-foret-500/30"
                      : "border-sable-200 bg-white hover:border-foret-300",
                  )}
                >
                  <p className="text-sm font-semibold text-foret-900">
                    {nomLieu(s, langue)}
                  </p>
                  <p className="mt-0.5 truncate text-xs text-foret-800/55">
                    {langue === "ar"
                      ? STATIONS[s].detailAr
                      : STATIONS[s].detail}
                  </p>
                </button>
              ))}
            </div>
          </div>
          {!enCours && (
            <Champ libelle={t("commun.saison")} className="lg:w-52">
              <select
                className={classeSaisie}
                value={saison ?? ""}
                onChange={(e) => setChoixSaison(Number(e.target.value))}
                disabled={!fin}
              >
                {fin &&
                  debut &&
                  Array.from(
                    { length: fin - debut + 1 },
                    (_, i) => fin - i,
                  ).map((a) => (
                    <option key={a} value={a}>
                      {t("saison.saisonDe", { a, b: a + 1 })}
                    </option>
                  ))}
              </select>
            </Champ>
          )}
        </div>
        <div className="mt-5">
          <p className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-foret-800/60">
            <CalendarClock className="size-3.5" /> {t("saison.dateDecision")}
          </p>
          <Segments
            id="decision"
            valeur={date}
            onChange={setDate}
            options={DATES_DECISION.map((v) => ({
              valeur: v,
              libelle: libelleDecision(v, langue),
            }))}
          />
        </div>
      </Carte>

      {enCours ? (
        <SaisonEnCours station={station} date={date} />
      ) : (
        <div className="grid gap-6 xl:grid-cols-[1fr_1.4fr]">
          {/* --- résultat ------------------------------------------------------------------------------ */}
          <Carte
            delai={0.05}
            className={cn(
              "relative overflow-hidden transition-colors duration-700",
              classe && FOND[classe],
            )}
          >
            <TitreCarte
              titre={t("saison.resultat")}
              sousTitre={
                saison
                  ? `${nomLieu(station, langue)} · ${t("saison.saisonDe", { a: saison, b: saison + 1 })}`
                  : undefined
              }
            />
            {prevision.isPending ? (
              <div className="space-y-3">
                <Squelette className="h-24" />
                <Squelette className="h-32" />
              </div>
            ) : prevision.error ? (
              <EtatErreur
                erreur={prevision.error}
                reessayer={() => prevision.refetch()}
              />
            ) : (
              d &&
              classe && (
                <>
                  <AnimatePresence mode="wait">
                    <motion.div
                      key={`${station}-${saison}-${date}`}
                      initial={{ opacity: 0, scale: 0.94 }}
                      animate={{ opacity: 1, scale: 1 }}
                      exit={{ opacity: 0, scale: 0.94 }}
                      transition={{ duration: 0.35 }}
                      className="mb-6 flex items-center gap-5"
                    >
                      <motion.div
                        animate={{
                          rotate:
                            classe === "seche" ? [0, 12, 0] : [0, -4, 4, 0],
                          y: classe === "humide" ? [0, 3, 0] : 0,
                        }}
                        transition={{
                          duration: classe === "seche" ? 8 : 3,
                          repeat: Infinity,
                          ease: "easeInOut",
                        }}
                        className="grid size-24 place-items-center rounded-3xl bg-white shadow-sm"
                      >
                        <IconeClasse classe={classe} className="size-14" />
                      </motion.div>
                      <div>
                        <p
                          className="titre text-4xl font-bold"
                          style={{ color: COULEUR[classe] }}
                        >
                          {t(`classe.${classe}` as Cle)}
                        </p>
                        <p className="mt-1 text-foret-800/70">
                          {pct(d.probabilites[classe], langue)} ·{" "}
                          {libelleDecision(d.date_decision, langue)}
                        </p>
                        {d.classe_observee && (
                          <p className="mt-2 inline-flex items-center gap-1.5 rounded-full bg-white px-2.5 py-1 text-xs font-semibold text-foret-800 shadow-sm">
                            <IconeClasse
                              classe={d.classe_observee as Classe}
                              className="size-3.5"
                            />
                            {t("commun.observe")} :{" "}
                            {t(`classe.${d.classe_observee}` as Cle)}{" "}
                            {d.classe_observee === classe ? "✓" : ""}
                          </p>
                        )}
                      </div>
                    </motion.div>
                  </AnimatePresence>
                  <p className="mb-3 text-xs font-semibold uppercase tracking-wide text-foret-800/60">
                    {t("saison.probabilites")}
                  </p>
                  <BarresProbabilites p={d.probabilites} prevue={classe} />
                  <PiedModele modele={d.modele} pourquoi={d.pourquoi} />
                </>
              )
            )}
          </Carte>

          {/* --- historique ---------------------------------------------------------------------------- */}
          <Carte delai={0.1}>
            <TitreCarte
              titre={t("saison.historique")}
              sousTitre={t("saison.historiqueIntro")}
              icone={<History className="size-4.5" />}
            />
            {histo.chargement && histo.donnees.length === 0 ? (
              <Squelette className="h-72" />
            ) : (
              <HistoriqueSaison donnees={histo.donnees} />
            )}
            <div className="mt-3 flex flex-col gap-4">
              <Legende />
              <BlocAide>{t("saison.aide")}</BlocAide>
            </div>
          </Carte>
        </div>
      )}
    </>
  );
}

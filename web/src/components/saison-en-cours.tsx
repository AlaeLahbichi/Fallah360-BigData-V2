"use client";

// Saison de pluie 2026-2027 (M1) à une date de décision : pluie déjà tombée (NASA POWER), puis, si la date est encore
// à venir, trois scénarios pour les jours qui manquent (années analogues sèche, normale, humide).
// Données : POST /predict/saison/saison-en-cours.
import {
  AlertTriangle,
  CloudRain,
  CloudSun,
  Droplets,
  Satellite,
  Sun,
} from "lucide-react";
import { motion } from "motion/react";
import {
  BarresProbabilites,
  COULEUR,
  FOND,
  IconeClasse,
  type Classe,
} from "@/components/graphiques/saison";
import { PiedModele } from "@/components/modele";
import {
  Badge,
  BlocAide,
  Carte,
  EtatErreur,
  Squelette,
  TitreCarte,
} from "@/components/ui";
import type { ReponseSaisonEnCours } from "@/lib/api/client";
import { useSaisonEnCours } from "@/lib/api/requetes";
import { useLangue, type Cle } from "@/lib/i18n";
import type { DateDecision, StationPluie } from "@/lib/lieux";
import {
  cn,
  formatDate,
  formatNombre,
  libelleDecision,
  pct,
} from "@/lib/utils";

type Scenario = ReponseSaisonEnCours["scenarios"][number];

export const STYLE_SCENARIO = {
  observe: {
    icone: Satellite,
    pastille: "bg-foret-100 text-foret-800",
    trait: "#216744",
  },
  seche: {
    icone: Sun,
    pastille: "bg-amber-100 text-amber-700",
    trait: "#d97706",
  },
  normale: {
    icone: CloudSun,
    pastille: "bg-foret-100 text-foret-700",
    trait: "#216744",
  },
  humide: {
    icone: CloudRain,
    pastille: "bg-eau-100 text-eau-700",
    trait: "#1d4ed8",
  },
} as const;

/** Nom du scénario : « Sèche », « Normale », « Humide » ou « Météo observée ». */
export function nomScenario(s: Scenario["scenario"], t: (c: Cle) => string) {
  return s === "observe"
    ? t("projection.meteoObservee")
    : t(`rendement.${s}` as Cle);
}

function Pluie({ d }: { d: ReponseSaisonEnCours }) {
  const { t, langue } = useLangue();
  const c = d.climat;
  const obs = c.pluie_observee_mm;
  const normale = c.pluie_normale_a_date_mm;
  const max = Math.max(obs ?? 0, normale ?? 0, 1);
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <Badge ton={d.etat === "observe" ? "vert" : "ble"}>
          {d.etat === "observe"
            ? t("projection.toutObserve")
            : t("projection.observeEtScenarios")}
        </Badge>
        <span className="text-xs text-foret-800/60">
          {libelleDecision(d.date_decision, langue)}{" "}
          {d.date_decision < "09" ? d.saison + 1 : d.saison}
        </span>
      </div>
      {obs != null ? (
        <>
          <p className="titre text-4xl font-bold text-eau-800 tabular-nums">
            {formatNombre(obs, 0, langue)}{" "}
            <span className="text-base font-medium text-foret-800/60">mm</span>
          </p>
          {normale != null && (
            <p className="text-sm text-foret-800/70">
              {t("rendement.pluieVsNormale", {
                p: pct(obs / normale, langue),
                n: formatNombre(normale, 0, langue),
              })}
            </p>
          )}
          <div className="space-y-2" aria-hidden>
            {[
              { v: obs, couleur: "bg-eau-500", libelle: t("commun.observe") },
              ...(normale != null
                ? [
                    {
                      v: normale,
                      couleur: "bg-sable-300",
                      libelle: t("rendement.normale"),
                    },
                  ]
                : []),
            ].map((b, i) => (
              <div
                key={b.libelle}
                className="flex items-center gap-3 text-xs text-foret-800/70"
              >
                <span className="w-20 shrink-0">{b.libelle}</span>
                <div className="h-3 flex-1 overflow-hidden rounded-full bg-sable-100">
                  <motion.div
                    className={cn("h-full rounded-full", b.couleur)}
                    initial={{ width: 0 }}
                    animate={{ width: `${(100 * b.v) / max}%` }}
                    transition={{
                      duration: 0.9,
                      delay: 0.1 * i,
                      ease: "easeOut",
                    }}
                  />
                </div>
              </div>
            ))}
          </div>
          {c.observe_jusqu_au && (
            <p className="text-xs text-foret-800/60">
              {t("projection.observeJusqu", {
                d: formatDate(c.observe_jusqu_au, langue),
              })}
            </p>
          )}
        </>
      ) : (
        <p className="text-sm text-foret-800/70">
          {t("projection.sansObservation")}
        </p>
      )}
      <p className="text-xs text-foret-800/55">
        {t("projection.estimation", {
          f: formatNombre(d.etalonnage.facteur_sol_nasa, 2, langue),
          s: formatNombre(d.etalonnage.seuil_jour_pluie_nasa_mm, 1, langue),
        })}
      </p>
    </div>
  );
}

function CarteScenario({
  s,
  i,
  date,
  seul,
}: {
  s: Scenario;
  i: number;
  date: string;
  seul: boolean;
}) {
  const { t, langue } = useLangue();
  const classe = s.classe_prevue as Classe;
  const style = STYLE_SCENARIO[s.scenario];
  const Icone = style.icone;
  return (
    <motion.div
      initial={{ opacity: 0, y: 14 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.4, delay: 0.08 * i }}
      className={cn(
        "flex flex-col gap-3 rounded-3xl border border-sable-200 p-4",
        FOND[classe],
      )}
      data-testid={`scenario-${s.scenario}`}
    >
      <div className="flex items-center justify-between gap-2">
        <span
          className={cn(
            "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold",
            style.pastille,
          )}
        >
          <Icone className="size-3.5" /> {nomScenario(s.scenario, t)}
        </span>
        {s.annee_analogue != null && (
          <span className="text-xs text-foret-800/55">
            {t("projection.commeEn", {
              a: s.annee_analogue,
              b: s.annee_analogue + 1,
            })}
          </span>
        )}
      </div>
      <div className={cn("flex items-center", seul ? "gap-5" : "gap-3")}>
        <div
          className={cn(
            "grid place-items-center rounded-2xl bg-white shadow-sm",
            seul ? "size-20" : "size-14",
          )}
        >
          <IconeClasse
            classe={classe}
            className={seul ? "size-12" : "size-8"}
          />
        </div>
        <div>
          <p
            className={cn("titre font-bold", seul ? "text-4xl" : "text-2xl")}
            style={{ color: COULEUR[classe] }}
          >
            {t(`classe.${classe}` as Cle)}
          </p>
          <p className="text-sm text-foret-800/70">
            {pct(s.probabilites[classe], langue)}
          </p>
        </div>
      </div>
      <BarresProbabilites p={s.probabilites} prevue={classe} />
      <p className="text-xs text-foret-800/60">
        {t("projection.pluieRetenue", {
          d: date,
          v: formatNombre(s.cumul_nasa_mm, 0, langue),
        })}
      </p>
    </motion.div>
  );
}

export function SaisonEnCours({
  station,
  date,
}: {
  station: StationPluie;
  date: DateDecision;
}) {
  const { t, langue } = useLangue();
  const q = useSaisonEnCours(station, date);
  const d = q.data;
  return (
    <div className="grid gap-6 xl:grid-cols-[1fr_1.8fr]">
      <Carte delai={0.05}>
        <TitreCarte
          titre={t("projection.pluieDepuis")}
          sousTitre={t("saison.saisonDe", { a: 2026, b: 2027 })}
          icone={<Droplets className="size-4.5" />}
        />
        {q.isPending ? (
          <Squelette className="h-56" />
        ) : q.error ? (
          <EtatErreur erreur={q.error} reessayer={() => q.refetch()} />
        ) : (
          d && <Pluie d={d} />
        )}
      </Carte>

      <Carte delai={0.1}>
        <TitreCarte
          titre={
            d?.etat === "projection"
              ? t("projection.scenarios")
              : t("saison.resultat")
          }
          sousTitre={t("saison.enCoursIntro")}
          icone={<CloudSun className="size-4.5" />}
        />
        {q.isPending ? (
          <Squelette className="h-80" />
        ) : q.error ? (
          <EtatErreur erreur={q.error} reessayer={() => q.refetch()} />
        ) : (
          d && (
            <>
              <div
                className={cn(
                  "grid gap-3 transition-opacity",
                  d.scenarios.length > 1 && "md:grid-cols-3",
                  q.isFetching && "opacity-60",
                )}
              >
                {d.scenarios.map((s, i) => (
                  <CarteScenario
                    key={`${date}-${s.scenario}`}
                    s={s}
                    i={i}
                    seul={d.scenarios.length === 1}
                    date={libelleDecision(d.date_decision, langue)}
                  />
                ))}
              </div>
              <div className="mt-4 flex gap-3 rounded-2xl bg-amber-50/80 p-3.5 text-sm text-amber-900">
                <AlertTriangle className="mt-0.5 size-4 shrink-0 text-amber-600" />
                <p>{d.avertissement}</p>
              </div>
              <div className="mt-4">
                <BlocAide>{t("saison.aideEnCours")}</BlocAide>
              </div>
              <PiedModele modele={d.modele} pourquoi={d.pourquoi} />
            </>
          )
        )}
      </Carte>
    </div>
  );
}

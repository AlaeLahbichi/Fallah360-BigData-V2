"use client";

// Rendement de la saison EN COURS (M3) : pluie déjà tombée (NASA POWER), ce que sait l'agriculteur, et trois
// scénarios pour la suite de la saison (sèche, normale, humide). Données : POST /predict/rendement/saison-en-cours.
import {
  AlertTriangle,
  CloudRain,
  CloudSun,
  Droplets,
  Sun,
  Tractor,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import { motion } from "motion/react";
import { useState } from "react";
import { PiedModele } from "@/components/modele";
import {
  BlocAide,
  Carte,
  Champ,
  classeSaisie,
  EtatErreur,
  Segments,
  Squelette,
  TitreCarte,
} from "@/components/ui";
import type { ReponseRendementEnCours } from "@/lib/api/client";
import { useRendementEnCours } from "@/lib/api/requetes";
import { useLangue } from "@/lib/i18n";
import { cn, formatDate, formatNombre } from "@/lib/utils";

type Surface = "moins" | "autant" | "plus";
type AnDernier = "mauvaise" | "moyenneSaison" | "bonne" | "nsp";
const ECART_SURFACE: Record<Surface, number> = {
  moins: -20,
  autant: 0,
  plus: 20,
};
const ECART_N_1: Record<AnDernier, number | null> = {
  mauvaise: -30,
  moyenneSaison: 0,
  bonne: 30,
  nsp: null,
};
const PERIODES = ["automne", "hiver", "printemps"] as const;

const STYLE_SCENARIO = {
  seche: {
    icone: Sun,
    fond: "from-amber-50 to-white",
    anneau: "ring-amber-200",
    texte: "text-amber-700",
    pastille: "bg-amber-100 text-amber-700",
  },
  normale: {
    icone: CloudSun,
    fond: "from-foret-50 to-white",
    anneau: "ring-foret-300",
    texte: "text-foret-700",
    pastille: "bg-foret-100 text-foret-700",
  },
  humide: {
    icone: CloudRain,
    fond: "from-eau-50 to-white",
    anneau: "ring-eau-200",
    texte: "text-eau-700",
    pastille: "bg-eau-100 text-eau-700",
  },
} as const;

export function RendementEnCours({
  produit,
  libelle,
}: {
  produit: string;
  libelle: string;
}) {
  const { t, langue } = useLangue();
  const [surface, setSurface] = useState<Surface>("autant");
  const [anDernier, setAnDernier] = useState<AnDernier>("nsp");
  const [hectares, setHectares] = useState("");
  const q = useRendementEnCours(
    produit,
    ECART_SURFACE[surface],
    ECART_N_1[anDernier],
  );
  const d = q.data;
  const ha = Number(hectares.replace(",", "."));

  return (
    <div className="grid gap-6 xl:grid-cols-[1fr_1.6fr]">
      <div className="flex flex-col gap-6">
        <Carte delai={0.05}>
          <TitreCarte
            titre={t("rendement.pluieDepuis")}
            sousTitre={
              d
                ? t("rendement.saisonEnCours", {
                    a: d.saison,
                    b: d.saison + 1,
                    d: formatDate(d.date, langue),
                  })
                : undefined
            }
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
            titre={t("rendement.vosInfos")}
            sousTitre={t("rendement.vosInfosIntro")}
            icone={<Tractor className="size-4.5" />}
          />
          <div className="flex flex-col gap-4">
            <div>
              <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-foret-800/60">
                {t("rendement.surfaceSemee")}
              </p>
              <Segments<Surface>
                id="surface"
                valeur={surface}
                onChange={setSurface}
                options={(["moins", "autant", "plus"] as const).map((v) => ({
                  valeur: v,
                  libelle: t(`rendement.${v}`),
                }))}
              />
            </div>
            <div>
              <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-foret-800/60">
                {t("rendement.anDernier")}
              </p>
              <Segments<AnDernier>
                id="an-dernier"
                valeur={anDernier}
                onChange={setAnDernier}
                options={(
                  ["mauvaise", "moyenneSaison", "bonne", "nsp"] as const
                ).map((v) => ({ valeur: v, libelle: t(`rendement.${v}`) }))}
              />
            </div>
            <Champ libelle={t("rendement.maSurface")} className="max-w-48">
              <input
                className={classeSaisie}
                inputMode="decimal"
                placeholder="ex. 5"
                value={hectares}
                onChange={(e) => setHectares(e.target.value)}
              />
            </Champ>
          </div>
        </Carte>
      </div>

      <Carte delai={0.15}>
        <TitreCarte
          titre={`${t("rendement.scenarios")} · ${libelle}`}
          sousTitre={t("rendement.scenariosIntro")}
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
                  "grid gap-3 transition-opacity md:grid-cols-3",
                  q.isFetching && "opacity-60",
                )}
              >
                {d.scenarios.map((s, i) => (
                  <CarteScenario
                    key={s.scenario}
                    s={s}
                    i={i}
                    hectares={ha > 0 ? ha : undefined}
                  />
                ))}
              </div>
              {d.rendement_moyen_t_ha != null && (
                <p className="mt-4 text-sm text-foret-800/70">
                  {t("rendement.moyenneCulture", {
                    v: formatNombre(d.rendement_moyen_t_ha, 2, langue),
                  })}
                </p>
              )}
              <div className="mt-4 flex gap-3 rounded-2xl bg-amber-50/80 p-3.5 text-sm text-amber-900">
                <AlertTriangle className="mt-0.5 size-4 shrink-0 text-amber-600" />
                <p className="leading-relaxed">
                  {t("rendement.avertissement")}
                </p>
              </div>
              <div className="mt-4">
                <BlocAide>{t("rendement.aide")}</BlocAide>
              </div>
              <PiedModele modele={d.modele} pourquoi={d.pourquoi} />
            </>
          )
        )}
      </Carte>
    </div>
  );
}

function Pluie({ d }: { d: ReponseRendementEnCours }) {
  const { t, langue } = useLangue();
  const c = d.climat;
  const part =
    c.pluie_observee_mm != null && c.pluie_normale_a_date_mm > 0
      ? c.pluie_observee_mm / c.pluie_normale_a_date_mm
      : null;
  return (
    <div>
      {c.pluie_observee_mm != null ? (
        <>
          <p className="titre text-4xl font-bold tabular-nums text-eau-700">
            {formatNombre(c.pluie_observee_mm, 0, langue)}{" "}
            <span className="text-lg font-semibold text-eau-700/70">mm</span>
          </p>
          {part != null && (
            <p
              className={cn(
                "mt-1 text-sm font-medium",
                part < 0.8
                  ? "text-amber-700"
                  : part > 1.2
                    ? "text-eau-700"
                    : "text-foret-700",
              )}
            >
              {t("rendement.pluieVsNormale", {
                p: `${formatNombre(100 * part, 0, langue)} %`,
                n: formatNombre(c.pluie_normale_a_date_mm, 0, langue),
              })}
            </p>
          )}
        </>
      ) : (
        <p className="rounded-xl bg-sable-50 p-3 text-sm text-foret-800/80">
          {t("rendement.sansObservation")}
        </p>
      )}

      <div className="mt-5 flex flex-col gap-3.5">
        {PERIODES.map((nom, i) => {
          const p = c.periodes[nom];
          if (!p) return null;
          const obs = p.observe_mm ?? 0;
          const max = Math.max(p.normale_mm, obs, 1) * 1.15;
          return (
            <div key={nom}>
              <div className="mb-1 flex items-baseline justify-between gap-2 text-sm">
                <span className="font-medium text-foret-900">
                  {t(`rendement.${nom}`)}
                </span>
                <span className="text-xs tabular-nums text-foret-800/60">
                  {p.part_observee === 0
                    ? t("rendement.aVenir")
                    : `${formatNombre(obs, 0, langue)} mm${p.part_observee < 1 ? ` · ${t("rendement.enCours")}` : ""}`}{" "}
                  ·{" "}
                  {t("rendement.normaleMm", {
                    n: formatNombre(p.normale_mm, 0, langue),
                  })}
                </span>
              </div>
              <div
                className="relative h-3 overflow-hidden rounded-full bg-sable-100"
                dir="ltr"
              >
                <motion.span
                  className="absolute inset-y-0 left-0 rounded-full bg-gradient-to-r from-eau-400 to-eau-600"
                  initial={{ width: 0 }}
                  animate={{ width: `${(100 * obs) / max}%` }}
                  transition={{
                    duration: 0.9,
                    delay: 0.1 * i,
                    ease: [0.22, 1, 0.36, 1],
                  }}
                />
                <span
                  className="absolute inset-y-0 w-0.5 bg-foret-900/50"
                  style={{ left: `${(100 * p.normale_mm) / max}%` }}
                  title={t("rendement.normale")}
                />
              </div>
            </div>
          );
        })}
      </div>
      {c.observe_jusqu_au && (
        <p className="mt-4 text-xs text-foret-800/60">
          {t("rendement.observeJusqu", {
            d: formatDate(c.observe_jusqu_au, langue),
          })}
        </p>
      )}
    </div>
  );
}

function CarteScenario({
  s,
  i,
  hectares,
}: {
  s: ReponseRendementEnCours["scenarios"][number];
  i: number;
  hectares?: number;
}) {
  const { t, langue } = useLangue();
  const st = STYLE_SCENARIO[s.scenario];
  const Icone = st.icone;
  const signe = (v: number) =>
    `${v > 0 ? "+" : ""}${formatNombre(v, 1, langue)} %`;
  const hausse = s.ecart_rendement_pct >= 0;
  return (
    <motion.div
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: 0.08 * i, duration: 0.45 }}
      className={cn(
        "flex flex-col rounded-2xl bg-gradient-to-b p-4 ring-1",
        st.fond,
        st.anneau,
        s.scenario === "normale" && "ring-2",
      )}
    >
      <div className="flex items-center gap-2">
        <span
          className={cn(
            "grid size-9 place-items-center rounded-xl",
            st.pastille,
          )}
        >
          <Icone className="size-5" />
        </span>
        <p className={cn("titre text-lg font-bold", st.texte)}>
          {t(`rendement.${s.scenario}`)}
        </p>
      </div>
      <p className="mt-1 text-xs text-foret-800/60">
        {t("rendement.pluieSaison", {
          mm: formatNombre(s.pluie_saison_mm, 0, langue),
        })}
      </p>

      <p className="mt-4 text-xs font-semibold uppercase tracking-wide text-foret-800/60">
        {t("rendement.rendementPrevu")}
      </p>
      {s.rendement_t_ha != null && (
        <p className="titre text-3xl font-bold tabular-nums text-foret-900">
          {formatNombre(s.rendement_t_ha, 2, langue)}{" "}
          <span className="text-base font-semibold text-foret-800/60">
            t/ha
          </span>
        </p>
      )}
      <p
        className={cn(
          "mt-1 inline-flex flex-wrap items-center gap-1 text-sm font-semibold",
          hausse ? "text-foret-700" : "text-ble-600",
        )}
      >
        {hausse ? (
          <TrendingUp className="size-4" />
        ) : (
          <TrendingDown className="size-4" />
        )}
        {signe(s.ecart_rendement_pct)}{" "}
        <span className="font-normal text-foret-800/60">
          {hausse ? t("rendement.audessus") : t("rendement.endessous")}
        </span>
      </p>

      <div className="mt-4">
        <div
          className="mb-1 flex justify-between text-[11px] tabular-nums text-foret-800/60"
          dir="ltr"
        >
          <span>{signe(s.fourchette_pct.bas)}</span>
          <span>{signe(s.fourchette_pct.haut)}</span>
        </div>
        <div className="relative h-2 rounded-full bg-sable-100" dir="ltr">
          <span className="absolute inset-y-0 left-1/2 w-px bg-foret-900/30" />
          <span
            className="absolute inset-y-0 rounded-full bg-gradient-to-r from-ble-400 via-sable-300 to-foret-400"
            style={{
              left: `${Math.max(0, 50 + s.fourchette_pct.bas / 2)}%`,
              right: `${Math.max(0, 50 - s.fourchette_pct.haut / 2)}%`,
            }}
          />
          <motion.span
            className="absolute top-1/2 size-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white bg-foret-900 shadow"
            initial={{ left: "50%" }}
            animate={{
              left: `${Math.min(100, Math.max(0, 50 + s.ecart_rendement_pct / 2))}%`,
            }}
            transition={{ duration: 0.8, ease: [0.22, 1, 0.36, 1] }}
          />
        </div>
        <p className="mt-1 text-center text-[11px] text-foret-800/50">
          {t("commun.fourchette")}
        </p>
      </div>

      {hectares != null && s.rendement_t_ha != null && (
        <div className="mt-auto pt-4">
          <div className="rounded-xl bg-white/80 p-3 ring-1 ring-sable-200">
            <p className="text-xs text-foret-800/60">
              {t("rendement.production")}
            </p>
            <p className="font-semibold tabular-nums text-foret-900">
              ≈ {formatNombre(s.rendement_t_ha * hectares, 1, langue)} t{" "}
              <span className="text-xs font-normal text-foret-800/60">
                ({formatNombre(hectares, 1, langue)} ha)
              </span>
            </p>
          </div>
        </div>
      )}
    </motion.div>
  );
}

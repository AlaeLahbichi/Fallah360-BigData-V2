"use client";

// Réserve d'un barrage à la fin d'un mois de la saison 2026-2027 (M4) : prévisions à 7 jours enchaînées depuis la
// dernière réserve publiée, avec le climat observé puis trois scénarios (années analogues sèche, normale, humide).
// Données : POST /predict/barrages/saison-en-cours.
import {
  AlertTriangle,
  CalendarDays,
  Droplets,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import { motion } from "motion/react";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Reservoir } from "@/components/graphiques/eau";
import { PiedModele } from "@/components/modele";
import { nomScenario, STYLE_SCENARIO } from "@/components/saison-en-cours";
import {
  Badge,
  BlocAide,
  Carte,
  EtatErreur,
  Segments,
  Squelette,
  TitreCarte,
} from "@/components/ui";
import type { ReponseBarrageEnCours } from "@/lib/api/client";
import { useBarrageEnCours } from "@/lib/api/requetes";
import { useLangue } from "@/lib/i18n";
import { BARRAGES, nomLieu, type Barrage } from "@/lib/lieux";
import { cn, formatDate, formatNombre } from "@/lib/utils";

/** Mois de la saison 2026-2027, dans l'ordre : septembre 2026 → août 2027. */
export const MOIS_SAISON = [9, 10, 11, 12, 1, 2, 3, 4, 5, 6, 7, 8] as const;

export function nomMois(m: number, langue: "fr" | "ar", court = false) {
  const annee = m >= 9 ? 2026 : 2027;
  const nom = new Date(Date.UTC(annee, m - 1, 1)).toLocaleDateString(
    langue === "ar" ? "ar-MA" : "fr-FR",
    { month: court ? "short" : "long", timeZone: "UTC" },
  );
  return court ? `${nom} ${String(annee).slice(2)}` : `${nom} ${annee}`;
}

/** Mois courant s'il est dans la saison 2026-2027, sinon le plus proche. */
export function moisParDefaut(aujourdhui = new Date()) {
  const a = aujourdhui.getFullYear();
  if (a < 2026 || (a === 2026 && aujourdhui.getMonth() < 8)) return 9;
  if (a > 2027 || (a === 2027 && aujourdhui.getMonth() > 7)) return 8;
  return aujourdhui.getMonth() + 1;
}

type Scenario = ReponseBarrageEnCours["scenarios"][number];

function Trajectoires({ d }: { d: ReponseBarrageEnCours }) {
  const { t, langue } = useLangue();
  const lignes = new Map<string, Record<string, number | string>>();
  for (const s of d.scenarios)
    for (const p of s.trajectoire)
      lignes.set(p.date, {
        ...(lignes.get(p.date) ?? { date: p.date }),
        [s.scenario]: p.reserve_mm3,
      });
  const donnees = [...lignes.values()].sort((a, b) =>
    String(a.date).localeCompare(String(b.date)),
  );
  return (
    <div className="h-72 w-full" dir="ltr">
      <ResponsiveContainer>
        <LineChart
          data={donnees}
          margin={{ top: 8, right: 12, left: -12, bottom: 0 }}
        >
          <CartesianGrid
            vertical={false}
            stroke="#e5d7b5"
            strokeOpacity={0.5}
          />
          <XAxis
            dataKey="date"
            tickLine={false}
            axisLine={false}
            fontSize={11}
            tickFormatter={(v) => formatDate(v, langue, true)}
            minTickGap={24}
          />
          <YAxis
            tickLine={false}
            axisLine={false}
            fontSize={11}
            width={48}
            domain={[0, Math.ceil(d.capacite_mm3)]}
          />
          <ReferenceLine
            y={d.capacite_mm3}
            stroke="#0f6a97"
            strokeDasharray="4 4"
            label={{
              value: t("eau.capacite"),
              fontSize: 11,
              fill: "#0f6a97",
              position: "insideTopRight",
            }}
          />
          <Tooltip
            formatter={(v, nom) => [
              `${formatNombre(Number(v), 2, langue)} Mm³`,
              nomScenario(nom as Scenario["scenario"], t),
            ]}
            labelFormatter={(v) => formatDate(String(v), langue)}
            contentStyle={{
              borderRadius: 12,
              borderColor: "#e5d7b5",
              fontSize: 12,
            }}
          />
          <Legend
            formatter={(nom) => nomScenario(nom as Scenario["scenario"], t)}
            iconType="plainline"
            wrapperStyle={{ fontSize: 12 }}
          />
          {d.scenarios.map((s) => (
            <Line
              key={s.scenario}
              dataKey={s.scenario}
              stroke={STYLE_SCENARIO[s.scenario].trait}
              strokeWidth={2}
              dot={false}
              animationDuration={1100}
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

function TuileScenario({
  s,
  i,
  d,
}: {
  s: Scenario;
  i: number;
  d: ReponseBarrageEnCours;
}) {
  const { t, langue } = useLangue();
  const style = STYLE_SCENARIO[s.scenario];
  const Icone = style.icone;
  const ecart = s.reserve_mm3 - d.derniere_reserve.reserve_mm3;
  const Sens = ecart >= 0 ? TrendingUp : TrendingDown;
  return (
    <motion.div
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.4, delay: 0.08 * i }}
      className="flex flex-col gap-2 rounded-2xl border border-sable-200 bg-white p-3.5"
      data-testid={`barrage-${s.scenario}`}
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
      <p className="titre text-2xl font-bold text-foret-900 tabular-nums">
        {formatNombre(s.reserve_mm3, 1, langue)}{" "}
        <span className="text-sm font-medium text-foret-800/60">Mm³</span>
      </p>
      <p className="flex items-center gap-1.5 text-sm text-foret-800/70">
        <Sens
          className={cn(
            "size-4",
            ecart >= 0 ? "text-foret-600" : "text-attention",
          )}
        />
        {formatNombre(s.taux_remplissage_pct, 0, langue)} % ·{" "}
        {ecart >= 0 ? "+" : ""}
        {formatNombre(ecart, 1, langue)} Mm³
      </p>
      <p className="text-xs text-foret-800/55">
        {t("commun.fourchette")} :{" "}
        {formatNombre(s.fourchette_mm3.bas, 1, langue)} –{" "}
        {formatNombre(s.fourchette_mm3.haut, 1, langue)} Mm³
      </p>
      {s.pluie_mm != null && (
        <p className="text-xs text-foret-800/55">
          {t("eau.pluieApres", {
            d: formatDate(d.derniere_reserve.date, langue, true),
            v: formatNombre(s.pluie_mm, 0, langue),
          })}
        </p>
      )}
    </motion.div>
  );
}

export function BarrageEnCours({
  barrage,
  mois,
  setMois,
}: {
  barrage: Barrage;
  mois: number;
  setMois: (m: number) => void;
}) {
  const { t, langue } = useLangue();
  const q = useBarrageEnCours(barrage, mois);
  const d = q.data;
  const central =
    d?.scenarios.find((s) => s.scenario === "normale") ?? d?.scenarios[0];
  const nom = nomMois(mois, langue);

  return (
    <>
      <Carte className="mb-6">
        <p className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-foret-800/60">
          <CalendarDays className="size-3.5" /> {t("eau.mois")}
        </p>
        <Segments
          id="mois-barrage"
          valeur={String(mois)}
          onChange={(v) => setMois(Number(v))}
          options={MOIS_SAISON.map((m) => ({
            valeur: String(m),
            libelle: nomMois(m, langue, true),
          }))}
        />
      </Carte>

      <div className="grid gap-6 xl:grid-cols-[1fr_1.6fr]">
        <Carte delai={0.05}>
          <TitreCarte
            titre={nomLieu(barrage, langue)}
            sousTitre={
              langue === "ar"
                ? BARRAGES[barrage].detailAr
                : BARRAGES[barrage].detail
            }
            icone={<Droplets className="size-4.5" />}
          />
          {q.isPending ? (
            <Squelette className="h-64" />
          ) : q.error ? (
            <EtatErreur erreur={q.error} reessayer={() => q.refetch()} />
          ) : (
            d &&
            central && (
              <div
                className={cn(
                  "flex flex-col items-center gap-6 transition-opacity sm:flex-row",
                  q.isFetching && "opacity-60",
                )}
              >
                <Reservoir taux={central.taux_remplissage_pct} />
                <div className="w-full space-y-3">
                  <Badge ton={d.etat === "observe" ? "vert" : "ble"}>
                    {d.etat === "observe"
                      ? t("commun.observe")
                      : t("projection.observeEtScenarios")}
                  </Badge>
                  <div className="rounded-2xl bg-foret-50 p-4">
                    <p className="text-xs font-semibold uppercase tracking-wide text-foret-700/70">
                      {d.etat === "observe"
                        ? t("eau.reserveReelleFinMois", { m: nom })
                        : t("eau.reserveFinMois", { m: nom })}
                    </p>
                    <p className="titre mt-1 text-3xl font-bold text-foret-900 tabular-nums">
                      {formatNombre(central.reserve_mm3, 2, langue)}{" "}
                      <span className="text-base font-medium text-foret-800/60">
                        Mm³
                      </span>
                    </p>
                    {d.etat !== "observe" && (
                      <p className="mt-1 text-xs text-foret-800/60">
                        {nomScenario(central.scenario, t)} ·{" "}
                        {t("commun.fourchette")} :{" "}
                        {formatNombre(central.fourchette_mm3.bas, 1, langue)} –{" "}
                        {formatNombre(central.fourchette_mm3.haut, 1, langue)}{" "}
                        Mm³
                      </p>
                    )}
                  </div>
                  <p className="text-sm text-foret-800/70">
                    {t("eau.derniereReserve", {
                      v: formatNombre(
                        d.derniere_reserve.reserve_mm3,
                        2,
                        langue,
                      ),
                      d: formatDate(d.derniere_reserve.date, langue),
                    })}
                  </p>
                  <p className="text-sm text-foret-800/70">
                    {t("eau.capacite")} :{" "}
                    <b className="text-foret-900">
                      {formatNombre(d.capacite_mm3, 2, langue)} Mm³
                    </b>
                  </p>
                  {d.climat.observe_jusqu_au && (
                    <p className="text-xs text-foret-800/55">
                      {t("projection.observeJusqu", {
                        d: formatDate(d.climat.observe_jusqu_au, langue),
                      })}
                    </p>
                  )}
                </div>
              </div>
            )
          )}
        </Carte>

        <Carte delai={0.1}>
          <TitreCarte
            titre={t("eau.trajectoire", { m: nom })}
            sousTitre={t("eau.trajectoireIntro")}
            icone={<CalendarDays className="size-4.5" />}
          />
          {q.isPending ? (
            <Squelette className="h-72" />
          ) : q.error ? (
            <EtatErreur erreur={q.error} reessayer={() => q.refetch()} />
          ) : (
            d && (
              <>
                <Trajectoires d={d} />
                <div
                  className={cn(
                    "mt-4 grid gap-3",
                    d.scenarios.length > 1 && "md:grid-cols-3",
                  )}
                >
                  {d.scenarios.map((s, i) => (
                    <TuileScenario
                      key={`${mois}-${s.scenario}`}
                      s={s}
                      i={i}
                      d={d}
                    />
                  ))}
                </div>
                <div className="mt-4 flex gap-3 rounded-2xl bg-amber-50/80 p-3.5 text-sm text-amber-900">
                  <AlertTriangle className="mt-0.5 size-4 shrink-0 text-amber-600" />
                  <p>{d.avertissement}</p>
                </div>
                <div className="mt-4">
                  <BlocAide>{t("eau.aideEnCours")}</BlocAide>
                </div>
                <PiedModele modele={d.modele} />
              </>
            )
          )}
        </Carte>
      </div>
    </>
  );
}

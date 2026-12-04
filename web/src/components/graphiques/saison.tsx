"use client";

// M1 : barres de probabilités (sèche / normale / humide) et historique des saisons.
import { CloudRain, CloudSun, Sun } from "lucide-react";
import { motion } from "motion/react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { ReponseSaison } from "@/lib/api/client";
import { useLangue, type Cle } from "@/lib/i18n";
import { cn, pct } from "@/lib/utils";

export const CLASSES = ["seche", "normale", "humide"] as const;
export type Classe = (typeof CLASSES)[number];
export const COULEUR: Record<Classe, string> = { seche: "#d97706", normale: "#0d9488", humide: "#1d4ed8" };
export const FOND: Record<Classe, string> = { seche: "bg-amber-50", normale: "bg-teal-50", humide: "bg-blue-50" };
const ICONE = { seche: Sun, normale: CloudSun, humide: CloudRain };

export function IconeClasse({ classe, className }: { classe: Classe; className?: string }) {
  const I = ICONE[classe];
  return <I className={className} style={{ color: COULEUR[classe] }} aria-hidden />;
}

export function BarresProbabilites({ p, prevue }: { p: Record<Classe, number>; prevue: Classe }) {
  const { t, langue } = useLangue();
  return (
    <ul className="space-y-3">
      {CLASSES.map((c, i) => (
        <li key={c}>
          <div className="mb-1.5 flex items-center justify-between text-sm">
            <span className={cn("inline-flex items-center gap-2", c === prevue ? "font-semibold text-foret-900" : "text-foret-800/70")}>
              <IconeClasse classe={c} className="size-4" />
              {t(`classe.${c}` as Cle)}
            </span>
            <span className={cn("tabular-nums", c === prevue ? "font-bold text-foret-900" : "text-foret-800/70")}>{pct(p[c], langue)}</span>
          </div>
          <div className="h-3 overflow-hidden rounded-full bg-sable-100">
            <motion.div
              className="h-full rounded-full"
              style={{ backgroundColor: COULEUR[c], opacity: c === prevue ? 1 : 0.55 }}
              initial={{ width: 0 }}
              animate={{ width: `${Math.max(p[c] * 100, 2)}%` }}
              transition={{ duration: 0.9, delay: 0.1 * i, ease: [0.22, 1, 0.36, 1] }}
            />
          </div>
        </li>
      ))}
    </ul>
  );
}

export function Legende({ observe = true }: { observe?: boolean }) {
  const { t } = useLangue();
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-foret-800/70">
      {CLASSES.map((c) => (
        <span key={c} className="inline-flex items-center gap-1.5">
          <span className="size-2.5 rounded-sm" style={{ backgroundColor: COULEUR[c] }} />
          {t(`classe.${c}` as Cle)}
        </span>
      ))}
      {observe && (
        <span className="inline-flex items-center gap-1.5">
          <span className="size-2.5 rounded-full border-2 border-foret-900 bg-white" />
          {t("commun.observe")}
        </span>
      )}
    </div>
  );
}

type Point = { saison: number; seche: number; normale: number; humide: number; observee?: string | null; prevue: string };

function InfoBulle({ active, payload }: { active?: boolean; payload?: { payload: Point }[] }) {
  const { t, langue } = useLangue();
  if (!active || !payload?.length) return null;
  const d = payload[0].payload;
  return (
    <div className="rounded-xl border border-sable-200 bg-white px-3 py-2 text-xs shadow-lg">
      <p className="mb-1 font-semibold text-foret-900">{t("saison.saisonDe", { a: d.saison, b: d.saison + 1 })}</p>
      {CLASSES.map((c) => (
        <p key={c} className="flex items-center justify-between gap-4 text-foret-800">
          <span className="inline-flex items-center gap-1.5">
            <span className="size-2 rounded-sm" style={{ backgroundColor: COULEUR[c] }} />
            {t(`classe.${c}` as Cle)}
          </span>
          <span className="tabular-nums">{pct(d[c], langue)}</span>
        </p>
      ))}
      {d.observee && (
        <p className="mt-1 border-t border-sable-100 pt-1 text-foret-800">
          {t("commun.observe")} : <b>{t(`classe.${d.observee}` as Cle)}</b>
        </p>
      )}
    </div>
  );
}

/** Graduation de l'axe : l'année, et un rond coloré par la classe observée. */
function Graduation({ x, y, payload, points }: { x?: number | string; y?: number | string; payload?: { value: number }; points: Point[] }) {
  const p = points.find((q) => q.saison === payload?.value);
  const obs = p?.observee as Classe | undefined;
  return (
    <g transform={`translate(${x},${y})`}>
      {obs && <circle cy={8} r={5} fill="white" stroke={COULEUR[obs]} strokeWidth={3} />}
      <text y={28} textAnchor="middle" fontSize={11} fill="#16412d" opacity={0.7}>
        {String(payload?.value).slice(2)}
      </text>
    </g>
  );
}

export function HistoriqueSaison({ donnees }: { donnees: ReponseSaison[] }) {
  const points: Point[] = donnees
    .map((d) => ({ saison: d.saison, ...d.probabilites, observee: d.classe_observee, prevue: d.classe_prevue }))
    .sort((a, b) => a.saison - b.saison);
  return (
    <div className="h-72 w-full" dir="ltr">
      <ResponsiveContainer>
        <BarChart data={points} margin={{ top: 8, right: 8, left: -18, bottom: 8 }} barCategoryGap="22%">
          <CartesianGrid vertical={false} stroke="#e5d7b5" strokeOpacity={0.5} />
          <XAxis dataKey="saison" tickLine={false} axisLine={false} interval={0} height={40} tick={(props) => <Graduation {...props} points={points} />} />
          <YAxis tickLine={false} axisLine={false} tickFormatter={(v) => `${Math.round(v * 100)}%`} fontSize={11} domain={[0, 1]} ticks={[0, 0.25, 0.5, 0.75, 1]} />
          <Tooltip content={<InfoBulle />} cursor={{ fill: "rgb(229 215 181 / 0.25)" }} />
          {CLASSES.map((c, i) => (
            <Bar
              key={c}
              dataKey={c}
              stackId="p"
              fill={COULEUR[c]}
              stroke="#fff"
              strokeWidth={1.5}
              radius={i === 2 ? [4, 4, 0, 0] : 0}
              animationDuration={900}
              animationBegin={i * 120}
            />
          ))}
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
